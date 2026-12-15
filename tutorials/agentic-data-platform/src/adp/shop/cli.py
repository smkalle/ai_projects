"""adp-shop: run the UCP merchant shop on the ecommerce data platform.

    adp-shop serve                     # REST + MCP on http://127.0.0.1:8182
    adp-shop agent --query lantern     # the scripted shopping agent, over MCP
    adp-shop profile                   # serve a platform profile for your own MCP client (Claude Code...)
    adp-shop status                    # is the catalog trusted? how many products, orders?
    adp-shop stock 85123A 5            # track stock for a SKU (omit the number to untrack)
    adp-shop export-orders             # write agent orders to raw/ for the next warehouse build

The shop reads the data directory that `adp-ecommerce demo` builds ($ADP_DATA_DIR or
data/ecommerce): warehouse.duckdb for the catalog, catalog.json for the trust check. Its own
state (checkouts, orders, stock) is in shop.db next to them.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from ..ecommerce.paths import DataDir


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="adp-shop", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data-dir", help="default: $ADP_DATA_DIR or data/ecommerce")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="serve the shop: UCP REST, UCP MCP and its pages")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8182)
    s.add_argument("--base-url", help="public URL of the shop (default http://HOST:PORT)")
    s.add_argument("--trust-source", choices=["manifest", "openmetadata", "off"], default="manifest",
                   help="where the trust check reads the catalog: catalog.json, a live OpenMetadata, or off")
    s.add_argument("--https-profiles-only", action="store_true",
                   help="refuse http:// agent profiles even on loopback (production setting)")
    a = sub.add_parser("agent", help="run the scripted shopping agent against a running shop")
    a.add_argument("--shop", default="http://127.0.0.1:8182")
    a.add_argument("--query", default="lantern")
    a.add_argument("--quantity", type=int, default=2)
    a.add_argument("--option", default="exp-gb", help="shipping option id to choose (default exp-gb)")
    a.add_argument("--decline", action="store_true", help="pay with the test token that is declined")
    pp = sub.add_parser("profile", help="serve a UCP platform profile, for an MCP client such as Claude Code")
    pp.add_argument("--port", type=int, default=8183)
    sub.add_parser("status", help="trust status, products, orders")
    k = sub.add_parser("stock", help="set tracked stock for a SKU")
    k.add_argument("sku")
    k.add_argument("on_hand", nargs="?", type=int)
    sub.add_parser("export-orders", help="export shop orders to raw/shop_order_lines.parquet")
    args = p.parse_args(argv)
    data = DataDir(args.data_dir) if args.data_dir else DataDir.default()

    if args.cmd == "serve":
        import uvicorn

        from .app import build
        if not data.warehouse.exists() or not data.manifest.exists():
            print(f"No warehouse in {data.root}: run `adp-ecommerce demo` (or `adp-ecommerce demo --sample`) "
                  "first.", file=sys.stderr)
            return 2
        base = args.base_url or f"http://{args.host}:{args.port}"
        shop = build(data.root, base_url=base, host=args.host, trust_source=args.trust_source,
                     allow_loopback_http=not args.https_profiles_only)
        st = shop.merchant.trust.status()
        print(f"{shop.merchant.config.name}: {len(shop.merchant.catalog):,} products; catalog "
              f"{'trusted' if st.trusted else 'NOT trusted: ' + st.explain()}")
        print(f"  discovery {base}/.well-known/ucp\n  MCP       {shop.merchant.config.mcp_endpoint}\n"
              f"  REST      {shop.merchant.config.rest_endpoint}")
        uvicorn.run(shop.app, host=args.host, port=args.port, log_level="warning")
        return 0

    if args.cmd == "agent":
        from . import agent
        out = asyncio.run(agent.run(args.shop, args.query, args.quantity, args.option,
                                    "fail_token" if args.decline else "success_token"))
        return 0 if out.get("status") == "completed" else 1

    if args.cmd == "profile":
        import time

        from . import agent
        with agent.serve_profile(agent.platform_profile(), args.port) as url:
            print(f"Platform profile at {url}\nPass it on every tool call: "
                  f'"meta": {{"ucp-agent": {{"profile": "{url}"}}}}. Ctrl-C to stop.')
            try:
                while True:
                    time.sleep(3600)
            except KeyboardInterrupt:
                return 0

    if args.cmd == "status":
        from .store import Store
        from .trust import TrustGate
        st = TrustGate("manifest", data.manifest).status()
        store = Store(data.shop_db)
        lines = store.order_lines()
        print(json.dumps({**st.to_dict(), "explanation": st.explain(),
                          "orders": len({r[0] for r in lines}), "order_lines": len(lines)}, indent=2))
        return 0

    if args.cmd == "stock":
        from .store import Store
        Store(data.shop_db).set_stock(args.sku, args.on_hand)
        print(f"{args.sku.upper()}: " + ("untracked" if args.on_hand is None else f"{args.on_hand} on hand"))
        return 0

    if args.cmd == "export-orders":
        from ..ecommerce.sources import shop_orders
        path, n = shop_orders.export(data.shop_db, data.raw)
        print(f"{n:,} order lines → {path}")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
