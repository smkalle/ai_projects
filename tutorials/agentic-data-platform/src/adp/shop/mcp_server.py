"""The UCP MCP binding: one MCP tool per UCP operation, served over streamable HTTP.

Follows services/shopping/mcp.openrpc.json of UCP 2026-04-08:

- every tool takes `meta` with `ucp-agent.profile` (the agent's profile URL), plus `id`,
  `checkout` or `catalog` as the operation needs; complete and cancel also need
  `meta.idempotency-key`;
- a result is the UCP payload as `structuredContent`, with the same JSON as text content for
  clients that only read text;
- business outcomes (out of stock, payment declined, untrusted catalog) are ordinary results
  carrying `messages`; negotiation and protocol failures are JSON-RPC errors with the UCP codes
  (-32001 for negotiation, -32000 for protocol, -32602 for invalid params).

Tool inputs are validated against the UCP JSON Schemas by the merchant before anything happens.
One extra tool, `explain_data_trust`, is outside UCP and says so: it lets an agent ask why the
shop is or is not selling, from the data platform's point of view.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.shared.exceptions import MCPError

from . import ucp
from .merchant import Merchant, Outcome

INVALID_PARAMS = -32602

_META = {
    "type": "object",
    "description": "Request metadata. ucp-agent.profile is the URL of your UCP platform profile.",
    "required": ["ucp-agent"],
    "additionalProperties": True,
    "properties": {
        "ucp-agent": {"type": "object", "required": ["profile"],
                      "properties": {"profile": {"type": "string", "format": "uri"}}},
        "idempotency-key": {"type": "string", "format": "uuid",
                            "description": "Unique key for retry safety (UUID)."},
    },
}
_META_IDEM = {"allOf": [_META, {"required": ["ucp-agent", "idempotency-key"]}]}
_ID = {"type": "string", "description": "Checkout session id"}


def _obj(desc: str) -> dict:
    return {"type": "object", "description": desc, "additionalProperties": True}


_CHECKOUT_CREATE = _obj(
    "UCP checkout (schemas/shopping/checkout.json with the fulfillment extension), create mode. "
    'Example: {"line_items":[{"item":{"id":"85123A"},"quantity":2}],"buyer":{"email":"..."},'
    '"fulfillment":{"methods":[{"type":"shipping","destinations":[{"street_address":"...",'
    '"address_locality":"London","postal_code":"...","address_country":"GB"}]}]}}')
_CHECKOUT_UPDATE = _obj("The full checkout as it should now be (update replaces): line_items with their ids, "
                        "buyer, fulfillment with the chosen groups[].selected_option_id.")
_CHECKOUT_COMPLETE = _obj(
    'Completion data: {"payment":{"instruments":[{"id":"pi_1","handler_id":"mock_payment_handler",'
    '"type":"card","credential":{"type":"token","token":"success_token"}}]}}. Test tokens only.')

TOOLS: dict[str, tuple[str, dict]] = {
    "search_catalog": ("Search the shop's catalog by keywords, with optional price filter (minor units) and "
                       "cursor pagination.",
                       {"meta": _META, "catalog": _obj('UCP search request, e.g. {"query":"lantern",'
                                                       '"pagination":{"limit":5}}')}),
    "lookup_catalog": ("Look up products by id (SKU), up to 50 at a time.",
                       {"meta": _META, "catalog": _obj('UCP lookup request: {"ids":["85123A"]}')}),
    "get_product": ("Get one product's details by id.",
                    {"meta": _META, "catalog": _obj('UCP get_product request: {"id":"85123A"}')}),
    "create_checkout": ("Create a checkout session from line items; the response lists what is still "
                        "missing in messages.", {"meta": _META, "checkout": _CHECKOUT_CREATE}),
    "get_checkout": ("Get a checkout session's current state.", {"meta": _META, "id": _ID}),
    "update_checkout": ("Replace a checkout session's line items, buyer and fulfillment choices.",
                        {"meta": _META, "id": _ID, "checkout": _CHECKOUT_UPDATE}),
    "complete_checkout": ("Pay and place the order. Needs status ready_for_complete.",
                          {"meta": _META_IDEM, "id": _ID, "checkout": _CHECKOUT_COMPLETE}),
    "cancel_checkout": ("Cancel a checkout session.", {"meta": _META_IDEM, "id": _ID}),
}
REQUIRED = {"search_catalog": ["meta", "catalog"], "lookup_catalog": ["meta", "catalog"],
            "get_product": ["meta", "catalog"], "create_checkout": ["meta", "checkout"],
            "get_checkout": ["meta", "id"], "update_checkout": ["meta", "id", "checkout"],
            "complete_checkout": ["meta", "id", "checkout"], "cancel_checkout": ["meta", "id"]}

EXTRA_TOOL = "explain_data_trust"
EXTRA_DESC = ("Not part of UCP: this shop's own tool. Explains whether the catalog the shop sells from is "
              "trusted by its data platform (owner, glossary term, passing tests, all the way upstream), "
              "and lists the upstream tables.")

_READ_ONLY = {"search_catalog", "lookup_catalog", "get_product", "get_checkout", EXTRA_TOOL}


def tool_list() -> list[types.Tool]:
    tools = [types.Tool(name=name, description=desc,
                        input_schema={"type": "object", "properties": props, "required": REQUIRED[name],
                                      "additionalProperties": False},
                        annotations=types.ToolAnnotations(read_only_hint=name in _READ_ONLY,
                                                          idempotent_hint=name != "create_checkout",
                                                          destructive_hint=False, open_world_hint=False))
             for name, (desc, props) in TOOLS.items()]
    tools.append(types.Tool(name=EXTRA_TOOL, description=EXTRA_DESC,
                            input_schema={"type": "object", "properties": {}},
                            annotations=types.ToolAnnotations(read_only_hint=True, open_world_hint=False)))
    return tools


def _result(body: dict, is_error: bool = False) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=json.dumps(body))],
                                structured_content=body, is_error=is_error)


def call(merchant: Merchant, name: str, args: dict[str, Any] | None) -> types.CallToolResult:
    """Run one tool call; raises MCPError for JSON-RPC errors."""
    args = args or {}
    if name == EXTRA_TOOL:
        st = merchant.trust.status()
        return _result({**st.to_dict(), "explanation": st.explain(), "catalog_products": len(merchant.catalog)})
    if name not in TOOLS:
        raise MCPError(INVALID_PARAMS, f"Unknown tool {name!r}")
    missing = [k for k in REQUIRED[name] if k not in args]
    unknown = [k for k in args if k not in TOOLS[name][1]]
    if missing or unknown:
        raise MCPError(INVALID_PARAMS, f"{name}: missing {missing}" if missing else f"{name}: unknown {unknown}")
    meta = args["meta"]
    if not isinstance(meta, dict):
        raise MCPError(INVALID_PARAMS, "meta must be an object")
    agent = meta.get("ucp-agent")
    profile = agent.get("profile") if isinstance(agent, dict) else None
    key = meta.get("idempotency-key")
    if name in ("complete_checkout", "cancel_checkout") and not key:
        raise MCPError(INVALID_PARAMS, f"{name} needs meta.idempotency-key")
    for k in ("checkout", "catalog"):
        if k in args and not isinstance(args[k], dict):
            raise MCPError(INVALID_PARAMS, f"{k} must be an object")
    try:
        neg = merchant.negotiate(profile)
        m = merchant
        out: Outcome = {
            "search_catalog": lambda: m.search_catalog(neg, args["catalog"]),
            "lookup_catalog": lambda: m.lookup_catalog(neg, args["catalog"]),
            "get_product": lambda: m.get_product(neg, args["catalog"]),
            "create_checkout": lambda: m.create_checkout(neg, args["checkout"], key),
            "get_checkout": lambda: m.get_checkout(neg, str(args["id"])),
            "update_checkout": lambda: m.update_checkout(neg, str(args["id"]), args["checkout"], key),
            "complete_checkout": lambda: m.complete_checkout(neg, str(args["id"]), args["checkout"], key),
            "cancel_checkout": lambda: m.cancel_checkout(neg, str(args["id"]), key),
        }[name]()
    except ucp.ProtocolError as e:
        raise MCPError(e.mcp_code, e.content, e.body()) from None
    if out.status == 400:  # request failed schema validation: invalid params, with the details
        raise MCPError(INVALID_PARAMS, "Request does not match the UCP schema", out.body)
    return _result(out.body)


def build_server(merchant: Merchant) -> Server:
    async def list_tools(ctx, params) -> types.ListToolsResult:
        return types.ListToolsResult(tools=tool_list())

    async def call_tool(ctx, params: types.CallToolRequestParams) -> types.CallToolResult:
        # The merchant is synchronous (SQLite, DuckDB, profile fetches): keep it off the event loop.
        return await asyncio.to_thread(call, merchant, params.name, params.arguments)

    return Server(merchant.config.name, version=ucp.VERSION,
                  instructions=("A UCP merchant (Universal Commerce Protocol 2026-04-08). Pass your platform "
                                "profile URL in meta.ucp-agent.profile on every call. Flow: search_catalog → "
                                "create_checkout → update_checkout until status is ready_for_complete → "
                                "complete_checkout. Payments accept test tokens only."),
                  on_list_tools=list_tools, on_call_tool=call_tool)
