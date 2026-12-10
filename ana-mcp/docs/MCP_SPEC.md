# `ana-booking` MCP server — specification

An MCP (Model Context Protocol) server exposing ANA fare shopping as a set of tools.
Transport is **stdio**; the server is a single Python file with two dependencies.

- Source: `mcp/server.py`
- Server name: `ana-booking`
- Protocol: MCP `2025-11-25` (works with `mcp` SDK ≥ 2.0)
- Python: ≥ 3.10

## 1. Install

```bash
cd mcp
uv venv .venv
uv pip install --python .venv/bin/python -r requirements.txt
```

`requirements.txt`:

```
mcp>=2.0
httpx>=0.27
```

## 2. Register with a client

### opencode (`~/.config/opencode/opencode.json`)

```json
{
  "mcp": {
    "servers": {
      "ana": {
        "type": "local",
        "command": ["/ABS/PATH/mcp/.venv/bin/python", "/ABS/PATH/mcp/server.py"],
        "environment": { "ANA_MIN_GAP": "1.0" },
        "timeout": { "startup": 30000, "execution": 600000 }
      }
    }
  }
}
```

### Claude Desktop

```json
{
  "mcpServers": {
    "ana": {
      "command": "/ABS/PATH/mcp/.venv/bin/python",
      "args": ["/ABS/PATH/mcp/server.py"],
      "env": { "ANA_MIN_GAP": "1.0" }
    }
  }
}
```

### Anything else

Run the process and speak MCP JSON-RPC over stdin/stdout:

```bash
python mcp/server.py
```

## 3. Environment

| Variable | Default | Purpose |
|---|---|---|
| `ANA_MIN_GAP` | `0.8` | Minimum seconds between HTTP calls, shared by every local process |
| `ANA_MAX_INFLIGHT` | `3` | Concurrent requests per process |
| `ANA_RETRY_ATTEMPTS` | `5` | Attempts per request before giving up |
| `ANA_BREAKER_THRESHOLD` | `6` | Consecutive throttles that open the circuit breaker |
| `ANA_BREAKER_COOLDOWN` | `60` | Base breaker cooldown in seconds (doubles to 8x) |
| `ANA_MAX_RETRY_AFTER` | `30` | Cap applied to a server `Retry-After` |
| `ANA_RATE_STATE` | `~/.local/share/ana-mcp/cache/rate.json` | Shared pacing state |
| `ANA_LOCALE` | `en-AU` | `Accept-Language`; must be a supported ANA locale |
| `ANA_AUTH_TOKEN` | *required* | Bearer token from ANA's JS bundle |
| `ANA_KEY` | *required* | `key` header from ANA's JS bundle |
| `ANA_SECRET` | *required* | `secret` header from ANA's JS bundle |
| `ANA_MCP_CACHE` | `~/.local/share/ana-mcp/cache` | Cache directory |

The server refuses to start a request without all three credentials; nothing is
bundled. See [`../SECURITY.md`](../SECURITY.md) for where to read them.

## 4. Tools

Eight tools: four that shop, three that guard the boundary between a quote and a
payment, and one that reports local health. Example values below come from one
captured run — run the tool for current numbers, and see
[`SCENARIO.md`](SCENARIO.md) for the capture those examples were taken from.

### 4.1 `ana_locations`

Resolve a place or code to ANA's internal `LOCATION_ID`.

**Input**

```json
{
  "type": "object",
  "properties": {
    "query": { "type": "string", "description": "Place name or IATA code" },
    "limit": { "type": "integer", "minimum": 1, "maximum": 30, "default": 10 }
  },
  "required": ["query"]
}
```

**Output**

```json
{
  "query": "Narita",
  "count": 1,
  "locations": [
    { "name": "Tokyo (Narita Intl.)", "iataCode": "NRT",
      "code": "AirJp35Tokyo120", "type": "AIRPORT",
      "city": "Tokyo (All)", "exact_iata_match": false }
  ]
}
```

`exact_iata_match` is computed client-side because ANA's text search is fuzzy.

### 4.2 `ana_search_fares`

One-way or round-trip fare search.

**Input**

```json
{
  "type": "object",
  "properties": {
    "origin":          { "type": "string" },
    "destination":     { "type": "string" },
    "departure_date":  { "type": "string", "format": "date" },
    "return_date":     { "type": ["string", "null"], "format": "date", "default": null },
    "cabin":           { "enum": ["ECONOMY","PREMIUM_ECONOMY","BUSINESS","FIRST","ANY"],
                         "default": "ECONOMY" },
    "adults":          { "type": "integer", "minimum": 1, "default": 1 },
    "children":        { "type": "integer", "minimum": 0, "default": 0 },
    "infants":         { "type": "integer", "minimum": 0, "default": 0 },
    "max_options":     { "type": "integer", "minimum": 1, "maximum": 20, "default": 5 },
    "convert_to":      { "type": ["string", "null"], "default": null }
  },
  "required": ["origin", "destination", "departure_date"]
}
```

**Output — one-way**

```json
{
  "query": { "trip": "one_way", "cabin": "ECONOMY", "passengers": { "ADT": 1 },
             "origin": { "input": "DEL", "iataCode": "DEL", "code": "CitIn28NewDe200", "type": "CITY" },
             "destination": { "input": "NRT", "iataCode": "NRT", "code": "AirJp35Tokyo120", "type": "AIRPORT" } },
  "currency": "JPY",
  "total_results": 1,
  "result_set_id": "dba3011f-…",
  "itineraries": [
    {
      "itinerary": {
        "option_id": "1.420001", "duration": "17h35m", "stops": 1,
        "depart": "2026-12-25T11:00:00", "arrive": "2026-12-26T08:05:00",
        "marketing_airlines": ["NH"], "operating_airlines": ["TG","NQ"],
        "legs": [
          { "flight": "NH5946", "operated_by": "TG324",
            "from": "DEL", "from_terminal": "3", "depart": "2026-12-25T11:00:00",
            "to": "BKK", "arrive": "2026-12-25T16:30:00",
            "duration": "4h00m", "aircraft": "32Q", "layover": "7h40m" }
        ]
      },
      "fares": [
        { "fare_code": "ECOSTD", "fare_name": "ECO I STANDARD 2F",
          "total": { "amount": 327020, "currency": "JPY" },
          "base":  { "amount": 274300, "currency": "JPY" },
          "taxes": { "amount": 52720,  "currency": "JPY" },
          "seats_left": 4, "booking_class": "B" }
      ]
    }
  ]
}
```

**Output — round trip** (adds/uses these keys instead of per-itinerary `fares`)

```json
{
  "combined_lowest": {
    "total": { "amount": 380360, "currency": "JPY" },
    "base":  { "amount": 285000, "currency": "JPY" },
    "taxes": { "amount": 95360,  "currency": "JPY" },
    "seats_left": 4,
    "booking_classes": ["B","B","Q","Q"]
  },
  "combined_options": [
    { "total": { "amount": 380360 }, "base": { "amount": 285000 }, "taxes": { "amount": 95360 } },
    { "total": { "amount": 384880 }, "base": { "amount": 289300 }, "taxes": { "amount": 95580 } }
  ],
  "leg_fare_options": [
    { "bound": 1, "options": [ { "fare_code": "ECOSTD", "fare_name": "ECO I STANDARD 2F",
                                 "leg_amount": 264195, "currency": "JPY", "seats_left": 4 } ] }
  ],
  "itineraries": [ { "option_id": "1.420001", "legs": [ … ] },
                   { "option_id": "2.420002", "legs": [ … ] } ]
}
```

Contract rules:

- `combined_lowest` is the number to quote for a return.
- `combined_options` is an unlabeled ladder; do not map codes onto it.
- `itineraries` for a round trip has one entry per bound, in travel order.
- `note` is present when something degraded (e.g. combined lookup failed).
- With `convert_to`, matching entries gain `converted_total` and `fx` is added.

### 4.3 `ana_cheapest_dates`

**Input**

```json
{
  "type": "object",
  "properties": {
    "origin":      { "type": "string" },
    "destination": { "type": "string" },
    "start_date":  { "type": "string", "format": "date" },
    "end_date":    { "type": "string", "format": "date" },
    "cabin":       { "enum": ["ECONOMY","PREMIUM_ECONOMY","BUSINESS","FIRST","ANY"] },
    "adults":      { "type": "integer", "minimum": 1, "default": 1 },
    "step_days":   { "type": "integer", "minimum": 1, "default": 1 }
  },
  "required": ["origin", "destination", "start_date", "end_date"]
}
```

**Output**

```json
{
  "query": { "origin": "DEL", "destination": "NRT", "range": ["2026-12-22","2026-12-24"] },
  "currency": "JPY",
  "cheapest": { "date": "2026-12-22", "cheapest_total": 244070, "stops": 1,
                "duration": "17h35m", "flights": ["NH5946","NH808"],
                "fare_code": "ECOSTD", "options": 5 },
  "dates": [
    { "date": "2026-12-22", "available": true,  "cheapest_total": 244070, … },
    { "date": "2026-12-24", "available": true,  "cheapest_total": 431840, … },
    { "date": "2026-12-28", "available": false, "note": "no flights" }
  ]
}
```

Cost: one search (2 HTTP calls) per date. 31 days ≈ 62 calls, paced ≈ 1 s apart.

### 4.4 `ana_fx`

**Input**

```json
{ "type": "object",
  "properties": { "targets": { "type": "string", "default": "INR,USD,EUR" } } }
```

**Output**

```json
{ "base": "JPY", "rates": { "INR": 0.578262, "USD": 0.006221 },
  "source": "open.er-api.com (approximate, cached up to 6h)" }
```

### 4.5 `ana_health`

No input. Returns the local throttle/breaker state and request metrics without
touching the network:

```json
{ "credentials_configured": true,
  "pacing": { "min_gap_s": 0.8, "requests_per_min": 75.0,
              "max_inflight": 3, "cross_process": true,
              "shared_state": "~/.local/share/ana-mcp/cache/rate.json" },
  "breaker": { "state": "closed", "consecutive_throttles": 0,
               "opens": 0, "retry_after_s": 0.0 },
  "metrics": { "requests": 12, "ok": 12, "throttled": 0, "errors": 0,
               "retries": 0, "fast_fails": 0, "throttle_rate": 0.0,
               "latency_ms": { "p50": 412.0, "p95": 880.0, "max": 910.0,
                               "samples": 12 },
               "uptime_s": 61.2 } }
```

### 4.6 `ana_build_handoff`

Freezes one quote into a packet a human can act on. Never books, never creates a
cart, never touches payment.

**Input**

```json
{ "type": "object",
  "required": ["origin", "destination", "departure_date"],
  "properties": {
    "origin": { "type": "string" }, "destination": { "type": "string" },
    "departure_date": { "type": "string" },
    "return_date": { "type": "string", "description": "omit for one-way" },
    "cabin": { "type": "string", "enum": ["ECONOMY", "PREMIUM_ECONOMY", "BUSINESS", "FIRST", "ANY"] },
    "adults": { "type": "integer", "minimum": 1 },
    "children": { "type": "integer", "minimum": 0 },
    "infants": { "type": "integer", "minimum": 0 },
    "fare_code": { "type": "string", "description": "one-way only, e.g. ECOSTD" },
    "option_index": { "type": "integer", "minimum": 0, "default": 0 },
    "ttl_minutes": { "type": "integer", "minimum": 1, "maximum": 60, "default": 15 }
  } }
```

**Output**

```json
{ "handoff_id": "h_20261210T041500_b8d02b5ac8e1fdd8",
  "created": "2026-12-10T04:15:00+00:00",
  "expires": "2026-12-10T04:30:00+00:00", "ttl_minutes": 15,
  "currency": "JPY", "basis": "one_way | combined",
  "quote": { "total": 327020, "base": 274300, "taxes": 52720,
             "seats_left": 4, "fare_code": "ECOSTD", "fare_name": "ECO I STANDARD 2F" },
  "query": { "origin": { "iataCode": "DEL", "code": "CitIn28NewDe200" }, "…": "…" },
  "itineraries": [ { "duration": "17:35", "stops": 1, "legs": [ "…" ] } ],
  "fingerprint": "b8d02b5ac8e1fdd8",
  "browser": { "app": "https://booking.ana.co.jp/",
               "deep_link_available": false,
               "script": [ { "action": "open", "url": "…" },
                           { "action": "select", "target": "trip type", "value": "one-way" },
                           { "action": "select", "target": "bound 1 option",
                             "match": { "flights": ["NH5946", "NH808"] } },
                           { "action": "assert_text", "any_of": ["327,020", "¥327,020", "327020"] },
                           { "action": "stop", "before": "passenger details" } ] },
  "rules": { "human_pays": "…", "no_pii_in_this_packet": true, "…": "…" } }
```

`basis: "combined"` means ANA's round-trip through-fare, which ANA does not label
with a fare code — so `fare_code` is `null` there and passing `fare_code` with a
`return_date` is rejected.

**There is no deep link.** ANA's booking app keeps search criteria in memory and
never reads query parameters (verified against the served bundle:
`URLSearchParams` appears only inside its HTTP client, `location.search` never).
`browser.script` is therefore the handoff — a replay an agent executes against
the accessibility tree, followed by a price assertion and a hard stop.

### 4.7 `ana_verify_handoff`

**Input:** `{ "packet": { … the object from ana_build_handoff … } }`

**Output**

```json
{ "handoff_id": "h_…", "checked_at": "2026-12-10T04:20:00+00:00",
  "verdict": "ok | price_changed | seats_gone | itinerary_gone",
  "itinerary_matched": true,
  "quoted_total": 327020, "current_total": 327020, "currency": "JPY",
  "drift": 0, "drift_pct": 0.0, "seats_left": 4,
  "advice": "safe to show this total and continue to ANA's app" }
```

| Verdict | Meaning | Required behaviour |
|---|---|---|
| `ok` | same flights, same total | show it, continue |
| `price_changed` | same flights, new total | state the new total before anything is typed |
| `seats_gone` | fare or itinerary withdrawn | re-shop, offer the next one up |
| `itinerary_gone` | these flights are no longer sold | re-shop |

Never trusts the packet's own numbers; always re-queries ANA.

### 4.8 `ana_record_booking`

**Input**

```json
{ "type": "object", "required": ["pnr", "quoted_total"],
  "properties": {
    "pnr": { "type": "string", "description": "5-8 letters/digits" },
    "quoted_total": { "type": "integer" },
    "paid_total": { "type": "integer" },
    "currency": { "type": "string", "default": "JPY" },
    "handoff_id": { "type": "string" },
    "ticket_numbers": { "type": "string", "description": "comma-separated" },
    "notes": { "type": "string" } } }
```

**Output**

```json
{ "status": "reconciled | discrepancy", "summary": "paid exactly the quoted total",
  "pnr": "ABC123", "currency": "JPY", "quoted_total": 236980,
  "paid_total": 236980, "drift": 0, "drift_pct": 0.0,
  "handoff_id": "h_…", "tickets": [], "notes": null,
  "persisted": false,
  "privacy": "not stored; this server keeps no booking, passenger or payment data" }
```

Pure arithmetic: no network, nothing written to disk. Drift of ±1 is treated as
rounding.

## 5. Errors

- Input validation raises before any network call; the client receives an MCP
  tool error with a plain message (`cabin must be one of …`).
- ANA API rejections surface as `ANA API 400 for POST …: {"apiErrors":[…]}`.
- Throttling (403/429/5xx) is retried with jittered backoff; `Retry-After` is
  honoured. After repeated throttles the circuit breaker opens and further
  calls fail fast with a `retry_after` hint instead of hammering ANA. See
  [`RESILIENCE.md`](RESILIENCE.md).
- An empty result set is **not** an error: `total_results: 0` with a `note`.

## 6. Caching

| Cache | Key | TTL |
|---|---|---|
| `cache/locations.json` | `query|limit` | none (stable) |
| `cache/fx.json` | — | 6 h |

Delete the directory to force a refresh.

## 7. Conformance test

`samples/mcp_client.py` performs `initialize` → `tools/list` → one `tools/call`
and prints the result. `cli/ana.py selftest` asserts the API-level invariants
against live ANA, walking forward from today until it finds a date that still has
inventory rather than hard-coding one.

`tests/test_contract.py` is the offline counterpart: it checks that this document,
[`../samples/tools_openai.json`](../samples/tools_openai.json) and the tools the
server actually declares are the same set. Adding a tool in one place and
forgetting the others fails the build.
