#!/usr/bin/env python3
"""
Ramp concurrency against the real ANA edge and report what it does to us.

This is the last evaluator: the offline sets prove the limiter and breaker
behave, this proves they behave against the actual WAF. It is deliberately
conservative -- ramp 1 -> 3 -> 5 concurrent callers in short windows, abort on
a sustained 403 rate, and never run more than `--max-inflight` at once.

    ANA_LIVE=1 python3 scripts/loadtest.py
    ANA_LIVE=1 python3 scripts/loadtest.py --levels 1,2,3 --duration 20
    python3 scripts/loadtest.py --levels 1 --duration 5 --dry-run

Exit codes: 0 = every level stayed under the throttle budget, 2 = aborted.

Safety notes:
  * ANA quotes JPY and this only calls the read-only LocationAPI, so a test
    run cannot create or price a booking.
  * The pacer and breaker are the ones in mcp/server.py, so the numbers are
    the real client's numbers, not a separate benchmark client's.
  * Repeated runs from one IP still add load. Keep durations short.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import random
import statistics
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "mcp" / "server.py"
VENV_PY = ROOT / "mcp" / ".venv" / "bin" / "python"

if VENV_PY.exists() and os.environ.get("_ANA_REEXEC") != "1":
    try:
        import httpx  # noqa: F401
    except ImportError:
        # Re-exec inside the project venv so `./scripts/loadtest.py` just works.
        os.environ["_ANA_REEXEC"] = "1"
        os.execv(str(VENV_PY), [str(VENV_PY), __file__, *sys.argv[1:]])

CITIES = ["Tokyo", "Osaka", "Sapporo", "Fukuoka", "Naha", "Nagoya",
          "Sendai", "Hiroshima", "Kobe", "Kyoto"]


def load_server():
    spec = importlib.util.spec_from_file_location("ana_server_load", SERVER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(q * len(ordered)))], 1)


def run_level(srv, concurrency: int, duration: float) -> dict:
    results: list[dict] = []
    lock = threading.Lock()
    stop = time.monotonic() + duration

    def worker(index: int) -> None:
        n = 0
        while time.monotonic() < stop:
            query = random.choice(CITIES) + f" {n % 7}"
            started = time.monotonic()
            outcome = "ok"
            retry_after = 0.0
            detail = ""
            try:
                srv._request(
                    "GET", f"{srv.LOCATION}/locations",
                    params={
                        "searchString": query,
                        "limit": 3,
                        "searchableOnly": "true",
                        "productTypes": "FLIGHT",
                    },
                    attempts=2,
                )
            except srv.Throttled as exc:
                outcome = "throttled"
                retry_after = exc.retry_after
                detail = str(exc)[:120]
            except Exception as exc:  # noqa: BLE001
                outcome = "error"
                detail = str(exc)[:120]
            with lock:
                results.append({
                    "outcome": outcome,
                    "ms": (time.monotonic() - started) * 1000,
                    "retry_after": retry_after,
                    "detail": detail,
                })
            n += 1
            if outcome != "ok":
                # Back off the whole level a little; the breaker also opens.
                time.sleep(min(2.0, 0.25 * (2 ** min(n - 1, 3))))

    threads = [threading.Thread(target=worker, args=(i,), daemon=True)
               for i in range(concurrency)]
    started = time.monotonic()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=duration + 90)
    elapsed = time.monotonic() - started

    ok = [r for r in results if r["outcome"] == "ok"]
    throttled = [r for r in results if r["outcome"] == "throttled"]
    errors = [r for r in results if r["outcome"] == "error"]
    latencies = [r["ms"] for r in ok]
    return {
        "concurrency": concurrency,
        "seconds": round(elapsed, 1),
        "requests": len(results),
        "ok": len(ok),
        "throttled": len(throttled),
        "errors": len(errors),
        "throttle_rate": round(len(throttled) / len(results), 3) if results else 0.0,
        "throughput_per_s": round(len(ok) / elapsed, 2) if elapsed else 0.0,
        "latency_ms": {
            "p50": pct(latencies, 0.50),
            "p95": pct(latencies, 0.95),
            "max": round(max(latencies), 1) if latencies else None,
        },
        "retry_after": sorted({round(r["retry_after"], 1) for r in throttled}),
        "first_error": (throttled or errors or [{}])[0].get("detail") or "",
        "breaker": srv._BREAKER.state(),
        "metrics": srv._METRICS.snapshot(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--levels", default="1,3,5",
                        help="comma-separated concurrency levels (default 1,3,5)")
    parser.add_argument("--duration", type=float, default=20.0,
                        help="seconds per level (default 20)")
    parser.add_argument("--max-throttle", type=float, default=0.2,
                        help="abort if a level's throttle rate exceeds this")
    parser.add_argument("--json", default="",
                        help="write the full report to this path")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the plan and exit without calling ANA")
    args = parser.parse_args(argv)

    levels = [int(x) for x in args.levels.split(",") if x.strip()]
    if args.dry_run:
        print(json.dumps({
            "levels": levels,
            "duration_s": args.duration,
            "max_throttle": args.max_throttle,
            "min_gap_s": float(os.environ.get("ANA_MIN_GAP", "0.8")),
            "max_inflight": int(os.environ.get("ANA_MAX_INFLIGHT", "3")),
        }, indent=2))
        return 0

    if os.environ.get("ANA_LIVE") != "1":
        print("refusing to hit ANA without ANA_LIVE=1", file=sys.stderr)
        return 2

    srv = load_server()
    if not (srv.AUTH_TOKEN and srv.ANA_KEY and srv.ANA_SECRET):
        print("ANA_AUTH_TOKEN / ANA_KEY / ANA_SECRET must be set", file=sys.stderr)
        return 2

    report: list[dict] = []
    aborted = False
    for level in levels:
        print(f"==> {level} concurrent caller(s) for {args.duration}s", flush=True)
        row = run_level(srv, level, args.duration)
        report.append(row)
        print(json.dumps(row, indent=2), flush=True)
        if row["throttle_rate"] > args.max_throttle or row["breaker"]["state"] == "open":
            print(f"!! aborting ramp: throttle rate {row['throttle_rate']:.0%} "
                  f"exceeds {args.max_throttle:.0%} or breaker opened", flush=True)
            aborted = True
            break
        # Let the edge settle between levels.
        time.sleep(max(2.0, srv._MIN_GAP * 3))

    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=2))
        print(f"==> report written to {args.json}")

    return 2 if aborted else 0


if __name__ == "__main__":
    raise SystemExit(main())
