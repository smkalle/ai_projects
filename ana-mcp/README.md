# ana-mcp

An MCP server, CLI and agent samples for **ANA's own fare engine**.

Ask an agent "what does ANA charge Delhi→Tokyo on 24 January?" and get real
inventory — itineraries, fare codes, base/taxes split, seats left — straight from
`booking.ana.co.jp`'s reservation API. No aggregator, no scraping, no browser.

> **Unofficial.** The API is not published by ANA; paths and client credentials
> were recovered from their public web bundle. ANA can change any of it without
> notice. See [SECURITY.md](SECURITY.md) for the credentials stance.

> **Source of truth:** this folder in
> [`smkalle/ai_projects`](https://github.com/smkalle/ai_projects/tree/main/ana-mcp).
> [`smkalle/ana-mcp`](https://github.com/smkalle/ana-mcp) is a published mirror,
> refreshed with `scripts/sync-standalone.sh`.

## What's here

```
ana-mcp/
├── docs/
│   ├── ANA_API.md        # reverse-engineered ANA booking API spec
│   ├── MCP_SPEC.md       # MCP server + tool contract
│   ├── SCENARIO.md       # the Delhi→Tokyo journey, turn by turn
│   └── HYBRID_FLOW.md    # plan: MCP + browser-use to ANA's checkout
├── mcp/
│   ├── server.py         # the MCP server (stdio, 4 tools)
│   ├── requirements.txt
│   ├── pyproject.toml
│   └── opencode.example.json
├── cli/
│   └── ana.py            # dependency-free CLI + conformance tester
├── samples/
│   ├── mcp_client.py     # minimal MCP client
│   ├── agent_loop.py     # tool-calling agent loop
│   ├── tools_openai.json
│   ├── tools_anthropic.json
│   └── prompts.md
├── scripts/
│   ├── setup.sh          # venv + deps + verify (+ optional registration)
│   ├── selftest.sh       # offline tests, optionally the live check
│   └── sync-standalone.sh# publish to the mirror repo
├── tests/
│   ├── test_parsers.py   # offline tests against captured fixtures
│   └── fixtures/
├── scenarios/
│   ├── prompts.md        # 20-prompt script for one real journey
│   ├── expected.json     # the same journey as data
│   └── verify.py         # replays it against ANA
└── SECURITY.md
```

## Setup

```bash
git clone https://github.com/smkalle/ai_projects.git
cd ai_projects/ana-mcp
./scripts/setup.sh
```

The script creates `mcp/.venv`, installs `mcp` and `httpx`, imports the server to
prove the tool registry builds, and runs the offline tests. Add
`--register-opencode` to write the `ana` entry into
`~/.config/opencode/opencode.json` (it backs the file up first).

Before the first live call, export ANA's public client credentials — they are
read from the environment and are **not** stored in this repo:

```bash
export ANA_AUTH_TOKEN="..."   # from booking.ana.co.jp's JS bundle
export ANA_KEY="..."
export ANA_SECRET="..."
```

`./cli/ana.py --help` and `SECURITY.md` explain how to refresh them.

Requirements: Python 3.10+ and `git`. `uv` is used when present, otherwise the
standard library `venv`.

## The CLI (no setup needed)

`cli/ana.py` is pure standard library, so it runs straight from a clone:

```bash
python3 cli/ana.py locations "New Delhi"
python3 cli/ana.py search DEL NRT 2026-12-25
python3 cli/ana.py search DEL NRT 2026-12-25 --return 2027-01-06 --convert INR
python3 cli/ana.py search DEL NRT 2026-12-25 --cabin BUSINESS
python3 cli/ana.py cheapest DEL NRT 2026-12-20 2026-12-31
python3 cli/ana.py fx INR,USD
python3 cli/ana.py selftest
```

`selftest` verifies the documented behaviour against the live API:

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

## The MCP server

`scripts/setup.sh` prepares it; register it with your client.

**opencode** (`~/.config/opencode/opencode.json`):

```json
{
  "mcp": {
    "servers": {
      "ana": {
        "type": "local",
        "command": ["/ABS/PATH/ai_projects/ana-mcp/mcp/.venv/bin/python",
                    "/ABS/PATH/ai_projects/ana-mcp/mcp/server.py"],
        "environment": {
          "ANA_AUTH_TOKEN": "<from booking.ana.co.jp JS bundle>",
          "ANA_KEY": "<from booking.ana.co.jp JS bundle>",
          "ANA_SECRET": "<from booking.ana.co.jp JS bundle>",
          "ANA_MIN_GAP": "1.0"
        },
        "timeout": { "startup": 30000, "execution": 600000 }
      }
    }
  }
}
```

**Claude Desktop** (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "ana": {
      "command": "/ABS/PATH/ai_projects/ana-mcp/mcp/.venv/bin/python",
      "args": ["/ABS/PATH/ai_projects/ana-mcp/mcp/server.py"],
      "env": {
        "ANA_AUTH_TOKEN": "<from booking.ana.co.jp JS bundle>",
        "ANA_KEY": "<from booking.ana.co.jp JS bundle>",
        "ANA_SECRET": "<from booking.ana.co.jp JS bundle>"
      }
    }
  }
}
```

Restart the client; eight tools appear — five for search and pricing, three for
the human-checkout handoff (`ana_build_handoff`, `ana_verify_handoff`,
`ana_record_booking`):

| Tool | Purpose |
|---|---|
| `ana_locations` | Resolve a place to ANA's `LOCATION_ID` |
| `ana_search_fares` | One-way and round-trip quotes |
| `ana_cheapest_dates` | Cheapest fare per date over a range |
| `ana_build_handoff` | Freeze one quote into a handoff packet + browser replay script |
| `ana_verify_handoff` | Re-price a packet; report drift, seats, verdict |
| `ana_record_booking` | Reconcile what was paid against what was quoted |
| `ana_fx` | Approximate FX from JPY |
| `ana_health` | Local pacing, breaker and request-health state (offline) |

The last four are about the boundary: three of them exist to stop an agent
quoting a number it can no longer back up, and the fourth never let an agent pay.

## Samples

```bash
./scripts/setup.sh
python3 samples/mcp_client.py DEL NRT 2026-12-25
python3 samples/agent_loop.py
```

`agent_loop.py` runs the full model → tool call → MCP → answer loop with a
scripted "model", so it needs no API key. `samples/README.md` shows how to swap in
OpenAI or Anthropic, and `samples/prompts.md` has a system prompt that stops an
agent quoting fares wrongly.

## Two findings that make this worth using

**Round trips are priced as through-fares, not sums of one-ways.**
DEL→NRT 24 Jan + NRT→DEL 31 Jan: the two one-ways were ¥140,300 + ¥294,800 =
¥435,100. ANA's combined round-trip fare for the same flights was **¥236,980**.
Any tool that adds one-ways overstates a return by 46% here.

**City vs airport codes change the inventory you see.** Pinning the destination
to Narita (`NRT`) answers with a 17h35 one-stop via Bangkok; asking for Haneda
(`HND`) on the same date returns two nonstops (`NH838`, `NH6892`). The code you
pass changes which airline's inventory you are even shown — prefer city codes
unless the user pins an airport.

## The scenario

The project started as one real question — *Delhi to Tokyo for Christmas* — and
that journey is now documented twice, so it can be read and so it can be checked:

- [`docs/SCENARIO.md`](docs/SCENARIO.md) — the flow turn by turn: what the agent
  does, where it hands off, and the four prompts that must be refused.
- [`scenarios/prompts.md`](scenarios/prompts.md) — the same thing as 20 prompts
  you can paste one at a time.
- [`scenarios/verify.py`](scenarios/verify.py) — replays it against ANA and
  checks every number in both documents.

```bash
python3 scenarios/verify.py            # live, 27 claims, ~40s
python3 scenarios/verify.py --offline  # fixtures only
```

```
PASS  combined beats two one-ways
      combined 236,980 < one-ways 435,100 (saving 198,120)
PASS  one-way duration
      17:35
```

Structure is asserted hard; prices warn when they drift and fail under
`--strict`; a date ANA has stopped selling reports `STALE` and tells you to
re-capture with `scenarios/capture.py`. The point is that the docs can't quietly
go stale.

## Tests

```bash
./scripts/selftest.sh --offline   # parsers + handoff + docs contract + resilience, ~10s
./scripts/selftest.sh             # adds the live conformance check
./scripts/eval.sh                 # parser + handoff + contract + resilience sets
python3 scenarios/verify.py       # the documented scenario, live (27 claims)
```

The offline suite runs against captured API responses in `tests/fixtures/`, so it
works with no network. `mcp/.venv` is only needed for the MCP server; the
parser, handoff and contract tests need nothing but Python.

Three suites, three jobs:

| Suite | Question it answers |
|---|---|
| `tests/test_parsers.py` | does the parser still read ANA's payloads correctly? |
| `tests/test_handoff.py` | does the packet/verify/reconcile contract hold? (pure, no socket) |
| `tests/test_contract.py` | do the docs, the sample schemas and the server agree on which tools exist? |

`scripts/eval.sh` runs the resilience sets described in
[`docs/RESILIENCE.md`](docs/RESILIENCE.md): pacing under threads, the
shared cross-process budget, the in-flight cap, retries and the circuit breaker,
cache atomicity, metrics, and an end-to-end run against a fake ANA edge that
returns 403 on bursts. `./scripts/loadtest.py` is the opt-in ramp against the
real edge.

CI lives in `.github/workflows/ci.yml` and runs from the mirror repo — GitHub
only executes workflows at a repository root, so inside this monorepo folder it
is inert. It is deliberately a thin wrapper around exactly what
`./scripts/eval.sh` runs, because at the time of writing GitHub Actions on this
account is blocked at the account level:

```
The job was not started because your account is locked due to a billing issue.
```

Every job dies in three seconds without running a step, so a green badge here
would be a lie. The local gate is the real one; the workflow is honest about
being the same command.

## Caveats

- **JPY only.** ANA ignores `currencyCode`; `convert_to` is an approximate
  side-note from an FX API.
- **Throttled.** ANA's edge returns HTTP 403 under bursts and rejects a default
  `Python-urllib` User-Agent outright. The server paces calls (~1 s, shared by
  every local process), sends an explicit UA, retries with jittered backoff and
  opens a circuit breaker instead of hammering. `ana_cheapest_dates` is
  intentionally slow; see [`docs/RESILIENCE.md`](docs/RESILIENCE.md).
- **Result sets expire.** ANA's `resultSetId` is short-lived; the server uses one
  per call and never persists it.
- **Legacy host blocked.** `aswbe.ana.co.jp` is WAF-blocked from many networks;
  this uses `booking.ana.co.jp` / `api.oms.ana.co.jp`, which are not.

## Docs

- [`docs/ANA_API.md`](docs/ANA_API.md) — endpoints, payloads, response schemas,
  round-trip combined pricing, error codes, throttling/WAF behaviour, and a
  verification recipe.
- [`docs/MCP_SPEC.md`](docs/MCP_SPEC.md) — tool contracts, return shapes,
  environment variables, client registration.
- [`docs/HYBRID_FLOW.md`](docs/HYBRID_FLOW.md) — plan for combining this server
  with a `browser-use` client to reach ANA's own checkout: stage map, handoff
  contract, phases, guardrails.
- [`docs/SCENARIO.md`](docs/SCENARIO.md) — the Delhi→Tokyo journey as user
  prompts, the itinerary, the invariants, and the handoff boundary.
- [`scenarios/`](scenarios/) — the same journey as a pasteable prompt script, a
  machine-readable claim set, a live checker and a re-capture script.
- [`docs/RESILIENCE.md`](docs/RESILIENCE.md) — the concurrency checklist:
  pacing, cross-process budget, retries, circuit breaker, cache atomicity,
  observability, and the evaluator for each.
- [`SECURITY.md`](SECURITY.md) — credentials, data handling, responsible use.

## License

MIT — see [LICENSE](LICENSE). Fares, schedules and inventory belong to ANA.
