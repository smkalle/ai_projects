"""One ASGI app: the UCP REST binding, the UCP MCP binding (/ucp/mcp) and the shop's pages.

    from adp.shop.app import build
    shop = build(data_dir)            # a Shop: merchant + app
    uvicorn.run(shop.app, port=8182)
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from starlette.applications import Starlette

from . import mcp_server, rest, ucp
from .catalog import Catalog
from .merchant import Merchant, ShopConfig
from .store import Store
from .trust import TrustGate


@dataclass
class Shop:
    merchant: Merchant
    app: Starlette


def build(data_dir: Path | str, base_url: str = "http://127.0.0.1:8182", host: str = "127.0.0.1",
          trust_source: str = "manifest", store_path: Path | str | None = None,
          allow_loopback_http: bool = True, stateless: bool = True) -> Shop:
    """Wire a shop to a data directory made by `adp-ecommerce` (warehouse.duckdb, catalog.json)."""
    d = Path(data_dir)
    config = ShopConfig(base_url=base_url)
    catalog = Catalog(d / "warehouse.duckdb", base_url, watch=d / "catalog.json")
    catalog.load()
    merchant = Merchant(config, catalog, Store(store_path or d / "shop.db"),
                        TrustGate(trust_source, d / "catalog.json"),
                        ucp.ProfileResolver(allow_loopback_http=allow_loopback_http,
                                            continue_url=config.url("/")))
    server = mcp_server.build_server(merchant)
    app = server.streamable_http_app(streamable_http_path="/ucp/mcp", json_response=True,
                                     stateless_http=stateless, host=host,
                                     custom_starlette_routes=rest.routes(merchant))
    return Shop(merchant, app)
