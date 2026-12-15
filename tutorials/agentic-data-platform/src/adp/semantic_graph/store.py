"""DuckDB-backed semantic graph.

Two tables hold the graph: `sg_node(fqn, kind, name, description, status)` and
`sg_edge(src, dst, kind)`. Traversals are recursive CTEs, so the graph lives in the same
in-process engine as the analytical data and needs no extra service.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import duckdb
import pyarrow as pa

from .ingest import GraphRows
from .ontology import EdgeKind, NodeKind

SCHEMA = """
CREATE TABLE IF NOT EXISTS sg_node (
    fqn         VARCHAR PRIMARY KEY,
    kind        VARCHAR NOT NULL,
    name        VARCHAR,
    description VARCHAR,
    status      VARCHAR
);
CREATE TABLE IF NOT EXISTS sg_edge (
    src  VARCHAR NOT NULL,
    dst  VARCHAR NOT NULL,
    kind VARCHAR NOT NULL
);
"""

MAX_DEPTH = 25

_NODE_SCHEMA = pa.schema([("fqn", pa.string()), ("kind", pa.string()), ("name", pa.string()),
                          ("description", pa.string()), ("status", pa.string())])
_EDGE_SCHEMA = pa.schema([("src", pa.string()), ("dst", pa.string()), ("kind", pa.string())])


@dataclass
class TrustReport:
    fqn: str
    trusted: bool
    reasons: list[str] = field(default_factory=list)
    """Why this asset itself fails the rule (empty when its own checks pass)."""
    untrusted_upstream: list[str] = field(default_factory=list)
    """Upstream assets that fail their own checks."""

    def to_dict(self) -> dict:
        return {"fqn": self.fqn, "trusted": self.trusted, "reasons": self.reasons,
                "untrusted_upstream": self.untrusted_upstream}


class SemanticGraph:
    def __init__(self, path: str = ":memory:", con: duckdb.DuckDBPyConnection | None = None):
        self.con = con or duckdb.connect(path)
        self.con.execute(SCHEMA)

    # ------------------------------------------------------------------ loading
    def load(self, rows: GraphRows) -> None:
        """Replace the graph with `rows`. Duplicate nodes keep their first definition."""
        nodes = pa.Table.from_pylist(
            [dict(zip(_NODE_SCHEMA.names, r)) for r in rows.nodes], schema=_NODE_SCHEMA)
        edges = pa.Table.from_pylist(
            [dict(zip(_EDGE_SCHEMA.names, r)) for r in rows.edges], schema=_EDGE_SCHEMA)
        self.con.register("_nodes_in", nodes)
        self.con.register("_edges_in", edges)
        try:
            self.con.execute("BEGIN")
            self.con.execute("DELETE FROM sg_edge")
            self.con.execute("DELETE FROM sg_node")
            self.con.execute("""
                INSERT INTO sg_node
                SELECT fqn, any_value(kind), any_value(name), any_value(description), any_value(status)
                FROM _nodes_in GROUP BY fqn""")
            self.con.execute("INSERT INTO sg_edge SELECT DISTINCT src, dst, kind FROM _edges_in")
            self.con.execute("COMMIT")
        except Exception:
            self.con.execute("ROLLBACK")
            raise
        finally:
            self.con.unregister("_nodes_in")
            self.con.unregister("_edges_in")

    # ------------------------------------------------------------------ basic lookups
    def node(self, fqn: str) -> dict | None:
        row = self.con.execute(
            "SELECT fqn, kind, name, description, status FROM sg_node WHERE fqn = ?", [fqn]).fetchone()
        return dict(zip(("fqn", "kind", "name", "description", "status"), row)) if row else None

    def neighbors(self, fqn: str) -> dict[str, list[dict]]:
        """Every edge touching `fqn`, grouped as `out:<kind>` and `in:<kind>`."""
        out: dict[str, list[dict]] = {}
        for direction, sql in (
            ("out", "SELECT e.kind, e.dst, n.kind FROM sg_edge e LEFT JOIN sg_node n ON n.fqn = e.dst WHERE e.src = ?"),
            ("in", "SELECT e.kind, e.src, n.kind FROM sg_edge e LEFT JOIN sg_node n ON n.fqn = e.src WHERE e.dst = ?"),
        ):
            for kind, other, other_kind in self.con.execute(sql, [fqn]).fetchall():
                out.setdefault(f"{direction}:{kind}", []).append({"fqn": other, "kind": other_kind})
        return out

    # ------------------------------------------------------------------ lineage
    def _walk(self, fqn: str, forward: bool, max_depth: int) -> list[tuple[str, int]]:
        """Nodes reachable from `fqn` over FEEDS edges, with their shortest distance."""
        a, b = ("src", "dst") if forward else ("dst", "src")
        sql = f"""
            WITH RECURSIVE walk(fqn, depth) AS (
                SELECT {b}, 1 FROM sg_edge WHERE {a} = ? AND kind = 'feeds'
                UNION
                SELECT e.{b}, w.depth + 1
                FROM walk w JOIN sg_edge e ON e.{a} = w.fqn AND e.kind = 'feeds'
                WHERE w.depth < ?
            )
            SELECT fqn, min(depth) AS depth FROM walk GROUP BY fqn ORDER BY depth, fqn
        """
        return [(r[0], r[1]) for r in self.con.execute(sql, [fqn, max_depth]).fetchall()]

    def downstream(self, fqn: str, max_depth: int = MAX_DEPTH) -> list[tuple[str, int]]:
        return self._walk(fqn, True, max_depth)

    def upstream(self, fqn: str, max_depth: int = MAX_DEPTH) -> list[tuple[str, int]]:
        return self._walk(fqn, False, max_depth)

    def impact(self, fqn: str, max_depth: int = MAX_DEPTH) -> dict:
        """What breaks if `fqn` (a table or a column) changes: downstream assets by kind."""
        reached = self.downstream(fqn, max_depth)
        kinds = dict(self.con.execute(
            "SELECT fqn, kind FROM sg_node WHERE fqn IN (SELECT unnest(?))",
            [[f for f, _ in reached]]).fetchall()) if reached else {}
        by_kind: dict[str, list[dict]] = {}
        for f, depth in reached:
            by_kind.setdefault(kinds.get(f, "unknown"), []).append({"fqn": f, "depth": depth})
        return {"fqn": fqn, "total": len(reached), "by_kind": by_kind}

    # ------------------------------------------------------------------ semantics
    def assets_for_term(self, term_fqn: str, include_related: bool = True) -> list[dict]:
        """Tables and dashboards that carry a glossary term, directly or through a column."""
        terms = [term_fqn]
        if include_related:
            terms += [r[0] for r in self.con.execute(
                "SELECT dst FROM sg_edge WHERE src = ? AND kind = 'related' "
                "UNION SELECT src FROM sg_edge WHERE dst = ? AND kind = 'related'",
                [term_fqn, term_fqn]).fetchall()]
        sql = """
            SELECT DISTINCT coalesce(owner_table.src, n.fqn) AS asset, t.dst AS term
            FROM sg_edge t
            JOIN sg_node n ON n.fqn = t.src
            LEFT JOIN sg_edge owner_table ON owner_table.dst = n.fqn AND owner_table.kind = 'has_column'
            WHERE t.kind = 'tagged' AND t.dst IN (SELECT unnest(?))
            ORDER BY asset, term
        """
        return [{"fqn": a, "via_term": t} for a, t in self.con.execute(sql, [terms]).fetchall()]

    # ------------------------------------------------------------------ trust
    def local_checks(self, fqn: str) -> list[str]:
        """The asset's own governance checks. Returns the failures; empty means it passes."""
        reasons = []
        owners = self.con.execute(
            "SELECT count(*) FROM sg_edge WHERE src = ? AND kind = 'owned_by'", [fqn]).fetchone()[0]
        if owners == 0:
            reasons.append("no owner")
        terms = self.con.execute("""
            SELECT count(*) FROM sg_edge
            WHERE kind = 'tagged' AND (src = ? OR src IN (
                SELECT dst FROM sg_edge WHERE src = ? AND kind = 'has_column'))""", [fqn, fqn]).fetchone()[0]
        if terms == 0:
            reasons.append("no glossary term")
        statuses = [r[0] for r in self.con.execute("""
            SELECT n.status FROM sg_edge e JOIN sg_node n ON n.fqn = e.dst
            WHERE e.src = ? AND e.kind = 'tested_by'""", [fqn]).fetchall()]
        if not statuses:
            reasons.append("no quality tests")
        elif any(s != "Success" for s in statuses):
            failing = sum(s != "Success" for s in statuses)
            reasons.append(f"{failing} of {len(statuses)} tests not passing")
        return reasons

    def trust(self, fqn: str) -> TrustReport:
        """Spec §6: an asset is trusted when it has an owner, glossary links and passing tests,
        and so does everything upstream of it."""
        reasons = self.local_checks(fqn)
        untrusted_upstream = []
        for up, _depth in self.upstream(fqn):
            if self.local_checks(up):
                untrusted_upstream.append(up)
        return TrustReport(fqn, not reasons and not untrusted_upstream, reasons, sorted(untrusted_upstream))

    def data_assets(self) -> list[str]:
        kinds = [k.value for k in (NodeKind.TABLE, NodeKind.DASHBOARD)]
        return [r[0] for r in self.con.execute(
            "SELECT fqn FROM sg_node WHERE kind IN (SELECT unnest(?)) ORDER BY fqn", [kinds]).fetchall()]

    def trust_report(self) -> list[TrustReport]:
        """Trust for every table and dashboard; the nightly governance flow runs this."""
        return [self.trust(fqn) for fqn in self.data_assets()]

    # ------------------------------------------------------------------ stats
    def stats(self) -> dict:
        nodes = dict(self.con.execute("SELECT kind, count(*) FROM sg_node GROUP BY kind").fetchall())
        edges = dict(self.con.execute("SELECT kind, count(*) FROM sg_edge GROUP BY kind").fetchall())
        return {"nodes": nodes, "edges": edges}


def build(rows: GraphRows, path: str = ":memory:") -> SemanticGraph:
    graph = SemanticGraph(path)
    graph.load(rows)
    return graph


__all__ = ["SemanticGraph", "TrustReport", "build", "EdgeKind", "NodeKind"]
