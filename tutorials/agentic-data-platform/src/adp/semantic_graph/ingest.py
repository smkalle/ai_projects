"""Turn OpenMetadata API payloads into semantic-graph nodes and edges.

Input is a *catalog*: a dict of lists, each item shaped like the OpenMetadata REST API returns it
(only the fields used here are read):

    {
      "tables":        [GET /api/v1/tables?fields=columns,owners,tags,domains ... .data[]],
      "dashboards":    [GET /api/v1/dashboards?fields=owners,tags,domains ... .data[]],
      "glossaryTerms": [GET /api/v1/glossaryTerms?fields=relatedTerms ... .data[]],
      "testCases":     [GET /api/v1/dataQuality/testCases?fields=testCaseResult ... .data[]],
      "lineage":       [edge objects from GET /api/v1/lineage/... .downstreamEdges[]],
    }

`openmetadata.fetch_catalog` produces this from a live server; `fixtures.synthetic_catalog`
produces it offline.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from .ontology import EdgeKind, NodeKind

# <#E::table::svc.db.schema.orders::columns::amount>  ->  ("table", "svc.db.schema.orders", "amount")
_ENTITY_LINK = re.compile(r"^<#E::(?P<type>[^:]+)::(?P<fqn>.+?)(?:::columns::(?P<column>.+))?>$")


@dataclass
class GraphRows:
    nodes: list[tuple[str, str, str, str | None, str | None]] = field(default_factory=list)
    """(fqn, kind, name, description, status)"""
    edges: list[tuple[str, str, str]] = field(default_factory=list)
    """(src_fqn, dst_fqn, kind)"""

    def node(self, fqn: str, kind: NodeKind, name: str | None = None,
             description: str | None = None, status: str | None = None) -> None:
        self.nodes.append((fqn, kind.value, name or fqn.rsplit(".", 1)[-1], description, status))

    def edge(self, src: str, dst: str, kind: EdgeKind) -> None:
        self.edges.append((src, dst, kind.value))


def _refs(entity: dict, plural: str, singular: str) -> Iterable[dict]:
    """OpenMetadata 1.x used `owner`/`domain`; 2.x uses `owners`/`domains`. Accept both."""
    many = entity.get(plural) or []
    one = entity.get(singular)
    return [*many, one] if one else many


def _glossary_tags(entity: dict) -> Iterable[str]:
    for tag in entity.get("tags") or []:
        if tag.get("source") == "Glossary":
            yield tag["tagFQN"]


def _asset_links(rows: GraphRows, fqn: str, entity: dict, seen: set[str]) -> None:
    for owner in _refs(entity, "owners", "owner"):
        owner_fqn = owner.get("fullyQualifiedName") or owner["name"]
        if owner_fqn not in seen:
            seen.add(owner_fqn)
            rows.node(owner_fqn, NodeKind.OWNER, owner.get("displayName") or owner.get("name"))
        rows.edge(fqn, owner_fqn, EdgeKind.OWNED_BY)
    for domain in _refs(entity, "domains", "domain"):
        domain_fqn = domain["fullyQualifiedName"]
        if domain_fqn not in seen:
            seen.add(domain_fqn)
            rows.node(domain_fqn, NodeKind.DOMAIN, domain.get("name"))
        rows.edge(fqn, domain_fqn, EdgeKind.IN_DOMAIN)
    for term in _glossary_tags(entity):
        rows.edge(fqn, term, EdgeKind.TAGGED)


def catalog_to_rows(catalog: dict) -> GraphRows:
    rows = GraphRows()
    seen: set[str] = set()
    id_to_fqn: dict[str, str] = {}

    for term in catalog.get("glossaryTerms", []):
        fqn = term["fullyQualifiedName"]
        seen.add(fqn)
        rows.node(fqn, NodeKind.GLOSSARY_TERM, term.get("name"), term.get("description"))
        for rel in term.get("relatedTerms") or []:
            rows.edge(fqn, rel["fullyQualifiedName"], EdgeKind.RELATED)

    for table in catalog.get("tables", []):
        fqn = table["fullyQualifiedName"]
        id_to_fqn[table["id"]] = fqn
        rows.node(fqn, NodeKind.TABLE, table.get("name"), table.get("description"))
        _asset_links(rows, fqn, table, seen)
        for col in table.get("columns") or []:
            col_fqn = col.get("fullyQualifiedName") or f"{fqn}.{col['name']}"
            rows.node(col_fqn, NodeKind.COLUMN, col["name"], col.get("description"))
            rows.edge(fqn, col_fqn, EdgeKind.HAS_COLUMN)
            for term in _glossary_tags(col):
                rows.edge(col_fqn, term, EdgeKind.TAGGED)

    for dash in catalog.get("dashboards", []):
        fqn = dash["fullyQualifiedName"]
        id_to_fqn[dash["id"]] = fqn
        rows.node(fqn, NodeKind.DASHBOARD, dash.get("name"), dash.get("description"))
        _asset_links(rows, fqn, dash, seen)

    for tc in catalog.get("testCases", []):
        fqn = tc["fullyQualifiedName"]
        result = tc.get("testCaseResult") or {}
        rows.node(fqn, NodeKind.TEST_CASE, tc.get("name"), None, result.get("testCaseStatus"))
        m = _ENTITY_LINK.match(tc["entityLink"])
        if m:
            # Column tests count for the table: the trust rule is evaluated per table.
            rows.edge(m["fqn"], fqn, EdgeKind.TESTED_BY)

    _ontology(rows, catalog.get("ontology"), catalog.get("tables", []))

    for edge in catalog.get("lineage", []):
        src = id_to_fqn.get(edge["fromEntity"])
        dst = id_to_fqn.get(edge["toEntity"])
        if src is None or dst is None:
            continue  # an endpoint outside the fetched catalog
        rows.edge(src, dst, EdgeKind.FEEDS)
        details = edge.get("lineageDetails") or {}
        for cl in details.get("columnsLineage") or []:
            for from_col in cl.get("fromColumns") or []:
                rows.edge(from_col, cl["toColumn"], EdgeKind.FEEDS)

    return rows


def _ontology(rows: GraphRows, onto: dict | None, tables: list[dict]) -> None:
    """Concept nodes (named by CURIE, e.g. eco:Order) and the edges binding the catalog to them."""
    if not onto:
        return
    name = {c["iri"]: c["name"] for c in onto.get("concepts", [])}
    for c in onto.get("concepts", []):
        rows.node(c["name"], NodeKind.CONCEPT, c["label"], c.get("description"))
        for parent in c.get("parents") or []:
            if parent in name:
                rows.edge(c["name"], name[parent], EdgeKind.BROADER)
        if c.get("term"):
            rows.edge(c["term"], c["name"], EdgeKind.DENOTES)
    known = {t["fullyQualifiedName"] for t in tables}
    for b in onto.get("bindings", []):
        table = b["table"]
        if table not in known:
            continue
        for cls in [b["class"], *(t["class"] for t in b.get("types", []))]:
            rows.edge(table, name[cls], EdgeKind.REPRESENTS)
        for col, prop in b.get("columns", {}).items():
            rows.edge(f"{table}.{col}", name[prop], EdgeKind.MAPS_TO)
        for col, link in b.get("links", {}).items():
            rows.edge(f"{table}.{col}", name[link["property"]], EdgeKind.MAPS_TO)
            rows.edge(f"{table}.{col}", name[link["target"]], EdgeKind.REFERS_TO)
    for a in onto.get("about", []):
        if a["table"] in known:
            for c in a["concepts"]:
                rows.edge(a["table"], name[c], EdgeKind.ABOUT)
