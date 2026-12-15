"""DuckDB-backed semantic graph.

Two tables hold the graph: `sg_node(fqn, kind, name, description, status)` and
`sg_edge(src, dst, kind)`. DuckDB is the store of record: it persists the graph, answers the
join-shaped questions (neighbours, assets for a term) and is open to plain SQL.

Lineage walks and the trust rule do not run as SQL. They need many small, dependent lookups
(a recursive walk, then checks on every node it reaches), and in SQL each lookup is a query
with milliseconds of fixed cost. They run on `_Index`, an in-memory snapshot of the lineage
adjacency and every asset's governance checks, built from DuckDB with two set-based queries
on first use and dropped whenever the graph is reloaded. bench/README.md has the measurements.
"""

from __future__ import annotations

from collections.abc import Iterable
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

# One query evaluates the governance checks for a whole set of assets ($1, a list of FQNs).
_LOCAL_CHECKS_SQL = """
WITH asset AS (SELECT DISTINCT unnest($1::VARCHAR[]) AS fqn),
owned AS (
    SELECT DISTINCT e.src AS fqn FROM sg_edge e SEMI JOIN asset a ON a.fqn = e.src
    WHERE e.kind = 'owned_by'),
col AS (
    SELECT e.src AS fqn, e.dst AS col FROM sg_edge e SEMI JOIN asset a ON a.fqn = e.src
    WHERE e.kind = 'has_column'),
termed AS (
    SELECT DISTINCT e.src AS fqn FROM sg_edge e SEMI JOIN asset a ON a.fqn = e.src
    WHERE e.kind = 'tagged'
    UNION
    SELECT DISTINCT c.fqn FROM sg_edge e JOIN col c ON c.col = e.src WHERE e.kind = 'tagged'),
tests AS (
    SELECT e.src AS fqn, count(*) AS n,
           count(*) FILTER (WHERE n.status IS DISTINCT FROM 'Success') AS failing
    FROM sg_edge e SEMI JOIN asset a ON a.fqn = e.src
    JOIN sg_node n ON n.fqn = e.dst
    WHERE e.kind = 'tested_by' GROUP BY e.src)
SELECT a.fqn, o.fqn IS NOT NULL, t.fqn IS NOT NULL, coalesce(q.n, 0), coalesce(q.failing, 0)
FROM asset a
LEFT JOIN owned o ON o.fqn = a.fqn
LEFT JOIN termed t ON t.fqn = a.fqn
LEFT JOIN tests q ON q.fqn = a.fqn
"""


def _reasons(has_owner: bool, has_term: bool, n_tests: int, failing: int) -> list[str]:
    reasons = []
    if not has_owner:
        reasons.append("no owner")
    if not has_term:
        reasons.append("no glossary term")
    if n_tests == 0:
        reasons.append("no quality tests")
    elif failing:
        reasons.append(f"{failing} of {n_tests} tests not passing")
    return reasons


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


class _Index:
    """Read-only, in-memory view of the parts of the graph that get walked."""

    def __init__(self, con: duckdb.DuckDBPyConnection):
        self.con = con
        self.kind: dict[str, str] = dict(con.execute("SELECT fqn, kind FROM sg_node").fetchall())
        self.down: dict[str, list[str]] = dict(con.execute(
            "SELECT src, list(dst) FROM sg_edge WHERE kind = 'feeds' GROUP BY src").fetchall())
        self.up: dict[str, list[str]] = dict(con.execute(
            "SELECT dst, list(src) FROM sg_edge WHERE kind = 'feeds' GROUP BY dst").fetchall())
        self._checks: dict[str, list[str]] = {}

    @staticmethod
    def walk(start: str, adjacency: dict[str, list[str]], max_depth: int) -> list[tuple[str, int]]:
        """Breadth-first: every node reachable in 1..max_depth hops, at its shortest distance.
        `start` is included only if a cycle leads back to it, as with any other node."""
        depth_of: dict[str, int] = {}
        expanded = {start}
        frontier = [start]
        depth = 0
        while frontier and depth < max_depth:
            depth += 1
            nxt = []
            for node in frontier:
                for neighbour in adjacency.get(node, ()):
                    if neighbour not in depth_of:
                        depth_of[neighbour] = depth
                    if neighbour not in expanded:
                        expanded.add(neighbour)
                        nxt.append(neighbour)
            frontier = nxt
        return sorted(depth_of.items(), key=lambda item: (item[1], item[0]))

    def checks(self, fqns: Iterable[str]) -> dict[str, list[str]]:
        """Governance failures per asset, evaluated in one query for any not yet cached."""
        fqns = list(fqns)
        missing = [f for f in fqns if f not in self._checks]
        if missing:
            for fqn, *flags in self.con.execute(_LOCAL_CHECKS_SQL, [missing]).fetchall():
                self._checks[fqn] = _reasons(*flags)
        return {f: self._checks[f] for f in fqns}


class SemanticGraph:
    def __init__(self, path: str = ":memory:", con: duckdb.DuckDBPyConnection | None = None):
        self.con = con or duckdb.connect(path)
        self.con.execute(SCHEMA)
        self._index: _Index | None = None

    @property
    def index(self) -> _Index:
        if self._index is None:
            self._index = _Index(self.con)
        return self._index

    def refresh(self) -> None:
        """Drop the in-memory index. Call after writing to sg_node/sg_edge other than via load()."""
        self._index = None

    # ------------------------------------------------------------------ loading
    def load(self, rows: GraphRows) -> None:
        """Replace the graph with `rows`. Duplicate nodes keep their first definition."""
        nodes = _arrow(rows.nodes, _NODE_SCHEMA)
        edges = _arrow(rows.edges, _EDGE_SCHEMA)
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
            self.refresh()

    # ------------------------------------------------------------------ basic lookups
    def node(self, fqn: str) -> dict | None:
        row = self.con.execute(
            "SELECT fqn, kind, name, description, status FROM sg_node WHERE fqn = ?", [fqn]).fetchone()
        return dict(zip(("fqn", "kind", "name", "description", "status"), row)) if row else None

    def neighbors(self, fqn: str) -> dict[str, list[dict]]:
        """Every edge touching `fqn`, grouped as `out:<kind>` and `in:<kind>`."""
        out: dict[str, list[dict]] = {}
        for direction, sql in (
            ("out", "SELECT e.kind, e.dst, n.kind FROM sg_edge e LEFT JOIN sg_node n ON n.fqn = e.dst WHERE e.src = ? ORDER BY e.kind, e.dst"),
            ("in", "SELECT e.kind, e.src, n.kind FROM sg_edge e LEFT JOIN sg_node n ON n.fqn = e.src WHERE e.dst = ? ORDER BY e.kind, e.src"),
        ):
            for kind, other, other_kind in self.con.execute(sql, [fqn]).fetchall():
                out.setdefault(f"{direction}:{kind}", []).append({"fqn": other, "kind": other_kind})
        return out

    # ------------------------------------------------------------------ lineage
    def downstream(self, fqn: str, max_depth: int = MAX_DEPTH) -> list[tuple[str, int]]:
        """Nodes fed by `fqn` (directly or transitively), with their shortest distance."""
        return _Index.walk(fqn, self.index.down, max_depth)

    def upstream(self, fqn: str, max_depth: int = MAX_DEPTH) -> list[tuple[str, int]]:
        """Nodes that feed `fqn` (directly or transitively), with their shortest distance."""
        return _Index.walk(fqn, self.index.up, max_depth)

    def impact(self, fqn: str, max_depth: int = MAX_DEPTH) -> dict:
        """What breaks if `fqn` (a table or a column) changes: downstream assets by kind."""
        reached = self.downstream(fqn, max_depth)
        kinds = self.index.kind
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

    def narrower(self, concept: str) -> list[str]:
        """The concept and everything below it (subclasses, subproperties, narrower concepts)."""
        rows = self.con.execute("""
            WITH RECURSIVE down(fqn) AS (
                SELECT ?::VARCHAR
                UNION SELECT e.src FROM sg_edge e JOIN down d ON e.dst = d.fqn WHERE e.kind = 'broader'
            ) SELECT fqn FROM down ORDER BY fqn""", [concept]).fetchall()
        return [r[0] for r in rows]

    def assets_for_concept(self, concept: str, include_narrower: bool = True) -> list[dict]:
        """Tables whose rows are the concept, that are about it, or that have a column holding it
        (a property) or pointing at it (a link). `via` says how; `column` names the column."""
        concepts = self.narrower(concept) if include_narrower else [concept]
        sql = """
            SELECT DISTINCT coalesce(t.src, e.src) AS asset, e.kind AS via, e.dst AS concept,
                   CASE WHEN t.src IS NULL THEN NULL ELSE n.name END AS col
            FROM sg_edge e
            JOIN sg_node n ON n.fqn = e.src
            LEFT JOIN sg_edge t ON t.dst = e.src AND t.kind = 'has_column'
            WHERE e.kind IN ('represents', 'about', 'maps_to', 'refers_to') AND e.dst IN (SELECT unnest(?))
            ORDER BY asset, via, concept, col
        """
        return [{"fqn": a, "via": v, "concept": c, "column": col}
                for a, v, c, col in self.con.execute(sql, [concepts]).fetchall()]

    # ------------------------------------------------------------------ trust
    def local_checks(self, fqn: str) -> list[str]:
        """The asset's own governance checks. Returns the failures; empty means it passes."""
        return list(self.index.checks([fqn])[fqn])

    def trust(self, fqn: str) -> TrustReport:
        """Spec §6: an asset is trusted when it has an owner, glossary links and passing tests,
        and so does everything upstream of it."""
        upstream = [f for f, _ in self.upstream(fqn)]
        checks = self.index.checks([fqn, *upstream])
        bad_upstream = sorted(f for f in upstream if checks[f])
        reasons = list(checks[fqn])
        return TrustReport(fqn, not reasons and not bad_upstream, reasons, bad_upstream)

    def data_assets(self) -> list[str]:
        kinds = [k.value for k in (NodeKind.TABLE, NodeKind.DASHBOARD)]
        return [r[0] for r in self.con.execute(
            "SELECT fqn FROM sg_node WHERE kind IN (SELECT unnest(?)) ORDER BY fqn", [kinds]).fetchall()]

    def trust_report(self) -> list[TrustReport]:
        """Trust for every table and dashboard; the nightly governance flow runs this."""
        assets = self.data_assets()
        self.index.checks(assets)  # one query for the whole catalog, then every lookup is cached
        return [self.trust(fqn) for fqn in assets]

    # ------------------------------------------------------------------ stats
    def stats(self) -> dict:
        nodes = dict(self.con.execute("SELECT kind, count(*) FROM sg_node GROUP BY kind").fetchall())
        edges = dict(self.con.execute("SELECT kind, count(*) FROM sg_edge GROUP BY kind").fetchall())
        return {"nodes": nodes, "edges": edges}


def _arrow(rows: list[tuple], schema: pa.Schema) -> pa.Table:
    """Column-wise conversion: about 4x faster than building one dict per row."""
    if not rows:
        return schema.empty_table()
    columns = zip(*rows)
    return pa.Table.from_arrays([pa.array(col, type=f.type) for col, f in zip(columns, schema)],
                                schema=schema)


def build(rows: GraphRows, path: str = ":memory:") -> SemanticGraph:
    graph = SemanticGraph(path)
    graph.load(rows)
    return graph


__all__ = ["SemanticGraph", "TrustReport", "build", "EdgeKind", "NodeKind"]
