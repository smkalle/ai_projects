#!/usr/bin/env python3
"""
A fake ANA edge, for offline load and throttle tests.

It enforces the rule the real WAF enforces: requests that arrive closer
together than `min_gap` seconds earn HTTP 403. That makes it a real evaluator
rather than a rubber stamp -- with the un-locked limiter this server used to
have, concurrent callers land inside the window and the stub records
violations immediately.

Usage:

    with AnaStub(min_gap=0.05) as stub:
        ...  # point the client at stub.url
        print(stub.stats())

`stats()` reports total requests, throttle violations, consecutive 403s, peak
in-flight requests and the largest burst seen in any one-second window.
"""

from __future__ import annotations

import json
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _dispatch(self) -> None:
        stub: AnaStub = self.server.stub  # type: ignore[attr-defined]
        stamp = time.time()
        status, body, headers = stub.handle(self.path, stamp)
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        for key, value in headers.items():
            self.send_header(key, str(value))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = _dispatch
    do_POST = _dispatch
    do_PUT = _dispatch

    def log_message(self, *args):  # keep test output clean
        pass


class AnaStub:
    def __init__(
        self,
        min_gap: float = 0.05,
        latency: float = 0.0,
        fail_first: int = 0,
        retry_after: float | None = None,
        throttle_status: int = 403,
        jitter: bool = False,
    ):
        self.min_gap = min_gap
        self.latency = latency
        self.fail_first = fail_first
        self.retry_after = retry_after
        self.throttle_status = throttle_status
        self.jitter = jitter

        self._lock = threading.Lock()
        self._last = 0.0
        self._recent: deque[float] = deque(maxlen=4096)
        self._failures_left = fail_first
        self.total = 0
        self.violations = 0
        self.min_observed_gap = float("inf")
        self.consecutive_throttles = 0
        self.max_consecutive_throttles = 0
        self.inflight = 0
        self.peak_inflight = 0
        self.max_per_second = 0
        self.served = 0

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._httpd.daemon_threads = True
        self._httpd.stub = self  # type: ignore[attr-defined]
        self._thread: threading.Thread | None = None

    # -- lifecycle -----------------------------------------------------
    @property
    def url(self) -> str:
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}"

    def start(self) -> "AnaStub":
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        if self._thread:
            self._thread.join(timeout=2)

    def __enter__(self) -> "AnaStub":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()

    # -- behaviour -----------------------------------------------------
    def handle(self, path: str, stamp: float) -> tuple[int, object, dict]:
        headers: dict[str, str] = {}
        with self._lock:
            self.total += 1
            self.inflight += 1
            self.peak_inflight = max(self.peak_inflight, self.inflight)
            self._recent.append(stamp)
            while self._recent and stamp - self._recent[0] > 1.0:
                self._recent.popleft()
            self.max_per_second = max(self.max_per_second, len(self._recent))

            too_close = self.min_gap > 0 and (stamp - self._last) < self.min_gap * 0.9
            if self._last:
                self.min_observed_gap = min(self.min_observed_gap, stamp - self._last)
            self._last = stamp

            if too_close:
                self.violations += 1
                status = self.throttle_status
            elif self._failures_left > 0:
                self._failures_left -= 1
                status = 500
            else:
                status = 200

            if status in (403, 429, 503):
                self.consecutive_throttles += 1
                self.max_consecutive_throttles = max(
                    self.max_consecutive_throttles, self.consecutive_throttles
                )
            else:
                self.consecutive_throttles = 0

        try:
            if self.latency:
                time.sleep(self.latency)
            if status == 200:
                return 200, self._body(path), headers
            if self.retry_after is not None:
                headers["Retry-After"] = str(self.retry_after)
            return status, {"error": "throttled" if status in (403, 429) else "upstream"}, headers
        finally:
            with self._lock:
                self.inflight -= 1
                if status == 200:
                    self.served += 1

    @staticmethod
    def _body(path: str) -> dict:
        if path.startswith("/t/ana.co.jp/LocationAPI/locations"):
            return {
                "locations": [
                    {"name": "Tokyo", "iataCode": "TYO", "code": "CitTYO",
                     "type": "CITY", "countryCode": "JP"}
                ]
            }
        if "perBound/resultSets" in path and not path.rstrip("/").endswith("resultSets"):
            return {"id": "rs-1", "totalResults": 1}
        if path.endswith("/resultSets"):
            return {"id": "rs-1", "totalResults": 1}
        return {"ok": True, "path": path}

    # -- reporting -----------------------------------------------------
    def stats(self) -> dict:
        with self._lock:
            return {
                "total": self.total,
                "served": self.served,
                "violations": self.violations,
                "max_consecutive_throttles": self.max_consecutive_throttles,
                "peak_inflight": self.peak_inflight,
                "max_per_second": self.max_per_second,
                "min_observed_gap": (
                    round(self.min_observed_gap, 4)
                    if self.min_observed_gap != float("inf")
                    else None
                ),
                "min_gap_s": self.min_gap,
            }

    def reset(self) -> None:
        with self._lock:
            self.total = 0
            self.served = 0
            self.violations = 0
            self.min_observed_gap = float("inf")
            self.consecutive_throttles = 0
            self.max_consecutive_throttles = 0
            self.peak_inflight = 0
            self.max_per_second = 0
            self._recent.clear()
            self._last = 0.0
