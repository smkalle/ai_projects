"""The UCP merchant shop: both bindings, the trust gate, and the loop back into the warehouse.

Offline: the sample data, an in-process MCP client, Starlette's test client for REST, and agent
profiles served from 127.0.0.1. Every UCP response is validated against the vendored UCP
2026-04-08 JSON Schemas.
"""

from __future__ import annotations

import json
import shutil
import uuid

import anyio
import duckdb
import pytest

pytest.importorskip("mcp")
pytest.importorskip("starlette")

from mcp import Client  # noqa: E402
from mcp.shared.exceptions import MCPError  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from adp.ecommerce import openmetadata_publish, pipeline  # noqa: E402
from adp.ecommerce.paths import DataDir  # noqa: E402
from adp.shop import agent, mcp_server, schemas, ucp  # noqa: E402
from adp.shop.app import build  # noqa: E402

quiet = lambda *a: None  # noqa: E731
TOKEN = {"id": "pi_1", "handler_id": ucp.PAYMENT_HANDLER_ID, "type": "card",
         "credential": {"type": "token", "token": "success_token"}}
ADDRESS = {"street_address": "1 Example Street", "address_locality": "London", "postal_code": "N1 9GU",
           "address_country": "GB"}


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    d = DataDir(tmp_path_factory.mktemp("shop"))
    pipeline.fetch(d, "sample", log=quiet)
    pipeline.build(d, log=quiet)
    pipeline.graph(d, log=quiet)
    return d


@pytest.fixture(scope="module")
def profile_url():
    with agent.serve_profile(agent.platform_profile()) as url:
        yield url


@pytest.fixture()
def shop(data, tmp_path):
    s = build(data.root, store_path=tmp_path / "shop.db")
    yield s
    s.merchant.store.close()


def mcp_call(shop, tool: str, **args):
    async def go():
        async with Client(mcp_server.build_server(shop.merchant)) as c:
            try:
                return await c.call_tool(tool, args)
            except MCPError as e:  # return it, so it is not wrapped in the client's task group
                return e
    out = anyio.run(go)
    if isinstance(out, MCPError):
        raise out
    return out


def checkout_ok(body: dict) -> dict:
    assert schemas.check("checkout", body) == [], schemas.check("checkout", body)
    return body


def meta(url, key=False):
    m = {"ucp-agent": {"profile": url}}
    if key:
        m["idempotency-key"] = str(uuid.uuid4())
    return m


def create_body(sku: str, qty: int = 2, email: str | None = "buyer@example.com") -> dict:
    b = {"line_items": [{"item": {"id": sku}, "quantity": qty}],
         "fulfillment": {"methods": [{"type": "shipping", "destinations": [ADDRESS]}]}}
    if email:
        b["buyer"] = {"email": email}
    return b


def top_sku(shop) -> str:
    return shop.merchant.catalog.search("", 1)[0][0].sku


# ------------------------------------------------------------------------------ discovery
def test_business_profile_and_tools_match_ucp(shop):
    with TestClient(shop.app) as c:
        prof = c.get("/.well-known/ucp").json()
    assert schemas.check("business_profile", prof["ucp"]) == []
    assert set(prof["ucp"]["capabilities"]) == set(ucp.CAPABILITIES)
    transports = {s["transport"] for s in prof["ucp"]["services"][ucp.SERVICE]}
    assert transports == {"rest", "mcp"}
    names = {t.name for t in mcp_server.tool_list()}
    openrpc = {m["name"] for m in schemas.mcp_openrpc()["methods"]}
    assert set(mcp_server.TOOLS) <= openrpc  # every UCP tool is a real UCP method
    assert names - openrpc == {mcp_server.EXTRA_TOOL}


# ------------------------------------------------------------------------------ MCP flow
def test_mcp_search_create_update_complete(shop, profile_url):
    found = mcp_call(shop, "search_catalog", meta=meta(profile_url), catalog={"query": "", "pagination": {"limit": 2}})
    body = found.structured_content
    assert schemas.check("search_response", body) == []
    assert json.loads(found.content[0].text) == body
    assert body["pagination"]["has_next_page"] and len(body["products"]) == 2
    p = body["products"][0]
    assert p["metadata"]["data_source"].endswith("mart.shop_catalog")

    c = checkout_ok(mcp_call(shop, "create_checkout", meta=meta(profile_url),
                             checkout=create_body(p["id"])).structured_content)
    assert c["status"] == "ready_for_complete" and c["ucp"]["payment_handlers"]
    subtotal = p["price_range"]["min"]["amount"] * 2
    totals = {t["type"]: t["amount"] for t in c["totals"]}
    assert totals["subtotal"] == subtotal and totals["total"] == subtotal + totals["fulfillment"]

    # update the way the conformance suite does: echo the checkout back, choose another option
    upd = {k: c[k] for k in ("line_items", "buyer", "fulfillment")}
    upd["fulfillment"]["methods"][0]["groups"][0]["selected_option_id"] = "exp-gb"
    assert schemas.check("checkout", upd, "update") == []
    u = checkout_ok(mcp_call(shop, "update_checkout", meta=meta(profile_url), id=c["id"],
                             checkout=upd).structured_content)
    assert {t["type"]: t["amount"] for t in u["totals"]}["fulfillment"] == 995
    assert [li["id"] for li in u["line_items"]] == [li["id"] for li in c["line_items"]]

    done = checkout_ok(mcp_call(shop, "complete_checkout", meta=meta(profile_url, key=True), id=c["id"],
                                checkout={"payment": {"instruments": [TOKEN]}}).structured_content)
    assert done["status"] == "completed" and done["order"]["id"].startswith("ord_")
    assert "credential" not in json.dumps(done["payment"])  # the token is never echoed
    lines = shop.merchant.store.order_lines()
    assert len(lines) == 1 and lines[0][3] == p["id"] and lines[0][5] == 2

    again = mcp_call(shop, "complete_checkout", meta=meta(profile_url, key=True), id=c["id"],
                     checkout={"payment": {"instruments": [TOKEN]}}).structured_content
    assert again["order"] == done["order"] and len(shop.merchant.store.order_lines()) == 1
    cancel = mcp_call(shop, "cancel_checkout", meta=meta(profile_url, key=True), id=c["id"]).structured_content
    assert cancel["status"] == "completed"
    assert any(m["code"] == "already_completed" and m["path"] == "$.status" for m in cancel["messages"])


def test_mcp_errors_are_json_rpc_errors(shop, profile_url):
    with pytest.raises(MCPError) as e:
        mcp_call(shop, "search_catalog", meta={}, catalog={"query": "x"})
    assert e.value.code in (-32001, -32602)
    with pytest.raises(MCPError) as e:
        mcp_call(shop, "complete_checkout", meta=meta(profile_url), id="x", checkout={})
    assert e.value.code == -32602  # complete needs an idempotency key
    with pytest.raises(MCPError) as e:  # fails the UCP schema: quantity must be >= 1
        mcp_call(shop, "create_checkout", meta=meta(profile_url),
                 checkout={"line_items": [{"item": {"id": "x"}, "quantity": 0}]})
    assert e.value.code == -32602
    with agent.serve_profile({"ucp": {**agent.platform_profile()["ucp"], "version": "2025-01-01"}}) as old:
        with pytest.raises(MCPError) as e:
            mcp_call(shop, "search_catalog", meta=meta(old), catalog={"query": "x"})
    assert e.value.code == -32001 and "2026-04-08" in str(e.value)


def test_negotiation_prunes_and_refuses(shop):
    only_search = agent.platform_profile((ucp.SEARCH, ucp.FULFILLMENT))  # fulfillment is orphaned
    with agent.serve_profile(only_search) as url:
        neg = shop.merchant.negotiate(url)
        assert set(neg.capabilities) == {ucp.SEARCH}
        out = shop.merchant.create_checkout(neg, create_body(top_sku(shop)))
    assert out.body["ucp"]["status"] == "error"
    assert out.body["messages"][0]["code"] == "capabilities_incompatible"
    no_ship = agent.platform_profile((ucp.CHECKOUT,))
    with agent.serve_profile(no_ship) as url:
        out = shop.merchant.create_checkout(shop.merchant.negotiate(url), create_body(top_sku(shop)))
    c = checkout_ok(out.body)
    assert c["status"] == "incomplete" and "fulfillment" not in c
    assert any(m["code"] == "fulfillment_unsupported" for m in c["messages"])


# ------------------------------------------------------------------------------ REST
def test_rest_lifecycle_idempotency_and_errors(shop, profile_url):
    h = {"UCP-Agent": f'profile="{profile_url}"', "Request-Id": "req-1"}
    with TestClient(shop.app) as c:
        r = c.post("/ucp/checkout-sessions", headers=h, json=create_body(top_sku(shop), email=None))
        assert r.status_code == 201 and r.headers["request-id"] == "req-1"
        co = checkout_ok(r.json())
        assert co["status"] == "incomplete"
        assert any(m["path"] == "$.buyer.email" for m in co["messages"])
        assert c.get(co["continue_url"].replace("http://127.0.0.1:8182", "")).status_code == 200

        upd = {k: co[k] for k in ("line_items", "fulfillment")} | {"buyer": {"email": "b@example.com"}}
        r = c.put(f"/ucp/checkout-sessions/{co['id']}", headers=h, json=upd)
        assert checkout_ok(r.json())["status"] == "ready_for_complete"

        pay = {"payment": {"instruments": [{**TOKEN, "credential": {"type": "token", "token": "fail_token"}}]}}
        r = c.post(f"/ucp/checkout-sessions/{co['id']}/complete", headers={**h, "Idempotency-Key": "k-1"}, json=pay)
        assert r.json()["status"] == "ready_for_complete"
        assert r.json()["messages"][0]["code"] == "payment_failed"

        pay = {"payment": {"instruments": [TOKEN]}}
        k = {**h, "Idempotency-Key": "k-2"}
        r1 = c.post(f"/ucp/checkout-sessions/{co['id']}/complete", headers=k, json=pay)
        r2 = c.post(f"/ucp/checkout-sessions/{co['id']}/complete", headers=k, json=pay)
        r3 = c.post(f"/ucp/checkout-sessions/{co['id']}/complete", headers=k, json={"payment": {}})
        assert checkout_ok(r1.json())["status"] == "completed"
        assert r2.json() == r1.json() and r2.headers["idempotent-replayed"] == "true"
        assert r3.status_code == 409

        assert c.post(f"/ucp/checkout-sessions/{co['id']}/cancel", headers=h).status_code == 400  # no key
        assert c.post("/ucp/catalog/search", json={"query": "x"}).status_code == 400  # no UCP-Agent
        r = c.get("/ucp/checkout-sessions/chk_nope", headers=h)
        assert r.status_code == 404 and schemas.check("error_response", r.json()) == []
        r = c.post("/ucp/checkout-sessions", headers=h, json=create_body("NO-SUCH-SKU"))
        assert r.status_code == 200 and schemas.check("error_response", r.json()) == []
        assert r.json()["messages"][0]["code"] == "item_unavailable"
        order = r1.json()["order"]
        assert c.get(f"/orders/{order['id']}").status_code == 200


def test_cards_are_refused_and_cancel_is_idempotent(shop, profile_url):
    m = shop.merchant
    neg = m.negotiate(profile_url)
    c = m.create_checkout(neg, create_body(top_sku(shop))).body
    card = {**TOKEN, "credential": {"type": "card", "number": "4242424242424242"}}
    out = m.complete_checkout(neg, c["id"], {"payment": {"instruments": [card]}}).body
    assert out["status"] == "ready_for_complete" and "card numbers" in out["messages"][0]["content"]
    assert m.cancel_checkout(neg, c["id"]).body["status"] == "canceled"
    again = checkout_ok(m.cancel_checkout(neg, c["id"]).body)
    assert again["status"] == "canceled" and not again.get("messages")
    done = m.complete_checkout(neg, c["id"], {"payment": {"instruments": [TOKEN]}}).body
    assert done["status"] == "canceled" and done["messages"][0]["code"] == "already_canceled"


def test_stock_is_clamped_refused_and_taken(shop, profile_url):
    m = shop.merchant
    neg = m.negotiate(profile_url)
    sku = top_sku(shop)
    m.store.set_stock(sku, 3)
    c = checkout_ok(m.create_checkout(neg, create_body(sku, qty=5)).body)
    assert c["line_items"][0]["quantity"] == 3
    assert any(x["code"] == "quantity_adjusted" and x["type"] == "warning" for x in c["messages"])
    assert m.complete_checkout(neg, c["id"], {"payment": {"instruments": [TOKEN]}}).body["status"] == "completed"
    assert m.store.stock(sku) == 0
    out = m.create_checkout(neg, create_body(sku)).body
    assert out["ucp"]["status"] == "error" and out["messages"][0]["code"] == "out_of_stock"
    lookup = m.lookup_catalog(neg, {"ids": [sku]}).body
    assert lookup["products"][0]["variants"][0]["availability"]["available"] is False


# ------------------------------------------------------------------------------ trust gate
def test_untrusted_catalog_stops_sales(data, tmp_path, profile_url):
    d = DataDir(tmp_path / "copy")
    shutil.copytree(data.root, d.root, ignore=shutil.ignore_patterns("shop.db*"))
    manifest = json.loads(d.manifest.read_text())
    for tc in manifest["testCases"]:  # an upstream test of the shop catalog starts failing
        if "stg.order_lines" in tc["entityLink"]:
            tc["testCaseResult"]["testCaseStatus"] = "Failed"
            break
    d.manifest.write_text(json.dumps(manifest))
    s = build(d.root)
    m = s.merchant
    st = m.trust.status()
    assert not st.trusted and any("stg.order_lines" in u for u in st.untrusted_upstream)
    neg = m.negotiate(profile_url)
    found = m.search_catalog(neg, {"query": ""}).body
    assert found["products"] == [] and found["messages"][0]["code"] == "data_untrusted"
    refused = m.create_checkout(neg, create_body(top_sku(s))).body
    assert refused["ucp"]["status"] == "error" and "stg.order_lines" in refused["messages"][0]["content"]
    assert schemas.check("error_response", refused) == []
    explained = mcp_call(s, "explain_data_trust").structured_content
    assert explained["trusted"] is False
    s.merchant.store.close()


# ------------------------------------------------------------------------------ data platform loop
def test_agent_orders_flow_back_into_the_warehouse(data, tmp_path, profile_url):
    d = DataDir(tmp_path / "loop")
    shutil.copytree(data.root, d.root, ignore=shutil.ignore_patterns("shop.db*"))
    s = build(d.root)
    neg = s.merchant.negotiate(profile_url)
    c = s.merchant.create_checkout(neg, create_body(top_sku(s), qty=3)).body
    s.merchant.complete_checkout(neg, c["id"], {"payment": {"instruments": [TOKEN]}})
    s.merchant.store.close()
    built = pipeline.build(d, log=quiet)
    assert not [f for f in built["failed"] if "shop" in f or "agent" in f]
    con = duckdb.connect(str(d.warehouse), read_only=True)
    try:
        assert con.execute("SELECT sum(units) FROM mart.agent_sales").fetchone()[0] == 3
        assert con.execute("SELECT agent_profile FROM raw.shop_order_lines").fetchone()[0] == profile_url
    finally:
        con.close()
    g = pipeline.graph(d, log=quiet)
    up = [f for f, _ in g.upstream("adp_duckdb.ecommerce.mart.agent_sales")]
    assert "adp_duckdb.ecommerce.raw.shop_order_lines" in up
    assert g.trust("adp_duckdb.ecommerce.mart.shop_catalog").trusted
    g.con.close()


def test_shop_is_registered_in_openmetadata(data):
    manifest = json.loads(data.manifest.read_text())
    p = openmetadata_publish.publish(manifest, dry_run=True, log=quiet)
    paths = [r["path"] for r in p.requests]
    assert paths.count("/v1/apiEndpoints") == len(openmetadata_publish.SHOP_ENDPOINTS)
    assert "/v1/services/apiServices" in paths and "/v1/apiCollections" in paths
    edges = [r["body"]["edge"] for r in p.requests if r["path"] == "/v1/lineage"]
    api_edges = [e for e in edges if "apiEndpoint" in (e["fromEntity"]["type"], e["toEntity"]["type"])]
    writes = [e for e in api_edges if e["fromEntity"]["type"] == "apiEndpoint"]
    assert len(writes) == 1 and writes[0]["toEntity"]["id"].endswith("raw.shop_order_lines")
    assert len(api_edges) == 1 + sum(1 for e in openmetadata_publish.SHOP_ENDPOINTS if e[3])


def test_scripted_agent_shops_end_to_end(shop):
    log = []

    async def go():
        async with Client(mcp_server.build_server(shop.merchant)) as c:
            with agent.serve_profile(agent.platform_profile()) as url:
                return await agent.ShoppingAgent(c, url, log.append).shop("", 1, "exp-gb")
    done = anyio.run(go)
    assert done["status"] == "completed", log
    assert any(line.startswith("complete  order") for line in log)
