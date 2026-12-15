# An agentic merchant shop on the data platform (UCP over MCP)

The ecommerce demo builds a governed warehouse from open data. This chapter puts a shop on top of
it that **AI agents buy from**, speaking the [Universal Commerce Protocol](https://ucp.dev) (UCP)
over **MCP** and REST. The data platform stays in charge throughout:

```
 open data ─► DuckDB warehouse ─► mart.shop_catalog ──(trust gate: OpenMetadata rule)──► UCP shop
     ▲            tests, owners,          │                                          │  MCP /ucp/mcp
     │            glossary, lineage       └──── lineage in OpenMetadata ─────────────┤  REST /ucp
     │                                                                               ▼
 raw.shop_order_lines ◄── export on each build ◄── shop.db (checkouts, orders, stock) ◄── AI agents
     └─► mart.agent_sales
```

1. **The catalog is a governed model.** `mart.shop_catalog` is built from the products that
   actually sold in the last 180 days of data. Each product is named by its most common description
   and priced at its most common unit price. It has an owner (`commerce-team`), a domain
   (`Commerce`), glossary terms (Shop Catalog, List Price) and tests.
2. **The shop only sells trusted data.** Before every search and checkout, the shop asks the
   control plane whether `mart.shop_catalog` is trusted. That is the same rule the reports use: an
   owner, a glossary term and passing tests, for the table and everything upstream. If the answer
   is no, searches return nothing and checkouts are refused with a `data_untrusted` message that
   names the failing table. An agent cannot buy from a catalog the platform does not vouch for.
3. **Agents shop over UCP.**
   - *Discovery:* `/.well-known/ucp`.
   - *Negotiation:* the agent's own profile is fetched on every call.
   - *Operations:* catalog search and lookup, checkout with shipping options, payment with a test
     token.
   - *Transports:* both bindings share one state.
4. **Orders come back as data.** Each warehouse build exports the shop's completed orders to
   `raw.shop_order_lines`. That table has its own owner, tests and lineage. `mart.agent_sales`
   reports sales per day and per agent.
5. **OpenMetadata knows the shop exists.** The shop is registered as an API service:
   - an API service `adp_shop` with a collection `ucp`;
   - one endpoint per UCP operation;
   - lineage from `mart.shop_catalog` to the endpoints that read it;
   - lineage from `complete_checkout` to `raw.shop_order_lines`.

## Run it

```bash
pip install -e '.[demo,shop]'
adp-ecommerce demo --sample          # or `adp-ecommerce demo` for the real Online Retail II data
adp-shop serve                       # http://127.0.0.1:8182
adp-shop agent --query lantern       # another terminal: a scripted agent shops over MCP
```

Or in one step: `infra/scripts/seed-ecommerce.sh --shop` (add `--sample` to stay offline).

On the real data, the agent's run looks like this (taken from a run of this code):

```
discover  http://127.0.0.1:8182/.well-known/ucp: UCP 2026-04-08, MCP at http://127.0.0.1:8182/ucp/mcp
profile   this agent's platform profile: http://127.0.0.1:44109/profile.json
trust     adp_duckdb.ecommerce.mart.shop_catalog: trusted (3,442 products)
search    'lantern': 18 matches; top 3:
            22464    Hanging Metal Heart Lantern                  £1.65  (source adp_duckdb.ecommerce.mart.shop_catalog)
            23082    Set 6 Paper Table Lantern Hearts             £3.75  (source adp_duckdb.ecommerce.mart.shop_catalog)
            23083    Set 6 Paper Table Lantern Stars              £3.75  (source adp_duckdb.ecommerce.mart.shop_catalog)
create    chk_e3b0688a843d175a: ready_for_complete, total £8.25
            option std-gb  Standard delivery      £4.95
            option exp-gb  Express delivery       £9.95
update    shipping exp-gb: ready_for_complete, total £13.25
complete  order ADP-068572 (ord_fa8ce0068572) http://127.0.0.1:8182/orders/ord_fa8ce0068572
```

Then close the loop:

```bash
adp-ecommerce build && adp-ecommerce graph   # the agent's order is now raw.shop_order_lines
adp-ecommerce publish-openmetadata --dry-run # see the apiService / apiEndpoint / lineage requests
```

### Use it from your own agent (Claude Code, Claude Desktop, any MCP client)

The shop is a streamable-HTTP MCP server. UCP requires every call to carry the agent's
**platform profile** URL, so start one and give the URL to your agent:

```bash
adp-shop profile                                    # serves http://127.0.0.1:8183/profile.json
claude mcp add --transport http adp-shop http://127.0.0.1:8182/ucp/mcp
```

Then ask it something like *"Using the adp-shop tools with meta
{"ucp-agent": {"profile": "http://127.0.0.1:8183/profile.json"}}, buy two lanterns shipped to
1 Example Street, London N1 9GU, GB, for buyer@example.com; pay with the test token success_token."*
The tool descriptions and the server instructions explain the rest of the flow.

## The trust gate, live

Make an upstream test fail and the running shop stops selling straight away. The gate re-checks
whenever the pipeline rewrites `catalog.json`:

```
trust     adp_duckdb.ecommerce.mart.shop_catalog: NOT trusted (117 products)
          error: data_untrusted: This shop is not taking orders: its catalog failed the data platform's
          trust check (adp_duckdb.ecommerce.mart.shop_catalog is not trusted: untrusted upstream:
          adp_duckdb.ecommerce.stg.order_lines). Try again after the catalog's data checks pass.
search    'heart': nothing to buy
```

The gate has already earned its keep on real data. On its first run against Online Retail II, the
shop refused to open: the test `mart.shop_catalog.list_price_positive` failed. The data sells
"PADS TO MATCH ALL CUSHIONS" at £0.001, which rounds to a price of 0p. The model now leaves out
prices below one penny, and the check stays as the guard: it is now generated from the
[ontology](ONTOLOGY.md)'s `OfferShape` (list price > 0) as `onto_list_price_minor_above`.

`adp-shop serve --trust-source openmetadata` reads the catalog from a live OpenMetadata
(`OPENMETADATA_HOST_PORT`, `OPENMETADATA_JWT_TOKEN`) instead of the local manifest. If the gate
cannot reach its source, it keeps its last answer, marked `stale`. With no answer at all, it fails
closed: the shop does not sell.

## What the shop implements

UCP release **2026-04-08**. The JSON Schemas, OpenAPI and OpenRPC files are vendored unchanged in
`src/adp/shop/ucp_spec/` (Apache 2.0; source tag and commit in its README).

| | |
| --- | --- |
| Discovery | `GET /.well-known/ucp`: service `dev.ucp.shopping` over `rest` (`/ucp`) and `mcp` (`/ucp/mcp`) |
| Capabilities | `dev.ucp.shopping.checkout`, `dev.ucp.shopping.fulfillment` (extends checkout), `dev.ucp.shopping.catalog.search`, `dev.ucp.shopping.catalog.lookup` |
| Negotiation | profile from `UCP-Agent: profile="…"` (REST) or `meta["ucp-agent"].profile` (MCP). The version must be 2026-04-08, the profile must validate against the UCP schema, and capabilities are intersected with orphaned extensions pruned. Profiles are fetched over https only (or http to loopback in development), with no redirects, a 512 KB limit, and caching that honours `Cache-Control` |
| MCP tools | `search_catalog`, `lookup_catalog`, `get_product`, `create_checkout`, `get_checkout`, `update_checkout`, `complete_checkout`, `cancel_checkout`. Results are `structuredContent` plus a text copy. Negotiation errors are JSON-RPC `-32001` and invalid params are `-32602`, with the UCP code in `error.data` |
| Extra tool | `explain_data_trust`. It is **not part of UCP**, and its description says so. It lets an agent ask why the shop is or is not selling |
| Validation | Every request is validated against the UCP schemas, in the create, update or complete request mode that the schemas' `ucp_request` annotations define. The tests validate every response too |
| Checkout | Statuses `incomplete` → `ready_for_complete` → `completed`, plus `canceled`, and expiry after 6 h. Prices are integer pence. Totals are `subtotal`, `fulfillment` and `total`. `links` point to the terms, privacy and delivery pages, and `continue_url` to a hand-off page |
| Fulfillment | Shipping only. Options depend on the destination country: GB standard £4.95 (free from £50) or express £9.95; EU £12.50 or £25.00; elsewhere £19.95. The cheapest option is preselected, and the agent picks another with `groups[].selected_option_id` |
| Messages | `item_unavailable`, `out_of_stock`, `quantity_adjusted` (a warning when stock is short), `missing` (with a JSONPath), `payment_failed`, `data_untrusted`, and `already_completed` / `already_canceled` on `$.status` |
| Payment | Handler `dev.mock.payment_handler` (`mock_payment_handler`), the test handler used by UCP's samples. `success_token` pays and `fail_token` is declined. Card numbers are refused outright, and the token is never echoed back |
| Idempotency | complete and cancel require a key (`Idempotency-Key` header or `meta.idempotency-key`). The same key with the same request replays the stored response; with a different request it is refused (409). Completing twice never places a second order |
| Stock | Optional, per SKU (`adp-shop stock SKU 5`). Untracked SKUs are always available. Stock is taken in the same transaction that writes the order |

### Not implemented (yet)

- **The order capability** (`dev.ucp.shopping.order`: order webhooks to the agent). It needs signed
  webhooks (RFC 9421 HTTP message signatures), so the shop does not advertise it. Orders are
  visible at their `permalink_url` and in the warehouse.
- **Request signatures and agent authentication.** Any agent with a valid profile can shop. For a
  real merchant, add signature verification on profiles and requests before anything else.
- **Carts, discounts, buyer consent, AP2 mandates**, and the identity-linking capability.
- **Taxes.** Prices are treated as VAT-inclusive, as the source data's are.

## Code map

| File | What it does |
| --- | --- |
| `src/adp/ecommerce/models.py` | `mart.shop_catalog`, `raw.shop_order_lines` and `mart.agent_sales`, with their tests, owners, terms and lineage |
| `src/adp/ecommerce/sources/shop_orders.py` | exports shop orders to `raw/shop_order_lines.parquet` at the start of every build |
| `src/adp/ecommerce/openmetadata_publish.py` | `publish_shop`: the API service, collection, endpoints and lineage |
| `src/adp/shop/ucp.py` | business profile, profile fetching and validation, negotiation, envelopes, error shapes |
| `src/adp/shop/schemas.py` | the vendored UCP schemas, offline `$ref` resolution, request modes |
| `src/adp/shop/trust.py` | the trust gate (manifest or live OpenMetadata, cached, fails closed) |
| `src/adp/shop/catalog.py` | loads `mart.shop_catalog` read-only, reloads after each build, search and UCP product shapes |
| `src/adp/shop/merchant.py` | the business rules: checkout, shipping, payment, orders; transport-agnostic |
| `src/adp/shop/store.py` | SQLite state: checkouts, orders, order lines, idempotency keys, stock |
| `src/adp/shop/mcp_server.py`, `rest.py`, `app.py` | the two bindings and the human pages in one ASGI app |
| `src/adp/shop/agent.py` | the scripted shopping agent and its platform profile |
| `tests/test_shop.py` | both bindings, negotiation, idempotency, stock, the trust gate, the warehouse loop, OpenMetadata |

The operational store is SQLite, because it is enough for a tutorial. In production, the
shop's state (checkouts, orders, stock) belongs in an operational database such as Astra DB,
which the platform already provisions. The order export then becomes a CDC feed rather than a
file written at build time.

## What was verified, and what was not

- Verified here:
  - `pytest` (tests/test_shop.py).
  - Live runs of `adp-shop serve` with `adp-shop agent` over streamable HTTP, on the sample and on
    the full Online Retail II data.
  - Wire-level JSON-RPC error codes.
  - The live trust gate.
  - Every UCP response, validated against the 2026-04-08 schemas.
- Not run yet:
  - UCP's official conformance suite (Universal-Commerce-Protocol/conformance), which targets the
    REST binding.
  - A live OpenMetadata for the API-service requests. Their bodies were checked against the
    OpenMetadata 2.1.1 JSON schemas but have not been sent to a live server.
