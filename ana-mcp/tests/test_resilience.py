#!/usr/bin/env python3
"""
Resilience evaluators for the ANA MCP server.

One test class per architecture "set" (see docs/RESILIENCE.md). Every test is
offline: pacing, the circuit breaker, the in-flight cap, cache atomicity and
metrics are exercised directly, and end-to-end behaviour is measured against
`tests/mocks/ana_stub.py`, a fake ANA edge that 403s on bursts exactly like
the real WAF.

Run:

    python3 tests/test_resilience.py            # all sets, no network
    ANA_LIVE=1 python3 tests/test_resilience.py # adds one real ANA call
"""

from __future__ import annotations

import importlib.util
import json
import logging
import os
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "mcp" / "server.py"
sys.path.insert(0, str(ROOT / "tests"))

from mocks.ana_stub import AnaStub  # noqa: E402

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

_VENV_PY = ROOT / "mcp" / ".venv" / "bin" / "python"
if _VENV_PY.exists() and os.environ.get("_ANA_REEXEC") != "1":
    try:
        import httpx  # noqa: F401
    except ImportError:
        os.environ["_ANA_REEXEC"] = "1"
        os.execv(str(_VENV_PY), [str(_VENV_PY), __file__, *sys.argv[1:]])

TMP = Path(tempfile.mkdtemp(prefix="ana-mcp-eval-"))
CREDS = {
    "ANA_AUTH_TOKEN": "eval-token",
    "ANA_KEY": "eval-key",
    "ANA_SECRET": "eval-secret",
}


def load_server(**env) -> object:
    """Import a fresh copy of server.py so env-driven config is honoured."""
    merged = {k: v for k, v in os.environ.items() if k.startswith("ANA_")}
    merged.update({k: str(v) for k, v in CREDS.items()})
    merged["ANA_MCP_CACHE"] = env.pop("ANA_MCP_CACHE", str(TMP / "cache"))
    merged["ANA_RATE_STATE"] = env.pop("ANA_RATE_STATE", str(TMP / "rate.json"))
    merged.update({k: str(v) for k, v in env.items()})
    for key, value in merged.items():
        os.environ[key] = value
    name = f"ana_server_{uuid.uuid4().hex}"
    spec = importlib.util.spec_from_file_location(name, SERVER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeResponse:
    def __init__(self, status: int = 200, body: bytes = b'{"ok": true}',
                 headers: dict | None = None):
        self.status_code = status
        self.content = body
        self.headers = headers or {}
        self.text = body.decode(errors="replace")

    def json(self):
        return json.loads(self.content)


class FakeClient:
    """Stands in for httpx.Client; records concurrency and latency."""

    def __init__(self, responses=None, delay: float = 0.0):
        self.responses = list(responses or [])
        self.delay = delay
        self.calls = 0
        self.active = 0
        self.peak = 0
        self.closed = False
        self._lock = threading.Lock()
        self.stamps: list[float] = []

    def request(self, *args, **kwargs):
        with self._lock:
            self.calls += 1
            self.active += 1
            self.peak = max(self.peak, self.active)
            self.stamps.append(time.time())
        try:
            if self.delay:
                time.sleep(self.delay)
            with self._lock:
                if self.responses:
                    return self.responses.pop(0)
                return FakeResponse()
        finally:
            with self._lock:
                self.active -= 1

    def close(self):
        self.closed = True


# --------------------------------------------------------------------------
# Set 1 -- in-process pacing
# --------------------------------------------------------------------------


class TestPacing(unittest.TestCase):
    def test_concurrent_callers_queue_instead_of_bursting(self):
        srv = load_server()
        gap = 0.05
        pacer = srv._Pacer(gap, path=TMP / "rate_threads.json")
        pacer.path.unlink(missing_ok=True)

        stamps: list[float] = []
        lock = threading.Lock()

        def worker():
            pacer.wait()
            with lock:
                stamps.append(time.time())

        threads = [threading.Thread(target=worker) for _ in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        self.assertEqual(len(stamps), 12, "every caller must be served")
        stamps.sort()
        gaps = [b - a for a, b in zip(stamps, stamps[1:])]
        self.assertGreaterEqual(min(gaps), gap * 0.9,
                               f"two requests collided: {min(gaps):.4f}s < {gap}s")
        span = stamps[-1] - stamps[0]
        self.assertGreaterEqual(span, gap * 11 * 0.9,
                               "total span proves calls were serialised")

    def test_old_race_is_actually_detectable(self):
        """Meta-evaluator: a naive check-sleep-write limiter must fail Set 1."""
        gap = 0.05
        last = 0.0
        lock = threading.Lock()
        stamps: list[float] = []

        def naive():
            nonlocal last
            elapsed = time.monotonic() - last
            if elapsed < gap:
                time.sleep(gap - elapsed)
            last = time.monotonic()
            with lock:
                stamps.append(time.time())

        threads = [threading.Thread(target=naive) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        stamps.sort()
        gaps = [b - a for a, b in zip(stamps, stamps[1:])]
        self.assertLess(min(gaps), gap * 0.5,
                        "the fixture is broken: it cannot reproduce the burst")


# --------------------------------------------------------------------------
# Set 2 -- cross-process pacing
# --------------------------------------------------------------------------

_RESERVE_SNIPPET = textwrap.dedent(
    """
    import importlib.util, json, sys, time
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("srv_proc", sys.argv[1])
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    pacer = mod._Pacer(float(sys.argv[3]), path=Path(sys.argv[2]))
    barrier = float(sys.argv[4])
    time.sleep(max(0.0, barrier - time.time()))
    out = []
    for _ in range(int(sys.argv[5])):
        pacer.wait()
        out.append(time.time())
    print(json.dumps(out))
    """
)


_CLI_RESERVE_SNIPPET = textwrap.dedent(
    """
    import importlib.util, json, sys, time
    spec = importlib.util.spec_from_file_location("ana_cli", sys.argv[1])
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    barrier = float(sys.argv[3])
    time.sleep(max(0.0, barrier - time.time()))
    out = []
    for _ in range(int(sys.argv[4])):
        mod._pace()
        out.append(time.time())
    print(json.dumps(out))
    """
)


class TestCrossProcess(unittest.TestCase):
    def test_two_processes_share_one_budget(self):
        gap = 0.06
        rate_file = TMP / "rate_procs.json"
        rate_file.unlink(missing_ok=True)
        barrier = time.time() + 1.5
        script = ["-c", _RESERVE_SNIPPET, str(SERVER), str(rate_file), str(gap),
                  str(barrier), "5"]

        # Both processes are started first so their reservations interleave.
        procs = [
            subprocess.Popen([sys.executable, *script], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
            for _ in range(2)
        ]
        stamps: list[float] = []
        for proc in procs:
            out, err = proc.communicate(timeout=30)
            self.assertEqual(proc.returncode, 0, err)
            stamps.extend(json.loads(out))

        self.assertEqual(len(stamps), 10)
        stamps.sort()
        gaps = [b - a for a, b in zip(stamps, stamps[1:])]
        self.assertGreaterEqual(min(gaps), gap * 0.9,
                                f"processes overlapped: {min(gaps):.4f}s")

    def test_cli_and_server_share_the_same_budget(self):
        gap = 0.06
        rate_file = TMP / "rate_cli.json"
        rate_file.unlink(missing_ok=True)
        barrier = time.time() + 1.5
        env = dict(os.environ)
        env["ANA_RATE_STATE"] = str(rate_file)
        env["ANA_MIN_GAP"] = str(gap)
        env["ANA_MCP_CACHE"] = str(TMP / "cache_cli")

        server_proc = subprocess.Popen(
            [sys.executable, "-c", _RESERVE_SNIPPET, str(SERVER), str(rate_file),
             str(gap), str(barrier), "5"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
        )
        cli_proc = subprocess.Popen(
            [sys.executable, "-c", _CLI_RESERVE_SNIPPET, str(ROOT / "cli" / "ana.py"),
             str(rate_file), str(barrier), "5"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
        )

        stamps: list[float] = []
        for proc in (server_proc, cli_proc):
            out, err = proc.communicate(timeout=30)
            self.assertEqual(proc.returncode, 0, err)
            stamps.extend(json.loads(out))

        self.assertEqual(len(stamps), 10)
        stamps.sort()
        gaps = [b - a for a, b in zip(stamps, stamps[1:])]
        self.assertGreaterEqual(min(gaps), gap * 0.9,
                                f"CLI bypassed the shared budget: {min(gaps):.4f}s")


# --------------------------------------------------------------------------
# Set 3 -- in-flight cap and shared client
# --------------------------------------------------------------------------


class TestConcurrencyCap(unittest.TestCase):
    def test_shared_client_and_bounded_concurrency(self):
        srv = load_server()
        fake = FakeClient(delay=0.03)
        srv._client_obj = fake
        srv._PACER = srv._Pacer(0.0, path=None)
        srv._INFLIGHT = threading.BoundedSemaphore(3)

        results: list[object] = []
        lock = threading.Lock()

        def worker():
            try:
                out = srv._request("GET", "http://stub.invalid/x")
            except Exception as exc:  # pragma: no cover - surfaced below
                out = exc
            with lock:
                results.append(out)

        threads = [threading.Thread(target=worker) for _ in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15)

        self.assertEqual(len(results), 12)
        self.assertTrue(all(not isinstance(r, Exception) for r in results),
                        f"unexpected errors: {[r for r in results if isinstance(r, Exception)]}")
        self.assertLessEqual(fake.peak, 3, f"in-flight cap breached: peak={fake.peak}")
        self.assertGreaterEqual(fake.calls, 12)
        self.assertIs(srv._client(), fake, "client must be reused, not rebuilt")
        self.assertFalse(fake.closed, "shared client was closed mid-flight")


# --------------------------------------------------------------------------
# Set 4 -- retries, Retry-After and the circuit breaker
# --------------------------------------------------------------------------


class TestBreaker(unittest.TestCase):
    def test_opens_then_half_opens_then_closes(self):
        srv = load_server()
        breaker = srv._Breaker(threshold=3, cooldown=0.2)
        for _ in range(3):
            breaker.throttle()
        state = breaker.state()
        self.assertEqual(state["state"], "open")
        with self.assertRaises(srv.Throttled) as ctx:
            breaker.check()
        self.assertGreater(ctx.exception.retry_after, 0)

        time.sleep(0.25)
        breaker.check()  # the single half-open probe
        with self.assertRaises(srv.Throttled):
            breaker.check()  # second probe is refused
        breaker.success()
        self.assertEqual(breaker.state()["state"], "closed")

    def test_retry_after_header_is_honoured(self):
        srv = load_server()
        srv._PACER = srv._Pacer(0.0, path=None)
        srv._BREAKER.reset()
        srv._client_obj = FakeClient([
            FakeResponse(429, b"{}", {"Retry-After": "0.2"}),
            FakeResponse(200, b'{"ok": true}'),
        ])
        started = time.monotonic()
        out = srv._request("GET", "http://stub.invalid/x", attempts=2)
        elapsed = time.monotonic() - started
        self.assertEqual(out, {"ok": True})
        self.assertGreaterEqual(elapsed, 0.18, "Retry-After was ignored")

    def test_exhausted_throttles_raise_throttled_with_hint(self):
        srv = load_server()
        srv._PACER = srv._Pacer(0.0, path=None)
        srv._BREAKER.reset()
        srv._client_obj = FakeClient([FakeResponse(403, b'{"error":"waf"}')])
        with self.assertRaises(srv.Throttled) as ctx:
            srv._request("GET", "http://stub.invalid/x", attempts=1)
        self.assertGreater(ctx.exception.retry_after, 0)

    def test_open_breaker_fails_fast_without_calling_ana(self):
        srv = load_server()
        srv._PACER = srv._Pacer(0.0, path=None)
        fake = FakeClient()
        srv._client_obj = fake
        for _ in range(srv._BREAKER.threshold):
            srv._BREAKER.throttle()
        before = fake.calls
        with self.assertRaises(srv.Throttled):
            srv._request("GET", "http://stub.invalid/x")
        self.assertEqual(fake.calls, before, "breaker must not touch the network")
        self.assertGreaterEqual(srv._METRICS.snapshot()["fast_fails"], 1)


# --------------------------------------------------------------------------
# Set 5 -- cache integrity
# --------------------------------------------------------------------------


class TestCache(unittest.TestCase):
    def test_atomic_writes_never_expose_partial_json(self):
        srv = load_server()
        target = TMP / "concurrent.json"
        errors: list[Exception] = []
        stop = threading.Event()

        def reader():
            while not stop.is_set():
                if target.exists():
                    try:
                        json.loads(target.read_text())
                    except Exception as exc:  # noqa: BLE001
                        errors.append(exc)
                        return

        def writer(index: int):
            for n in range(25):
                srv._atomic_write(target, json.dumps({"writer": index, "n": n}))

        readers = [threading.Thread(target=reader) for _ in range(3)]
        writers = [threading.Thread(target=writer, args=(i,)) for i in range(6)]
        for t in readers + writers:
            t.start()
        for t in writers:
            t.join(timeout=20)
        stop.set()
        for t in readers:
            t.join(timeout=5)

        self.assertFalse(errors, f"reader saw a torn file: {errors[:1]}")
        self.assertIsInstance(json.loads(target.read_text()), dict)
        leftovers = list(target.parent.glob(f".{target.name}.*.tmp"))
        self.assertFalse(leftovers, f"temp files leaked: {leftovers}")

    def test_location_cache_survives_concurrent_saves(self):
        srv = load_server(ANA_MCP_CACHE=str(TMP / "cache_conc"))
        errors: list[Exception] = []

        def writer(index: int):
            try:
                for n in range(15):
                    with srv._CACHE_LOCK:
                        srv._lcache[f"k{index}-{n}"] = [{"n": n}]
                        srv._save_location_cache(dict(srv._lcache))
                    json.loads(srv.LOCATION_CACHE.read_text())
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=writer, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=20)

        self.assertFalse(errors, f"cache write failed: {errors[:1]}")
        data = json.loads(srv.LOCATION_CACHE.read_text())
        self.assertEqual(len(data), 90)


# --------------------------------------------------------------------------
# Set 6 -- observability
# --------------------------------------------------------------------------


class TestObservability(unittest.TestCase):
    def test_metrics_and_health_report(self):
        srv = load_server()
        srv._PACER = srv._Pacer(0.0, path=None)
        srv._BREAKER.reset()
        srv._client_obj = FakeClient([
            FakeResponse(200, b'{"ok": true}'),
            FakeResponse(403, b'{}'),
            FakeResponse(200, b'{"ok": true}'),
        ])
        srv._request("GET", "http://stub.invalid/a", attempts=1)
        with self.assertRaises(srv.Throttled):
            srv._request("GET", "http://stub.invalid/b", attempts=1)
        srv._BREAKER.reset()
        srv._request("GET", "http://stub.invalid/c", attempts=1)

        snap = srv._METRICS.snapshot()
        self.assertEqual(snap["requests"], 3)
        self.assertEqual(snap["ok"], 2)
        self.assertEqual(snap["throttled"], 1)
        self.assertIsNotNone(snap["latency_ms"]["p95"])
        self.assertAlmostEqual(snap["throttle_rate"], 1 / 3, places=3)

        health = srv.ana_health()
        self.assertTrue(health["credentials_configured"])
        self.assertEqual(health["breaker"]["state"], "closed")
        self.assertIn("pacing", health)
        self.assertEqual(health["pacing"]["max_inflight"], srv._MAX_INFLIGHT)


# --------------------------------------------------------------------------
# Set 7 -- end-to-end against a throttling fake ANA
# --------------------------------------------------------------------------


class TestEndToEnd(unittest.TestCase):
    def test_paced_client_never_trips_the_fake_waf(self):
        srv = load_server()
        gap = 0.1
        with AnaStub(min_gap=0.05) as stub:
            rate_file = TMP / "rate_e2e.json"
            rate_file.unlink(missing_ok=True)
            pacer = srv._Pacer(gap, path=rate_file)
            srv._PACER = pacer
            srv._BREAKER.reset()
            srv._client_obj = None

            # Record the client-side grant times: transport jitter is real, but
            # the limiter itself must be strict regardless of what the network does.
            grants: list[float] = []
            grant_lock = threading.Lock()
            inner = pacer.wait

            def timed_wait():
                inner()
                with grant_lock:
                    grants.append(time.time())

            pacer.wait = timed_wait

            errors: list[Exception] = []

            def worker():
                try:
                    srv._request("GET", f"{stub.url}/t/ana.co.jp/LocationAPI/locations")
                except Exception as exc:  # noqa: BLE001
                    errors.append(exc)

            threads = [threading.Thread(target=worker) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=30)

            stats = stub.stats()
            self.assertFalse(errors, f"{len(errors)} calls failed: {errors[:1]}")
            self.assertEqual(stats["violations"], 0, f"WAF tripped: {stats}")
            self.assertEqual(stats["total"], 8, f"unexpected retries: {stats}")
            self.assertEqual(stats["served"], 8)
            self.assertGreaterEqual(stats["min_observed_gap"], stub.min_gap * 1.2, stats)
            self.assertEqual(stats["peak_inflight"], 1, stats)

            grants.sort()
            grant_gaps = [b - a for a, b in zip(grants, grants[1:])]
            self.assertEqual(len(grants), 8)
            self.assertGreaterEqual(min(grant_gaps), gap * 0.9,
                                    f"limiter granted a burst: {min(grant_gaps):.4f}s")

    def test_unpaced_burst_does_trip_the_fake_waf(self):
        """Meta-evaluator: proves the stub is not a rubber stamp."""
        srv = load_server()
        with AnaStub(min_gap=0.05) as stub:
            srv._PACER = srv._Pacer(0.0, path=None)
            srv._BREAKER.reset()
            srv._client_obj = None

            def worker():
                try:
                    srv._request("GET", f"{stub.url}/x", attempts=1)
                except Exception:  # noqa: BLE001
                    pass

            threads = [threading.Thread(target=worker) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=30)

            stats = stub.stats()
            self.assertGreater(stats["violations"], 0,
                               "stub failed to detect a burst -- evaluator is blind")
            self.assertGreater(stats["max_consecutive_throttles"], 0)


# --------------------------------------------------------------------------
# Set 8 -- live smoke (opt-in)
# --------------------------------------------------------------------------


@unittest.skipUnless(os.environ.get("ANA_LIVE") == "1", "set ANA_LIVE=1 to hit ANA")
class TestLiveSmoke(unittest.TestCase):
    def test_one_real_location_lookup(self):
        srv = load_server()
        out = srv.lookup_locations("Tokyo", limit=3)
        self.assertTrue(out, "ANA returned no locations")
        self.assertTrue(any(loc.get("iataCode") == "TYO" for loc in out), out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
