# ana-mcp

An MCP server, CLI and agent samples for **ANA's own fare engine**.

Ask an agent "what does ANA charge Delhi→Tokyo on 25 December?" and get real
inventory — itineraries, fare codes, base/taxes split, seats left — straight from
`booking.ana.co.jp`'s reservation API. No aggregator, no scraping, no browser.

> Unofficial. The API is not published by ANA; paths and client credentials were
> recovered from their public web bundle. ANA can change any of it without notice.

## What's here

```
ana-mcp/
├── docs/
│   ├── ANA_API.md        # reverse-engineered ANA booking API spec
│   └── MCP_SPEC.md       # MCP server + tool contract
├── mcp/
│   ├── server.py         # the MCP server (stdio, 4 tools)
│   ├── requirements.txt
│   └── opencode.example.json
├── cli/
│   └── ana.py            # dependency-free CLI + conformance tester
├── samples/
│   ├── mcp_client.py     # minimal MCP client
│   ├── agent_loop.py     # tool-calling agent loop
│   ├── tools_openai.json
│   ├── tools_anthropic.json
│   └── prompts.md
└── tests/
    ├── test_parsers.py   # offline tests against captured fixtures
    └── fixtures/
```

## Quick start

### 1. The CLI (no install)

```bash
python3 cli/ana.py locations "New Delhi"
python3 cli/ana.py search DEL NRT 2026-12-25
python3 cli/ana.py search DEL NRT 2026-12-25 --return 2027-01-06 --convert INR
python3 cli/ana.py cheapest DEL NRT 2026-12-20 2026-12-31
python3 cli/ana.py selftest
```

Pure standard library. Verifies the documented behaviour against the live API:

```
PASS  locations: DEL/NRT resolve to city/airport
      DEL -> CitIn28NewDe200 (CITY), NRT -> AirJp35Tokyo120 (AIRPORT)
PASS  one-way: fare totals split into base + taxes
      1 stop(s) 17:35 ECOSTD=327020 (base 274300+tax 52720)
PASS  round-trip: combined fare beats two one-ways
      combined 380360 vs two one-ways 621820 (saving 241460)
PASS  fx: JPY->INR available
      JPY->INR 0.578262
```

### 2. The MCP server

```bash
cd mcp
uv venv .venv
uv pip install --python .venv/bin/python -r requirements.txt
```

Register it (opencode example in `mcp/opencode.example.json`):

```json
{
  "mcp": {
    "servers": {
      "ana": {
        "type": "local",
        "command": ["/ABS/PATH/ana-mcp/mcp/.venv/bin/python",
                    "/ABS/PATH/ana-mcp/mcp/server.py"],
        "environment": { "ANA_MIN_GAP": "1.0" },
        "timeout": { "startup": 30000, "execution": 600000 }
      }
    }
  }
}
```

Restart the client, then ask for a fare. Four tools appear:

| Tool | Purpose |
|---|---|
| `ana_locations` | Resolve a place to ANA's `LOCATION_ID` |
| `ana_search_fares` | One-way and round-trip quotes |
| `ana_cheapest_dates` | Cheapest fare per date over a range |
| `ana_fx` | Approximate FX from JPY |

### 3. Samples

```bash
pip install mcp
python3 samples/mcp_client.py DEL NRT 2026-12-25
python3 samples/agent_loop.py
```

## Two findings that make this worth using

**Round trips are priced as through-fares, not sums of one-ways.**
DEL→NRT 25 Dec + NRT→DEL 6 Jan: the two one-ways were ¥327,020 + ¥294,800 =
¥621,820. ANA's combined round-trip fare for the same flights was **¥380,360**.
Any tool that adds one-ways overstates a return by ~40% here.

**City vs airport codes change the inventory you see.** Searching `DEL` (city)
found a 17h35 one-stop itinerary on 22 Dec at ¥244,070; searching the Narita
airport code alone returned a 25h two-stop itinerary. Prefer city codes unless
the user pins an airport.

## Tests

```bash
python3 tests/test_parsers.py    # offline, 12 tests, no deps
python3 cli/ana.py selftest      # live, hits ANA
```

## Caveats

- **JPY only.** ANA ignores `currencyCode`; `convert_to` is an approximate
  side-note from an FX API.
- **Throttled.** ANA's edge returns HTTP 403 under bursts. The server paces calls
  (~1 s) and retries with backoff; `ana_cheapest_dates` is intentionally slow.
- **Result sets expire.** ANA's `resultSetId` is short-lived; the server uses one
  per call and never persists it.
- **Credentials are public client values.** The bearer/key/secret ship inside
  booking.ana.co.jp's JS. Override with `ANA_AUTH_TOKEN`, `ANA_KEY`,
  `ANA_SECRET`, `ANA_LOCALE`.
- **`aswbe.ana.co.jp` (legacy) is WAF-blocked** from many networks. This project
  uses `booking.ana.co.jp` / `api.oms.ana.co.jp`, which are not.

## Docs

- [`docs/ANA_API.md`](docs/ANA_API.md) — endpoints, payloads, response schemas,
  error codes, verification recipe.
- [`docs/MCP_SPEC.md`](docs/MCP_SPEC.md) — tool contracts, return shapes,
  environment, registration.

## License

MIT — see [LICENSE](LICENSE). Fares, schedules and inventory belong to ANA.
