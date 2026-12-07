# Resilience and scale

The ANA edge is shared infrastructure, and it throttles bursts with `HTTP 403`.
This server is safe for one sequential user out of the box, but the original
design had seven concrete failure modes under concurrency. This document is the
architecture checklist for fixing them, plus the evaluator that proves each fix.

The rule for this folder: **a fix without an evaluator is not a fix.** Every set
below has at least one test in `tests/test_resilience.py` that fails if the fix
is reverted, and the two "meta" tests fail if the evaluator itself goes blind
(see [Evaluators that can fail](#evaluators-that-can-fail)).

## The sets

| Set | Failure mode at scale | Fix | Evaluator |
|-----|----------------------|-----|-----------|
| 0 | Parser regressions while hardening | Keep fixtures untouched | `TestOneWay`… in `tests/test_parsers.py` |
| 1 | `_pace()` check-sleep-write race: N threads read the same timestamp and fire together | `_Pacer` grants one slot at a time under a lock, grant-on-demand | `TestPacing` |
| 2 | Pacing is per process; 3 windows = 3x the rate on one IP | Pacer state lives in a file guarded by `flock`, shared by every process | `TestCrossProcess` |
| 3 | One `httpx.Client` per request, unbounded threads inside `_request` | One keep-alive client per process, `BoundedSemaphore` in-flight cap | `TestConcurrencyCap` |
| 4 | Retry storms: every thread retries the same 403 window, no `Retry-After` | Equal-jitter backoff, `Retry-After` honoured, circuit breaker with half-open probe | `TestBreaker` |
| 5 | `Path.write_text()` on the cache truncates under concurrent writers | `_atomic_write` (tmp + `os.replace`) and a cache lock | `TestCache` |
| 6 | "It felt slow" is not data | Counters, throttle rate, p50/p95, breaker state via `ana_health` | `TestObservability` |
| 7 | Unit fixes unproven end to end | Fake ANA edge that 403s on bursts | `TestEndToEnd` |
| 8 | Mock and reality disagree | One real read-only call, opt-in | `TestLiveSmoke` |

## Set 1 — pacing

`_Pacer._granted()` holds a lock, compares the clock to `_next_at`, and either
grants the slot (setting `_next_at = now + gap + jitter`) or returns the
remaining delay. The sleep happens *outside* the lock, and the loop re-checks on
wake.

Two details matter:

- **Grant-on-demand, not pre-reservation.** Pre-reserving slots far ahead means
  a late wake-up (sleep overshoot) silently compresses the next gap, and several
  callers can believe they own the same instant. Granting only when the clock
  has actually reached the slot self-corrects.
- **Jitter is added to the slot, never to the sleep.** Adding jitter to the
  sleep can make a caller fire *before* its slot.

Default gap is `0.8 s` (`ANA_MIN_GAP`), plus up to 25% jitter: roughly 53–75
requests/minute per machine, not per process.

## Set 2 — one budget per machine

With `flock` available (Linux, macOS), `_try_shared()` reads and writes
`~/.local/share/ana-mcp/cache/rate.json` while holding an exclusive lock on
`rate.json.lock`. Three opencode windows, a CLI run and a cron job therefore
draw from one budget. On platforms without `fcntl` it degrades to
process-local pacing.

This is intentionally a local file, not a network service. If this server is
ever hosted for several users, do not scale the file trick: talk to ANA about an
approved channel instead of turning an unofficial endpoint into a shared
dependency.

## Set 3 — connections and in-flight cap

`_client()` creates one `httpx.Client` per process with
`max_connections == ANA_MAX_INFLIGHT`, so keep-alive is reused instead of paying
a TLS handshake per request. `_INFLIGHT` (a `BoundedSemaphore`) caps concurrent
requests; pacing is outside it so waiting callers do not hold connection slots.

## Set 4 — retries and the breaker

- `403/429/500/502/503/504` are treated as "slow down", other `4xx` as real
  rejections (surfaced immediately).
- Backoff is equal-jitter exponential, capped at 20 s. `Retry-After` (seconds or
  HTTP-date) is honoured, clamped to `ANA_MAX_RETRY_AFTER` (30 s).
- `_Breaker` opens after `ANA_BREAKER_THRESHOLD` consecutive throttles (6),
  fails fast with a `retry_after` hint, then allows exactly one half-open
  probe after the cooldown (`ANA_BREAKER_COOLDOWN`, 60 s, doubling to 8x).
  Success closes it; another throttle re-opens with the longer cooldown.

`Throttled` carries `retry_after`, so a tool can tell the user "try again in
42 s" instead of a generic failure.

## Set 5 — cache integrity

`_atomic_write()` writes a sibling temp file, `fsync`s, then `os.replace()`s it,
so readers either see the old file or the new one. Cache read-modify-write paths
hold `_CACHE_LOCK`. A read-only cache directory no longer prevents startup.

## Set 6 — observability

`ana_health()` returns, without network access:

```json
{
  "credentials_configured": true,
  "pacing": {"min_gap_s": 0.8, "requests_per_min": 75.0,
              "max_inflight": 3, "cross_process": true, "shared_state": "..."},
  "breaker": {"state": "closed", "consecutive_throttles": 0,
               "opens": 0, "retry_after_s": 0.0},
  "metrics": {"requests": 12, "ok": 12, "throttled": 0, "errors": 0,
               "retries": 0, "fast_fails": 0, "throttle_rate": 0.0,
               "latency_ms": {"p50": 412.0, "p95": 880.0, "max": 910.0,
                               "samples": 12}, "uptime_s": 61.2}
}
```

Use it after a burst of errors: `breaker.state == "open"` with a non-zero
`retry_after_s` means wait, do not retry harder.

## Set 7 — the fake ANA edge

`tests/mocks/ana_stub.py` is a real `ThreadingHTTPServer` that returns 403 when
two requests arrive closer than `min_gap`, records peak in-flight and the
smallest observed gap, and can inject 500s or `Retry-After`. It is the
difference between "the limiter looks right" and "the limiter survived eight
threads talking HTTP".

## Evaluators that can fail

Two tests exist to keep the suite honest:

- `test_old_race_is_actually_detectable` reimplements the naive
  check-sleep-write limiter and asserts it *does* burst. If it stops bursting,
  Set 1's environment is too slow to measure and the real test is meaningless.
- `test_unpaced_burst_does_trip_the_fake_waf` runs the client with pacing
  disabled and asserts the stub reports violations. If the stub goes blind, Set 7
  is a rubber stamp.

## Running the sets

```bash
./scripts/eval.sh            # sets 0-7, no network
./scripts/eval.sh --live     # additionally one real ANA location lookup
```

The live set needs `ANA_AUTH_TOKEN`, `ANA_KEY`, `ANA_SECRET` in the environment.

## Ramping against the real edge

Offline sets prove the client behaves; only a real ramp proves the WAF agrees.

```bash
ANA_LIVE=1 ./scripts/loadtest.py                        # 1, 3, 5 callers, 20s each
ANA_LIVE=1 ./scripts/loadtest.py --levels 1,2,3 --duration 15 --json /tmp/ana-ramp.json
```

The harness uses the server's own pacer and breaker, calls the read-only
`LocationAPI` (it cannot create or price a booking), and aborts the ramp when a
level's throttle rate exceeds `--max-throttle` (default 20%) or the breaker
opens. Run it in this order:

1. `--levels 1 --duration 30`: baseline latency and zero throttles.
2. `--levels 3 --duration 30`: the shared pacer should keep the *aggregate*
   arrival rate unchanged; throughput should not triple.
3. `--levels 5 --duration 30`: expect the pacer to queue, not the edge to 403.
4. Two processes at once (`scripts/loadtest.py` in two terminals): the aggregate
   rate must still respect one gap. This is the only way to prove Set 2 live.
5. A 30-minute soak at the target rate; watch `ana_health` throttle rate.

Stop the ramp if `throttle_rate` climbs or `breaker.opens` increments. A 403
rate that grows with concurrency means the pacing budget is wrong for the
current edge policy, not that the retry logic needs to be more aggressive.

## Environment knobs

| Variable | Default | Meaning |
|----------|---------|---------|
| `ANA_MIN_GAP` | `0.8` | Minimum seconds between requests, machine-wide |
| `ANA_MAX_INFLIGHT` | `3` | Concurrent requests per process |
| `ANA_RETRY_ATTEMPTS` | `5` | Attempts per request before giving up |
| `ANA_BREAKER_THRESHOLD` | `6` | Consecutive throttles that open the breaker |
| `ANA_BREAKER_COOLDOWN` | `60` | Base cooldown in seconds (doubles to 8x) |
| `ANA_MAX_RETRY_AFTER` | `30` | Cap when honouring `Retry-After` |
| `ANA_RATE_STATE` | `~/.local/share/ana-mcp/cache/rate.json` | Shared pacer state |
| `ANA_MCP_CACHE` | `~/.local/share/ana-mcp/cache` | Cache directory |
