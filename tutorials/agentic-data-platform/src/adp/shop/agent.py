"""A scripted shopping agent: the platform side of UCP, over MCP.

It does what an AI shopping agent does, step by step, with no model in the loop, so the demo is
repeatable and the tests can drive it:

1. publish its own UCP platform profile (a tiny HTTP server on 127.0.0.1) - the shop fetches it
   on every call to negotiate capabilities;
2. read the shop's business profile at /.well-known/ucp and find the MCP endpoint;
3. ask the shop whether its catalog is trusted (`explain_data_trust`, the shop's own extra tool);
4. search_catalog → create_checkout → update_checkout (pick a shipping option) → complete_checkout
   with a test payment token.

Each step prints what was sent and what came back in a few lines.
"""

from __future__ import annotations

import json
import threading
import uuid
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

from . import ucp

DEMO_BUYER = {"first_name": "Ada", "last_name": "Agent", "email": "buyer@example.com"}
DEMO_ADDRESS = {"street_address": "1 Example Street", "address_locality": "London", "postal_code": "N1 9GU",
                "address_country": "GB", "first_name": "Ada", "last_name": "Agent"}


def platform_profile(capabilities: tuple[str, ...] | None = None) -> dict:
    """A UCP platform profile that supports what this shop offers (or a subset, to test negotiation)."""
    names = capabilities or tuple(ucp.CAPABILITIES)
    return {"ucp": {
        "version": ucp.VERSION,
        "services": {},
        "payment_handlers": {},
        "capabilities": {n: [{"version": ucp.VERSION, "spec": ucp.CAPABILITIES[n]["spec"],
                              "schema": ucp.CAPABILITIES[n]["schema"]}] for n in names},
    }}


@contextmanager
def serve_profile(profile: dict, port: int = 0):
    """Serve `profile` at http://127.0.0.1:<port>/profile.json for as long as the block runs."""
    body = json.dumps(profile).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path != "/profile.json":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "max-age=60")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}/profile.json"
    finally:
        httpd.shutdown()
        httpd.server_close()


class ShoppingAgent:
    """Wraps an MCP client session with the UCP `meta` every call needs."""

    def __init__(self, client, profile_url: str, log=print):
        self.client, self.profile_url, self.log = client, profile_url, log

    def meta(self, idempotent: bool = False) -> dict:
        m = {"ucp-agent": {"profile": self.profile_url}}
        if idempotent:
            m["idempotency-key"] = str(uuid.uuid4())
        return m

    async def call(self, tool: str, **args) -> dict:
        r = await self.client.call_tool(tool, args)
        if r.is_error:
            raise RuntimeError(f"{tool} failed: {r.content[0].text if r.content else r}")
        return r.structured_content

    async def shop(self, query: str, quantity: int = 2, option: str | None = None,
                   token: str = "success_token") -> dict:
        say = self.log
        trust = await self.call("explain_data_trust")
        say(f"trust     {trust['fqn']}: {'trusted' if trust['trusted'] else 'NOT trusted'}"
            f" ({trust['catalog_products']:,} products)")

        found = await self.call("search_catalog", meta=self.meta(),
                                catalog={"query": query, "pagination": {"limit": 3}})
        for m in found.get("messages", []):
            say(f"          {m['type']}: {m['code']}: {m['content']}")
        if not found["products"]:
            say(f"search    {query!r}: nothing to buy")
            return found
        say(f"search    {query!r}: {found['pagination']['total_count']} matches; top 3:")
        for p in found["products"]:
            say(f"            {p['id']:8s} {p['title'][:44]:44s} £{p['price_range']['min']['amount'] / 100:.2f}"
                f"  (source {p['metadata']['data_source']})")
        pick = found["products"][0]

        c = await self.call("create_checkout", meta=self.meta(), checkout={
            "line_items": [{"item": {"id": pick["id"]}, "quantity": quantity}],
            "buyer": DEMO_BUYER,
            "fulfillment": {"methods": [{"type": "shipping", "destinations": [DEMO_ADDRESS]}]},
        })
        if "id" not in c:
            say(f"create    refused: {[m['code'] for m in c.get('messages', [])]}")
            return c
        say(f"create    {c['id']}: {c['status']}, total £{_total(c) / 100:.2f}")
        group = c["fulfillment"]["methods"][0]["groups"][0]
        for o in group["options"]:
            say(f"            option {o['id']:7s} {o['title']:22s} £{o['totals'][0]['amount'] / 100:.2f}")

        if option and option != group["selected_option_id"]:
            body = {k: c[k] for k in ("line_items", "buyer", "fulfillment")}
            body["line_items"] = [{"id": li["id"], "item": {"id": li["item"]["id"]}, "quantity": li["quantity"]}
                                  for li in c["line_items"]]
            body["fulfillment"]["methods"][0]["groups"][0]["selected_option_id"] = option
            c = await self.call("update_checkout", meta=self.meta(), id=c["id"], checkout=body)
            say(f"update    shipping {option}: {c['status']}, total £{_total(c) / 100:.2f}")

        if c["status"] != "ready_for_complete":
            say(f"          not ready: {[m['code'] for m in c.get('messages', [])]}")
            return c
        done = await self.call("complete_checkout", meta=self.meta(idempotent=True), id=c["id"], checkout={
            "payment": {"instruments": [{"id": "pi_1", "handler_id": ucp.PAYMENT_HANDLER_ID, "type": "card",
                                         "display": {"brand": "visa", "last_digits": "4242"},
                                         "credential": {"type": "token", "token": token}}]}})
        if done["status"] == "completed":
            say(f"complete  order {done['order']['label']} ({done['order']['id']}) {done['order']['permalink_url']}")
        else:
            say(f"complete  {done['status']}: {[m['code'] + ': ' + m['content'] for m in done.get('messages', [])]}")
        return done


def _total(c: dict) -> int:
    return next(t["amount"] for t in c["totals"] if t["type"] == "total")


async def run(shop_url: str, query: str = "lantern", quantity: int = 2, option: str | None = "exp-gb",
              token: str = "success_token", log=print) -> dict:
    """Discover the shop at `shop_url`, then shop over MCP."""
    from mcp import Client

    profile = httpx.get(shop_url.rstrip("/") + "/.well-known/ucp", timeout=10).json()
    mcp_url = next(s["endpoint"] for s in profile["ucp"]["services"][ucp.SERVICE] if s["transport"] == "mcp")
    log(f"discover  {shop_url}/.well-known/ucp: UCP {profile['ucp']['version']}, MCP at {mcp_url}")
    with serve_profile(platform_profile()) as profile_url:
        log(f"profile   this agent's platform profile: {profile_url}")
        async with Client(mcp_url) as client:
            return await ShoppingAgent(client, profile_url, log).shop(query, quantity, option, token)
