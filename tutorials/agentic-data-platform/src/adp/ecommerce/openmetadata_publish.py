"""Publish the ecommerce warehouse's manifest to OpenMetadata.

Sends teams, domains, the glossary, a CustomDatabase service with every table (columns, owners,
domain, glossary tags), a CustomDashboard service with the reports, table and column lineage,
and every data quality test with its latest result. Every call is an idempotent PUT (create or
update), so publishing again after a rebuild updates what is there.

Request bodies follow the OpenMetadata 2.1.1 JSON schemas (openmetadata-spec, tag
2.1.1-release): `createTable`, `createTestCase`, `createTestCaseResult`, `addLineage` and so on.
They have not been run against a live server in this tutorial's CI. Run with `--dry-run` first:
it writes every request to a JSON file instead of sending it.

Report checks (`inputs_trusted`) stay local: OpenMetadata test cases attach to tables only.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from urllib.parse import quote

import httpx

from .catalog import DASHBOARD_SERVICE, DATABASE, SERVICE

_COLUMN_FIELDS = ("name", "dataType", "dataLength", "arrayDataType", "dataTypeDisplay", "description", "tags")


@dataclass
class Publisher:
    http: httpx.Client | None  # None: dry run
    report_base_url: str = "http://localhost:8000/"
    requests: list[dict] = field(default_factory=list)
    ids: dict[str, str] = field(default_factory=dict)  # "type:fqn" -> server id

    def send(self, method: str, path: str, body: dict, key: str | None = None) -> dict:
        self.requests.append({"method": method, "path": path, "body": body})
        if self.http is None:
            resp = {"id": f"dry-run:{key or path}", "fullyQualifiedName": key}
        else:
            r = self.http.request(method, path, json=body)
            if r.is_error:
                raise RuntimeError(f"{method} {path} -> {r.status_code}: {r.text[:500]}")
            resp = r.json()
        if key:
            self.ids[key] = resp.get("id")
        return resp

    def ref(self, key: str, type_: str) -> dict:
        return {"id": self.ids[key], "type": type_}

    # ------------------------------------------------------------------
    def publish(self, manifest: dict, log=print) -> dict:
        teams, domains = manifest["teams"], manifest["domains"]
        for t in teams:
            self.send("PUT", "/v1/teams", {"name": t["name"], "teamType": "Group",
                                           "description": t["description"]}, f"team:{t['name']}")
        for d in domains:
            self.send("PUT", "/v1/domains", {"name": d["name"], "description": d["description"],
                                             "domainType": "Aggregate"}, f"domain:{d['name']}")
        log(f"  {len(teams)} teams, {len(domains)} domains")

        g = manifest["glossary"]
        self.send("PUT", "/v1/glossaries", {"name": g["name"], "description": g["description"]},
                  f"glossary:{g['name']}")
        terms = manifest["glossaryTerms"]
        # Related terms must exist before they can be referenced: create all, then link.
        for with_related in (False, True):
            for t in terms:
                body = {"glossary": t["glossary"], "name": t["name"], "displayName": t["displayName"],
                        "description": t["description"]}
                if with_related:
                    if not t["relatedTerms"]:
                        continue
                    body["relatedTerms"] = [r["fullyQualifiedName"] for r in t["relatedTerms"]]
                self.send("PUT", "/v1/glossaryTerms", body, f"glossaryTerm:{t['fullyQualifiedName']}")
        log(f"  glossary {g['name']}: {len(terms)} terms")

        self.send("PUT", "/v1/services/databaseServices", {
            "name": SERVICE, "serviceType": "CustomDatabase",
            "description": "DuckDB warehouse of the open ecommerce demo (metadata pushed by adp-ecommerce).",
            "connection": {"config": {"type": "CustomDatabase"}}}, f"databaseService:{SERVICE}")
        self.send("PUT", "/v1/databases", {"name": DATABASE, "service": SERVICE},
                  f"database:{SERVICE}.{DATABASE}")
        for schema in sorted({t["databaseSchema"] for t in manifest["tables"]}):
            self.send("PUT", "/v1/databaseSchemas", {"name": schema.rsplit(".", 1)[1],
                                                     "database": f"{SERVICE}.{DATABASE}"},
                      f"databaseSchema:{schema}")

        owners = lambda e: [self.ref(f"team:{o['name']}", "team") for o in e["owners"]]  # noqa: E731
        for t in manifest["tables"]:
            self.send("PUT", "/v1/tables", {
                "name": t["name"], "databaseSchema": t["databaseSchema"], "description": t["description"],
                "tableType": t["tableType"],
                "columns": [{k: c[k] for k in _COLUMN_FIELDS if c.get(k) not in (None, [])} for c in t["columns"]],
                "owners": owners(t), "domains": [d["fullyQualifiedName"] for d in t["domains"]],
                "tags": t["tags"]}, f"table:{t['fullyQualifiedName']}")
        log(f"  {len(manifest['tables'])} tables")

        self.send("PUT", "/v1/services/dashboardServices", {
            "name": DASHBOARD_SERVICE, "serviceType": "CustomDashboard",
            "description": "HTML reports rendered by adp-ecommerce.",
            "connection": {"config": {"type": "CustomDashboard"}}}, f"dashboardService:{DASHBOARD_SERVICE}")
        for d in manifest["dashboards"]:
            self.send("PUT", "/v1/dashboards", {
                "name": d["name"], "displayName": d["displayName"], "description": d["description"],
                "service": DASHBOARD_SERVICE, "sourceUrl": self.report_base_url + f"{d['name']}.html",
                "owners": owners(d), "domains": [x["fullyQualifiedName"] for x in d["domains"]],
                "tags": d["tags"]}, f"dashboard:{d['fullyQualifiedName']}")
        log(f"  {len(manifest['dashboards'])} reports")

        by_id = {t["id"]: ("table", t["fullyQualifiedName"]) for t in manifest["tables"]}
        by_id |= {d["id"]: ("dashboard", d["fullyQualifiedName"]) for d in manifest["dashboards"]}
        for e in manifest["lineage"]:
            (ft, ff), (tt, tf) = by_id[e["fromEntity"]], by_id[e["toEntity"]]
            details = {"source": e["lineageDetails"]["source"]}
            if e["lineageDetails"]["columnsLineage"]:
                details["columnsLineage"] = e["lineageDetails"]["columnsLineage"]
            self.send("PUT", "/v1/lineage", {"edge": {
                "fromEntity": self.ref(f"{ft}:{ff}", ft), "toEntity": self.ref(f"{tt}:{tf}", tt),
                "lineageDetails": details}})
        log(f"  {len(manifest['lineage'])} lineage edges")

        published = skipped = 0
        for tc in manifest["testCases"]:
            if not tc["entityLink"].startswith("<#E::table::"):
                skipped += 1
                continue
            resp = self.send("PUT", "/v1/dataQuality/testCases", {
                "name": tc["name"], "testDefinition": tc["testDefinition"], "entityLink": tc["entityLink"],
                "parameterValues": tc["parameterValues"],
                **({"description": tc["description"]} if tc.get("description") else {})},
                f"testCase:{tc['fullyQualifiedName']}")
            fqn = resp.get("fullyQualifiedName") or tc["fullyQualifiedName"]
            res = tc["testCaseResult"]
            failing = res["result"].split()[0]
            self.send("POST", f"/v1/dataQuality/testCases/testCaseResults/{quote(fqn, safe='')}", {
                "timestamp": res["timestamp"], "testCaseStatus": res["testCaseStatus"], "result": res["result"],
                "testResultValue": [{"name": "failingRows" if failing.isdigit() else "result", "value": failing}]})
            published += 1
        log(f"  {published} test cases with results ({skipped} report checks kept local)")
        return {"requests": len(self.requests), "testCases": published}


def publish(manifest: dict, dry_run: bool = False, report_base_url: str = "http://localhost:8000/",
            dump_to=None, log=print) -> Publisher:
    http = None
    if not dry_run:
        from ..semantic_graph.openmetadata import OpenMetadata
        http = OpenMetadata().http
    p = Publisher(http, report_base_url)
    try:
        p.publish(manifest, log)
    finally:
        if dump_to:
            dump_to.write_text(json.dumps(p.requests, indent=1, default=str))
        if http is not None:
            http.close()
    return p
