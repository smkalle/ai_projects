"""The demo's steps as plain functions. The CLI and the Prefect flow both call these.

    fetch → build (models + tests) → graph → report (trust-gated) → graph again
          → publish to OpenMetadata → load trusted products into Astra
"""

from __future__ import annotations

import json
from pathlib import Path

from ..semantic_graph import SemanticGraph, catalog_to_rows
from . import astra_load, catalog, openmetadata_publish, report, warehouse
from .paths import DataDir
from .sources import online_retail, openfoodfacts, sample, shop_orders

SOURCES = ("online-retail", "openfoodfacts")


def fetch(d: DataDir, source: str = "all", verify: bool = True, categories=None, country: str = "united-kingdom",
          pages: int = 1, log=print) -> list[Path]:
    d.ensure()
    if source == "sample":
        paths = sample.fetch(d.raw)
        log("  wrote the offline sample (generated, no network)")
        return paths
    out = []
    if source in ("all", "online-retail"):
        log("  Online Retail II (UCI, CC BY 4.0): downloading ~45 MB once, then cached")
        out.append(online_retail.fetch(d.cache, d.raw, verify=verify))
    if source in ("all", "openfoodfacts"):
        log("  Open Food Facts (ODbL): a few searches, spaced out for the API's rate limit")
        out.append(openfoodfacts.fetch(d.cache, d.raw, categories or openfoodfacts.DEFAULT_CATEGORIES,
                                       country, pages))
    for p in out:
        log(f"  {p}")
    return out


def build(d: DataDir, log=print) -> dict:
    path, n = shop_orders.export(d.shop_db, d.raw)  # agent orders from the UCP shop are a source too
    log(f"  exported {n:,} shop order lines to {path.name}")
    con = warehouse.connect(d.warehouse)
    try:
        runs, results = warehouse.build(con, d.raw, log=log)
    finally:
        con.close()
    return {"models": len(runs), "tests": len(results),
            "failed": [f"{r.model}.{r.test}" for r in results if r.status != "Success"]}


def graph(d: DataDir, log=print) -> SemanticGraph:
    """Write the manifest (catalog.json) and load it into the semantic graph (graph.duckdb)."""
    con = warehouse.connect(d.warehouse, read_only=True)
    try:
        manifest = catalog.build_manifest(con)
    finally:
        con.close()
    tmp = d.manifest.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest, indent=1, default=str))
    tmp.replace(d.manifest)  # atomic, so a running shop never reads half a manifest
    g = SemanticGraph(str(d.root / "graph.duckdb"))
    g.load(catalog_to_rows(manifest))
    untrusted = [r.fqn for r in g.trust_report() if not r.trusted]
    log(f"  manifest {d.manifest}; graph {d.root / 'graph.duckdb'}: {len(untrusted)} untrusted assets")
    for f in untrusted:
        log(f"    untrusted: {f}")
    return g


def render(d: DataDir, allow_untrusted: bool = False, log=print) -> list[dict]:
    g = graph(d, log=lambda *a: None)
    con = warehouse.connect(d.warehouse)
    try:
        runs = report.render_all(con, g, d.reports, allow_untrusted=allow_untrusted, log=log)
    finally:
        con.close()
        g.con.close()
    graph(d, log=log)  # the reports' own checks are now in the manifest
    return runs


def publish(d: DataDir, dry_run: bool = False, report_base_url: str = "http://localhost:8000/", log=print) -> dict:
    manifest = json.loads(d.manifest.read_text())
    dump = d.root / "openmetadata-requests.json"
    p = openmetadata_publish.publish(manifest, dry_run=dry_run, report_base_url=report_base_url,
                                     dump_to=dump, log=log)
    log(f"  {'dry run: ' if dry_run else ''}{len(p.requests)} requests (written to {dump})")
    return {"requests": len(p.requests), "dry_run": dry_run}


def load_astra(d: DataDir, dry_run: bool = False, allow_untrusted: bool = False, log=print) -> dict:
    g = SemanticGraph(str(d.root / "graph.duckdb"))
    include = set()
    for t in ("stg.products", "stg.catalog_products"):
        tr = g.trust(catalog.table_fqn(t))
        if tr.trusted or allow_untrusted:
            include.add(t)
        else:
            log(f"  skipping {t}: untrusted ({'; '.join(tr.reasons) or 'upstream'})")
    g.con.close()
    con = warehouse.connect(d.warehouse, read_only=True)
    try:
        docs = astra_load.documents(con, include)
    finally:
        con.close()
    n = astra_load.load(docs, dry_run=dry_run, dump_to=d.root / "astra-products.jsonl", log=log)
    return {"documents": n, "tables": sorted(include), "dry_run": dry_run}
