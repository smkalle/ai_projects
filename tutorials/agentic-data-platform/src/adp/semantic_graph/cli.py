"""adp-graph: build the semantic graph and ask it questions.

    adp-graph build --synthetic 5000 --db graph.duckdb
    adp-graph build --openmetadata --db graph.duckdb
    adp-graph ask impact warehouse.analytics.raw.raw_1 --db graph.duckdb
    adp-graph trust-report --db graph.duckdb
"""

from __future__ import annotations

import argparse
import json
import signal
import sys

from . import tools
from .fixtures import synthetic_catalog
from .ingest import catalog_to_rows
from .store import SemanticGraph


def main(argv: list[str] | None = None) -> int:
    if hasattr(signal, "SIGPIPE"):  # behave like a Unix tool when piped to head
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    p = argparse.ArgumentParser(prog="adp-graph")
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="build the graph from OpenMetadata or a synthetic catalog")
    src = b.add_mutually_exclusive_group(required=True)
    src.add_argument("--synthetic", type=int, metavar="N_ASSETS")
    src.add_argument("--openmetadata", action="store_true")
    b.add_argument("--db", default="semantic_graph.duckdb")

    a = sub.add_parser("ask", help="run one agent tool")
    a.add_argument("tool", choices=sorted(tools.TOOLS))
    a.add_argument("arg")
    a.add_argument("--db", default="semantic_graph.duckdb")

    t = sub.add_parser("trust-report", help="trust for every data asset")
    t.add_argument("--db", default="semantic_graph.duckdb")
    t.add_argument("--untrusted-only", action="store_true")

    args = p.parse_args(argv)

    if args.cmd == "build":
        if args.synthetic:
            catalog = synthetic_catalog(args.synthetic)
        else:
            from .openmetadata import OpenMetadata
            om = OpenMetadata()
            try:
                catalog = om.fetch_catalog()
            finally:
                om.close()
        graph = SemanticGraph(args.db)
        graph.load(catalog_to_rows(catalog))
        json.dump(graph.stats(), sys.stdout, indent=2)
    elif args.cmd == "ask":
        json.dump(tools.TOOLS[args.tool](SemanticGraph(args.db), args.arg), sys.stdout, indent=2)
    else:
        reports = SemanticGraph(args.db).trust_report()
        if args.untrusted_only:
            reports = [r for r in reports if not r.trusted]
        json.dump([r.to_dict() for r in reports], sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
