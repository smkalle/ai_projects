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
and prints the result. `cli/ana.py selftest` asserts the API-level invariants.
