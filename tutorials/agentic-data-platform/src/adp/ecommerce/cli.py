"""adp-ecommerce: set up and showcase the open ecommerce data platform.

    adp-ecommerce demo --sample        # offline, seconds: every step with generated data
    adp-ecommerce demo                 # real open data: UCI Online Retail II + Open Food Facts
    adp-ecommerce fetch|build|graph|report|publish-openmetadata|load-astra|search ...

Data lives in $ADP_DATA_DIR (default: data/ecommerce in the tutorial folder).
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
import time

from . import pipeline
from .paths import DataDir
from .sources import openfoodfacts


def _step(name: str):
    print(f"\n== {name}", flush=True)
    return time.perf_counter()


def main(argv: list[str] | None = None) -> int:
    if hasattr(signal, "SIGPIPE"):  # behave like a Unix tool when piped to head
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    p = argparse.ArgumentParser(prog="adp-ecommerce", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data-dir", help="default: $ADP_DATA_DIR or data/ecommerce")
    sub = p.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("fetch", help="download the open datasets (or write the offline sample)")
    f.add_argument("--source", choices=["all", "sample", *pipeline.SOURCES], default="all")
    f.add_argument("--no-verify", action="store_true", help="accept a changed Online Retail II file")
    f.add_argument("--categories", help=f"Open Food Facts categories (default: {','.join(openfoodfacts.DEFAULT_CATEGORIES)})")
    f.add_argument("--country", default="united-kingdom", help="Open Food Facts country tag")
    f.add_argument("--pages", type=int, default=1, help="Open Food Facts pages of 100 per category")

    sub.add_parser("build", help="build the DuckDB warehouse and run its data quality tests")
    sub.add_parser("graph", help="write catalog.json and load the semantic graph")
    r = sub.add_parser("report", help="render the HTML reports (blocked when inputs are untrusted)")
    r.add_argument("--allow-untrusted", action="store_true")
    o = sub.add_parser("publish-openmetadata", help="push the catalog to OpenMetadata")
    o.add_argument("--dry-run", action="store_true", help="write the requests to a file, send nothing")
    o.add_argument("--report-base-url", default="http://localhost:8000/")
    a = sub.add_parser("load-astra", help="load trusted products into Astra DB with vectorize")
    a.add_argument("--dry-run", action="store_true")
    a.add_argument("--allow-untrusted", action="store_true")
    s = sub.add_parser("search", help="semantic product search in Astra DB")
    s.add_argument("query")
    s.add_argument("--limit", type=int, default=5)
    s.add_argument("--source", choices=["online_retail_ii", "open_food_facts"])
    d = sub.add_parser("demo", help="run every step")
    d.add_argument("--sample", action="store_true", help="offline generated data instead of the open datasets")
    d.add_argument("--live", action="store_true",
                   help="really publish to OpenMetadata and load Astra (needs their credentials in the environment)")

    args = p.parse_args(argv)
    data = DataDir(args.data_dir) if args.data_dir else DataDir.default()
    data.ensure()

    if args.cmd == "fetch":
        cats = tuple(args.categories.split(",")) if args.categories else None
        pipeline.fetch(data, args.source, not args.no_verify, cats, args.country, args.pages)
    elif args.cmd == "build":
        out = pipeline.build(data)
        return 0 if out["models"] else 1
    elif args.cmd == "graph":
        pipeline.graph(data).con.close()
    elif args.cmd == "report":
        pipeline.render(data, args.allow_untrusted)
    elif args.cmd == "publish-openmetadata":
        pipeline.publish(data, args.dry_run, args.report_base_url)
    elif args.cmd == "load-astra":
        pipeline.load_astra(data, args.dry_run, args.allow_untrusted)
    elif args.cmd == "search":
        from .astra_load import search
        for doc in search(args.query, args.limit, args.source):
            print(json.dumps(doc, default=str))
    elif args.cmd == "demo":
        t0 = time.perf_counter()
        _step("1/5 fetch")
        pipeline.fetch(data, "sample" if args.sample else "all")
        _step("2/5 build warehouse + data quality tests")
        pipeline.build(data)
        _step("3/5 semantic graph + trust-gated reports")
        pipeline.render(data)
        _step(f"4/5 OpenMetadata ({'live' if args.live else 'dry run'})")
        pipeline.publish(data, dry_run=not args.live)
        _step(f"5/5 Astra DB ({'live' if args.live else 'dry run'})")
        pipeline.load_astra(data, dry_run=not args.live)
        print(f"\nDone in {time.perf_counter() - t0:.1f}s. Next:\n"
              f"  python -m http.server -d {data.reports} 8000      # open http://localhost:8000/\n"
              f"  adp-graph ask --db {data.root / 'graph.duckdb'} is_trusted adp_reports.product_performance\n"
              f"  adp-graph ask --db {data.root / 'graph.duckdb'} impact "
              "adp_duckdb.ecommerce.raw.online_retail_lines.description")
    return 0


if __name__ == "__main__":
    sys.exit(main())
