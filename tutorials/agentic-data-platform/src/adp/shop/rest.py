"""The UCP REST binding and the shop's few human pages.

REST (services/shopping/rest.openapi.json of UCP 2026-04-08), under /ucp:

    POST /ucp/checkout-sessions                 create (201)
    GET  /ucp/checkout-sessions/{id}            get
    PUT  /ucp/checkout-sessions/{id}            update (full replacement)
    POST /ucp/checkout-sessions/{id}/complete   complete (Idempotency-Key required)
    POST /ucp/checkout-sessions/{id}/cancel     cancel (Idempotency-Key required)
    POST /ucp/catalog/search | /ucp/catalog/lookup | /ucp/catalog/product

Every request names the agent's profile in the `UCP-Agent` header (RFC 8941 dictionary,
`profile="https://..."`). Request-Id is echoed back.

Pages for people: /.well-known/ucp (the business profile), the checkout hand-off page that
`continue_url` points to, order pages, products, policies, and /status (the trust gate's view).
"""

from __future__ import annotations

import html
import json

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route

from . import ucp
from .merchant import SHIPPING, Merchant, Outcome

MAX_BODY = 256 * 1024


def _json(body: dict, status: int = 200, headers: dict | None = None) -> JSONResponse:
    return JSONResponse(body, status_code=status, headers=headers or {})


async def _body(request: Request) -> dict:
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise ucp.ProtocolError(413, "request_too_large", "Request body is too large")
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        raise ucp.ProtocolError(400, "invalid_json", "Request body is not JSON") from None
    if not isinstance(data, dict):
        raise ucp.ProtocolError(400, "invalid_json", "Request body must be a JSON object")
    return data


def routes(merchant: Merchant) -> list[Route]:
    m = merchant

    def handler(fn, needs_key: bool = False, needs_body: bool = True):
        async def endpoint(request: Request) -> Response:
            echo = {"Request-Id": request.headers["request-id"]} if "request-id" in request.headers else {}
            try:
                key = request.headers.get("idempotency-key")
                if needs_key and not key:
                    raise ucp.ProtocolError(400, "missing_idempotency_key", "This operation needs an "
                                            "Idempotency-Key header")
                body = await _body(request) if needs_body else {}
                profile = ucp.parse_ucp_agent(request.headers.get("ucp-agent"))
                # The merchant is synchronous: run it in a worker thread.
                neg = await run_in_threadpool(m.negotiate, profile)
                out: Outcome = await run_in_threadpool(fn, neg, request.path_params, body, key)
            except ucp.ProtocolError as e:
                return _json(ucp.error_response([ucp.message("error", e.code, e.content, severity="unrecoverable")],
                                                e.continue_url), e.http_status, echo)
            return _json(out.body, out.status, {**echo, **out.headers})
        return endpoint

    base = "/ucp"
    return [
        Route(base + "/checkout-sessions", handler(lambda n, p, b, k: m.create_checkout(n, b, k)), methods=["POST"]),
        Route(base + "/checkout-sessions/{id}", handler(lambda n, p, b, k: m.get_checkout(n, p["id"]),
                                                        needs_body=False), methods=["GET"]),
        Route(base + "/checkout-sessions/{id}", handler(lambda n, p, b, k: m.update_checkout(n, p["id"], b, k)),
              methods=["PUT"]),
        Route(base + "/checkout-sessions/{id}/complete",
              handler(lambda n, p, b, k: m.complete_checkout(n, p["id"], b, k), needs_key=True), methods=["POST"]),
        Route(base + "/checkout-sessions/{id}/cancel",
              handler(lambda n, p, b, k: m.cancel_checkout(n, p["id"], k), needs_key=True, needs_body=False),
              methods=["POST"]),
        Route(base + "/catalog/search", handler(lambda n, p, b, k: m.search_catalog(n, b)), methods=["POST"]),
        Route(base + "/catalog/lookup", handler(lambda n, p, b, k: m.lookup_catalog(n, b)), methods=["POST"]),
        Route(base + "/catalog/product", handler(lambda n, p, b, k: m.get_product(n, b)), methods=["POST"]),
        *pages(merchant),
    ]


# ---------------------------------------------------------------------------------- pages
CSS = """body{font:15px/1.5 system-ui,sans-serif;max-width:760px;margin:2rem auto;padding:0 1rem;color:#1d1d1f}
h1{font-size:1.4rem}table{border-collapse:collapse;width:100%}td,th{padding:.35rem .5rem;border-bottom:1px solid #ddd;
text-align:left}td.n{text-align:right;font-variant-numeric:tabular-nums}.muted{color:#666}.bad{color:#a40000}
.ok{color:#0a6b2d}code{background:#f3f3f3;padding:0 .25rem}"""


def _jsonld(data: dict) -> str:
    """A JSON-LD script element; `<` is escaped so no value can close the element."""
    text = json.dumps(data).replace("<", "\\u003c")
    return f"<script type=application/ld+json>{text}</script>"


def _page(title: str, body: str, status: int = 200, head: str = "") -> HTMLResponse:
    return HTMLResponse(f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport "
                        f"content='width=device-width,initial-scale=1'><title>{html.escape(title)}</title>"
                        f"<style>{CSS}</style>{head}<body>{body}<p class=muted><a href='/'>Shop home</a> · "
                        f"<a href='/policies/terms'>Terms</a> · <a href='/policies/privacy'>Privacy</a> · "
                        f"<a href='/policies/shipping'>Delivery</a></p></body></html>", status_code=status)


def _gbp(minor: int) -> str:
    return f"£{minor / 100:,.2f}"


def _lines_table(line_items: list[dict], totals: list[dict]) -> str:
    rows = "".join(f"<tr><td>{html.escape(li['item']['title'])} <span class=muted>({html.escape(li['item']['id'])})"
                   f"</span></td><td class=n>{li['quantity']}</td>"
                   f"<td class=n>{_gbp(li['totals'][0]['amount'])}</td></tr>" for li in line_items)
    tots = "".join(f"<tr><th colspan=2>{html.escape(t.get('display_text') or t['type'].title())}</th>"
                   f"<td class=n>{_gbp(t['amount'])}</td></tr>" for t in totals)
    return f"<table><tr><th>Item</th><th>Qty</th><th>Amount</th></tr>{rows}{tots}</table>"


POLICIES = {
    "terms": ("Terms of sale", "This is a demonstration shop built from the UCI Online Retail II dataset "
              "(CC BY 4.0). No goods are shipped and no money is taken: payments accept test tokens only."),
    "privacy": ("Privacy notice", "The shop stores the buyer details an agent sends with a checkout in its "
                "local database, to show the order back. Do not send real personal data to a demo shop."),
    "shipping": ("Delivery", "<table>" + "".join(
        f"<tr><td>{'United Kingdom' if region == 'GB' else 'European Union' if region == 'EU' else 'Rest of world'}"
        f"</td><td>{html.escape(o.title)}</td><td>{html.escape(o.description)}</td><td class=n>{_gbp(o.price)}"
        f"{' (free from ' + _gbp(o.free_from) + ')' if o.free_from else ''}</td></tr>"
        for region, opts in SHIPPING.items() for o in opts) + "</table>"),
}


def pages(merchant: Merchant) -> list[Route]:
    m = merchant

    async def well_known(request: Request) -> Response:
        return _json(ucp.business_profile(m.config.rest_endpoint, m.config.mcp_endpoint),
                     headers={"Cache-Control": "public, max-age=300"})

    async def home(request: Request) -> Response:
        m.catalog.refresh_if_changed()
        st = m.trust.status()
        state = ("<p class=ok>Selling: the catalog is trusted by the data platform.</p>" if st.trusted else
                 f"<p class=bad>Not selling: {html.escape(st.explain())}</p>")
        top = "".join(f"<tr><td><a href='/products/{html.escape(p.sku)}'>{html.escape(p.title)}</a></td>"
                      f"<td class=n>{_gbp(p.price)}</td></tr>" for p in m.catalog.search("", 12)[0])
        return _page(m.config.name, f"<h1>{html.escape(m.config.name)}</h1>{state}<p>This shop sells to AI agents "
                     f"over the <a href='https://ucp.dev'>Universal Commerce Protocol</a>: discovery at "
                     f"<a href='/.well-known/ucp'><code>/.well-known/ucp</code></a>, MCP at "
                     f"<code>{html.escape(m.config.mcp_endpoint)}</code>, REST at "
                     f"<code>{html.escape(m.config.rest_endpoint)}</code>. {len(m.catalog):,} products.</p>"
                     f"<h2>Best sellers</h2><table>{top}</table>")

    async def product(request: Request) -> Response:
        p = m.catalog.get(request.path_params["sku"])
        if p is None:
            return _page("Not found", "<h1>No such product</h1>", 404)
        return _page(p.title, f"<h1>{html.escape(p.title)}</h1><p><b>{_gbp(p.price)}</b> · SKU "
                     f"<code>{html.escape(p.sku)}</code></p><p class=muted>Sold {p.units_sold_180d:,} units on "
                     f"{p.orders_180d:,} orders in the last 180 days of the dataset.</p>",
                     head=_jsonld(m.catalog.to_jsonld(p, m.available(p.sku) and m.trust.status().trusted)))

    async def checkout_page(request: Request) -> Response:
        c = m.store.get_checkout(request.path_params["id"])
        if c is None:
            return _page("Not found", "<h1>No such checkout</h1>", 404)
        msgs = "".join(f"<li>{html.escape(x['content'])}</li>" for x in c.get("messages") or [])
        order = (f"<p class=ok>Order placed: <a href='/orders/{html.escape(c['order']['id'])}'>"
                 f"{html.escape(c['order']['label'])}</a></p>" if c.get("order") else "")
        return _page("Checkout", f"<h1>Checkout <code>{html.escape(c['id'])}</code></h1><p>Status: "
                     f"<b>{html.escape(c['status'])}</b></p>{order}{_lines_table(c['line_items'], c['totals'])}"
                     + (f"<h2>Still needed</h2><ul>{msgs}</ul>" if msgs else "")
                     + "<p class=muted>Your agent continues this checkout; there is nothing to do on this page.</p>")

    async def order_page(request: Request) -> Response:
        o = m.store.get_order(request.path_params["id"])
        if o is None:
            return _page("Not found", "<h1>No such order</h1>", 404)
        return _page(f"Order {o['label']}", f"<h1>Order {html.escape(o['label'])}</h1><p class=muted>"
                     f"{html.escape(o['id'])}, placed by agent <code>{html.escape(o.get('agent_profile') or '')}"
                     f"</code></p>{_lines_table(o['line_items'], o['totals'])}")

    async def policy(request: Request) -> Response:
        name = request.path_params["name"]
        if name not in POLICIES:
            return _page("Not found", "<h1>No such policy</h1>", 404)
        title, text = POLICIES[name]
        return _page(title, f"<h1>{title}</h1><p>{text}</p>")

    async def status(request: Request) -> Response:
        m.catalog.refresh_if_changed()
        st = m.trust.status()
        return _json({**st.to_dict(), "explanation": st.explain(), "catalog_products": len(m.catalog),
                      "catalog_loaded_at": m.catalog.loaded_at, "ucp_version": ucp.VERSION})

    return [
        Route("/.well-known/ucp", well_known, methods=["GET"]),
        Route("/", home, methods=["GET"]),
        Route("/products/{sku}", product, methods=["GET"]),
        Route("/checkout/{id}", checkout_page, methods=["GET"]),
        Route("/orders/{id}", order_page, methods=["GET"]),
        Route("/policies/{name}", policy, methods=["GET"]),
        Route("/status", status, methods=["GET"]),
    ]
