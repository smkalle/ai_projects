"""Read the catalog from a live OpenMetadata server, and query its own knowledge graph.

Two ways to get a semantic graph from OpenMetadata:

1. `fetch_catalog` pulls entities and lineage over the REST API and `catalog_to_rows` turns them
   into the local DuckDB graph. Works on any OpenMetadata release; no extra service.
2. `SparqlClient` queries OpenMetadata's native RDF knowledge graph (2.1+, Beta, needs the
   Fuseki overlay: infra/local/docker-compose.semantic-graph.yml). Richer (full ontology,
   inference, SHACL) but admin-only over REST.

Environment: OPENMETADATA_HOST_PORT (e.g. http://localhost:8585/api) and
OPENMETADATA_JWT_TOKEN (a bot token).
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import httpx

PAGE = 500


class OpenMetadata:
    def __init__(self, host_port: str | None = None, token: str | None = None, timeout: float = 60):
        base = (host_port or os.environ["OPENMETADATA_HOST_PORT"]).rstrip("/")
        token = token or os.environ["OPENMETADATA_JWT_TOKEN"]
        self.http = httpx.Client(base_url=base, timeout=timeout,
                                 headers={"Authorization": f"Bearer {token}"})

    def close(self) -> None:
        self.http.close()

    def _list(self, path: str, fields: str | None = None) -> Iterator[dict]:
        params: dict = {"limit": PAGE}
        if fields:
            params["fields"] = fields
        while True:
            body = self.http.get(path, params=params).raise_for_status().json()
            yield from body.get("data", [])
            after = (body.get("paging") or {}).get("after")
            if not after:
                return
            params["after"] = after

    def _downstream_edges(self, entity_type: str, fqn: str) -> list[dict]:
        body = self.http.get(f"/v1/lineage/{entity_type}/name/{fqn}",
                             params={"upstreamDepth": 0, "downstreamDepth": 1}
                             ).raise_for_status().json()
        return body.get("downstreamEdges") or []

    def fetch_catalog(self, lineage_workers: int = 8) -> dict:
        tables = list(self._list("/v1/tables", "columns,owners,tags,domains"))
        dashboards = list(self._list("/v1/dashboards", "owners,tags,domains"))
        catalog = {
            "tables": tables,
            "dashboards": dashboards,
            "glossaryTerms": list(self._list("/v1/glossaryTerms", "relatedTerms")),
            "testCases": list(self._list("/v1/dataQuality/testCases", "testCaseResult")),
        }
        # One lineage call per table: the slow part on a large catalog, so run them concurrently.
        with ThreadPoolExecutor(lineage_workers) as pool:
            batches = pool.map(lambda t: self._downstream_edges("table", t["fullyQualifiedName"]), tables)
            catalog["lineage"] = [edge for batch in batches for edge in batch]
        return catalog


class SparqlClient:
    """OpenMetadata's knowledge graph over /api/v1/rdf/sparql (admin token required)."""

    PREFIXES = "PREFIX om: <https://open-metadata.org/ontology/>\n"

    def __init__(self, om: OpenMetadata):
        self.http = om.http

    def status(self) -> dict:
        return self.http.get("/v1/rdf/status").raise_for_status().json()

    def select(self, query: str, inference: str = "none") -> list[dict]:
        body = self.http.post("/v1/rdf/sparql", json={
            "query": self.PREFIXES + query, "format": "json", "inference": inference,
        }).raise_for_status().json()
        return [{k: v["value"] for k, v in b.items()} for b in body["results"]["bindings"]]

    def downstream(self, fqn: str) -> list[str]:
        """Same question as SemanticGraph.downstream, asked of OpenMetadata's own graph."""
        rows = self.select(f"""
            SELECT DISTINCT ?fqn WHERE {{
              ?src om:fullyQualifiedName "{_escape(fqn)}" .
              ?src om:downstream+ ?dst .
              ?dst om:fullyQualifiedName ?fqn .
            }}""")
        return sorted(r["fqn"] for r in rows)

    def assets_for_term(self, term_fqn: str) -> list[str]:
        rows = self.select(f"""
            SELECT DISTINCT ?fqn WHERE {{
              ?term om:fullyQualifiedName "{_escape(term_fqn)}" .
              ?asset om:hasGlossaryTerm ?term ;
                     om:fullyQualifiedName ?fqn .
            }}""")
        return sorted(r["fqn"] for r in rows)


def _escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')
