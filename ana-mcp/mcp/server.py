#!/usr/bin/env python3
"""
ANA Booking MCP server.

Wraps ANA's own OpenJaw retail API (the engine behind booking.ana.co.jp) so an
agent can search ANA fares directly. Prices come from ANA's reservation system,
not from an aggregator.

Endpoints recovered from the public booking.ana.co.jp client bundle:
  tRetailAPI  v2.72.0  -> fare shopping, combined (round-trip) pricing, bookings
  LocationAPI v2.14.0  -> IATA / city -> ANA LOCATION_ID resolution

Transport: stdio (FastMCP).
"""

from __future__ import annotations

import atexit
import hashlib
import json
import os
import random
import re
import threading
import time
import datetime as dt
from collections import deque
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Iterable

import httpx
from mcp.server.mcpserver import MCPServer

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

API_BASE = "https://api.oms.ana.co.jp/t/ana.co.jp"
TRETAIL = f"{API_BASE}/tRetailAPI"
LOCATION = f"{API_BASE}/LocationAPI"

# ANA's booking SPA is a public client: its bearer token, `key` and `secret`
# ship inside the JS bundle every visitor downloads. They are not user secrets,
# but they are not a public API contract either, and ANA rotates them. They
# must be supplied at runtime -- no values are bundled with this server.
AUTH_TOKEN = os.environ.get("ANA_AUTH_TOKEN", "").strip()
ANA_KEY = os.environ.get("ANA_KEY", "").strip()
ANA_SECRET = os.environ.get("ANA_SECRET", "").strip()

# Accept-Language is mandatory. en-US returns "Unsupported Locale"; en-AU works.
LOCALE = os.environ.get("ANA_LOCALE", "en-AU")


def _headers() -> dict[str, str]:
    """Build request headers, failing with a clear message if unconfigured."""
    missing = [
        name
        for name, value in (
            ("ANA_AUTH_TOKEN", AUTH_TOKEN),
            ("ANA_KEY", ANA_KEY),
            ("ANA_SECRET", ANA_SECRET),
        )
        if not value
    ]
    if missing:
        raise RuntimeError(
            "Missing ANA credentials: "
            + ", ".join(missing)
            + ". Export them before starting the server (see SECURITY.md) or "
            "copy the current values from booking.ana.co.jp's JS bundle."
        )
    return {
        "Authorization": f"Bearer {AUTH_TOKEN}",
        "Accept-Language": LOCALE,
        "Content-Type": "application/json",
        "key": ANA_KEY,
        "secret": ANA_SECRET,
        "User-Agent": "ana-mcp/1.0 (+booking.ana.co.jp)",
    }

CABINS = ("ECONOMY", "PREMIUM_ECONOMY", "BUSINESS", "FIRST", "ANY")
PASSENGER_TYPES = ("ADT", "CHD", "INF", "BNN")

CACHE_DIR = Path(os.environ.get("ANA_MCP_CACHE", Path.home() / ".local/share/ana-mcp/cache"))
try:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
except OSError:
    # A read-only cache dir must not stop the server from starting; caches
    # simply become no-ops.
    pass
LOCATION_CACHE = CACHE_DIR / "locations.json"

TIMEOUT = httpx.Timeout(50.0, connect=10.0)
# The ANA edge throttles hard: bursts earn HTTP 403. Every request reserves a
# slot `_MIN_GAP` apart, and every ana-mcp process on this machine shares the
# same reservation file so the WAF sees one steady stream, not N.
_MIN_GAP = float(os.environ.get("ANA_MIN_GAP", "0.8"))
_RATE_STATE = Path(os.environ.get("ANA_RATE_STATE", CACHE_DIR / "rate.json"))
_MAX_INFLIGHT = max(1, int(os.environ.get("ANA_MAX_INFLIGHT", "3")))
_RETRY_ATTEMPTS = max(1, int(os.environ.get("ANA_RETRY_ATTEMPTS", "5")))
_BREAKER_THRESHOLD = max(1, int(os.environ.get("ANA_BREAKER_THRESHOLD", "6")))
_BREAKER_COOLDOWN = max(1.0, float(os.environ.get("ANA_BREAKER_COOLDOWN", "60")))
_MAX_RETRY_AFTER = float(os.environ.get("ANA_MAX_RETRY_AFTER", "30"))
# Statuses that mean "slow down", not "your request is wrong".
_THROTTLE_STATUS = (403, 429, 500, 502, 503, 504)

mcp = MCPServer("ana-booking")


# --------------------------------------------------------------------------
# Cache primitives
# --------------------------------------------------------------------------


def _atomic_write(path: Path, text: str) -> None:
    """Replace `path` atomically so concurrent readers never see half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


# --------------------------------------------------------------------------
# HTTP layer: pacing, concurrency, retries, circuit breaker, metrics
# --------------------------------------------------------------------------


class Throttled(RuntimeError):
    """ANA (or the local circuit breaker) refused the request.

    `retry_after` is a hint in seconds so callers can tell the user when to
    try again instead of silently burning their own retry budget.
    """

    def __init__(self, message: str, retry_after: float = 0.0):
        super().__init__(message)
        self.retry_after = max(0.0, float(retry_after))


class _Pacer:
    """Grant one request slot at a time, at least `gap` seconds apart.

    A slot is granted only when the clock has actually reached it, and the next
    slot is measured from the moment of the grant. That matters: pre-reserving
    slots far ahead means a late wake-up (sleep overshoot) silently compresses
    the following gap, and a shared pre-reserved slot table lets several
    callers think they own the same instant. Grant-on-demand self-corrects.

    With `path` set, the slot also lives in a file guarded by an exclusive
    `flock`, so every ana-mcp process on the machine draws from one budget:
    three opencode windows, a CLI run and a cron job cannot add up to a burst.
    """

    def __init__(self, gap: float, path: Path | None = None):
        self.gap = max(0.0, float(gap))
        self.path = path
        self._lock = threading.Lock()
        self._next_at = 0.0
        self._fcntl = None
        if path is not None:
            try:
                import fcntl as _fcntl  # POSIX only

                self._fcntl = _fcntl
            except ImportError:
                self._fcntl = None

    def _granted(self) -> tuple[bool, float, float]:
        """Under the lock: return (granted, delay, now)."""
        if self._fcntl is not None:
            return self._try_shared()
        now = time.time()
        if now >= self._next_at:
            self._next_at = now + self.gap + random.uniform(0, self.gap * 0.25)
            return True, 0.0, now
        return False, self._next_at - now, now

    def _try_shared(self) -> tuple[bool, float, float]:
        lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with open(lock_path, "a+", encoding="utf-8") as handle:
            self._fcntl.flock(handle, self._fcntl.LOCK_EX)
            try:
                now = time.time()
                try:
                    next_at = float(json.loads(self.path.read_text())["next_at"])
                except Exception:
                    next_at = 0.0
                if now < next_at:
                    return False, next_at - now, now
                _atomic_write(
                    self.path,
                    json.dumps({
                        "next_at": now + self.gap + random.uniform(0, self.gap * 0.25),
                        "granted_at": now,
                    }),
                )
                return True, 0.0, now
            finally:
                self._fcntl.flock(handle, self._fcntl.LOCK_UN)

    def reserve(self) -> float:
        """Block until a slot is granted; return the wall-clock grant time."""
        while True:
            with self._lock:
                granted, delay, now = self._granted()
            if granted:
                return now
            # Re-check rather than sleeping the full remaining time: the slot
            # may be re-granted (and pushed later) while we wait.
            time.sleep(min(delay, 0.5))

    def wait(self) -> None:
        self.reserve()


class _Breaker:
    """Stop hammering ANA once it starts refusing us.

    Consecutive throttling responses open the circuit for a cooldown; while it
    is open, calls fail fast with `retry_after` rather than each spending five
    attempts. After the cooldown exactly one probe is allowed through
    (half-open); success closes the circuit, another throttle re-opens it with
    a doubled cooldown, capped at 8x.
    """

    def __init__(self, threshold: int, cooldown: float):
        self.threshold = threshold
        self.base_cooldown = cooldown
        self._lock = threading.Lock()
        self._failures = 0
        self._open_until = 0.0
        self._opens = 0
        self._probe = False

    def check(self) -> None:
        with self._lock:
            if self._open_until == 0.0:
                return
            left = self._open_until - time.monotonic()
            if left > 0:
                raise Throttled("ANA throttled us; circuit open", left)
            if self._probe:
                raise Throttled("circuit half-open; probe already in flight", 1.0)
            self._probe = True

    def success(self) -> None:
        with self._lock:
            self._failures = 0
            self._open_until = 0.0
            self._opens = 0
            self._probe = False

    def throttle(self) -> None:
        with self._lock:
            self._failures += 1
            if not self._probe and self._failures < self.threshold:
                return
            self._opens += 1
            cooldown = min(
                self.base_cooldown * (2 ** (self._opens - 1)),
                self.base_cooldown * 8,
            )
            self._open_until = time.monotonic() + cooldown
            self._probe = False

    def state(self) -> dict:
        with self._lock:
            if self._open_until == 0.0:
                status = "closed"
                left = 0.0
            elif self._open_until > time.monotonic():
                status = "open"
                left = self._open_until - time.monotonic()
            else:
                status = "half-open"
                left = 0.0
            return {
                "state": status,
                "consecutive_throttles": self._failures,
                "opens": self._opens,
                "retry_after_s": round(left, 2),
            }

    def reset(self) -> None:
        with self._lock:
            self._failures = 0
            self._open_until = 0.0
            self._opens = 0
            self._probe = False


class _Metrics:
    """In-process counters plus a rolling latency window."""

    def __init__(self, window: int = 512):
        self._lock = threading.Lock()
        self.requests = 0
        self.ok = 0
        self.throttled = 0
        self.errors = 0
        self.retries = 0
        self.fast_fails = 0
        self._latencies: deque[float] = deque(maxlen=window)
        self.started = time.time()

    def record(self, outcome: str, latency_ms: float) -> None:
        with self._lock:
            self.requests += 1
            self._latencies.append(latency_ms)
            if outcome == "ok":
                self.ok += 1
            elif outcome == "throttled":
                self.throttled += 1
            else:
                self.errors += 1

    def bump(self, field: str) -> None:
        with self._lock:
            setattr(self, field, getattr(self, field) + 1)

    def snapshot(self) -> dict:
        with self._lock:
            lats = sorted(self._latencies)
            n = len(lats)
            p95 = lats[min(n - 1, int(0.95 * n))] if n else None
            return {
                "requests": self.requests,
                "ok": self.ok,
                "throttled": self.throttled,
                "errors": self.errors,
                "retries": self.retries,
                "fast_fails": self.fast_fails,
                "throttle_rate": round(self.throttled / self.requests, 3) if self.requests else 0.0,
                "latency_ms": {
                    "p50": round(lats[n // 2], 1) if n else None,
                    "p95": round(p95, 1) if p95 is not None else None,
                    "max": round(lats[-1], 1) if n else None,
                    "samples": n,
                },
                "uptime_s": round(time.time() - self.started, 1),
            }


_PACER = _Pacer(_MIN_GAP, _RATE_STATE)
_BREAKER = _Breaker(_BREAKER_THRESHOLD, _BREAKER_COOLDOWN)
_METRICS = _Metrics()
_INFLIGHT = threading.BoundedSemaphore(_MAX_INFLIGHT)

_client_lock = threading.Lock()
_client_obj: httpx.Client | None = None


def _client() -> httpx.Client:
    """One keep-alive client per process.

    A fresh TLS handshake per request is slower and looks more bot-like; with
    limits set to the in-flight cap we also stop accidentally opening a new
    connection for every thread.
    """
    global _client_obj
    with _client_lock:
        if _client_obj is None:
            _client_obj = httpx.Client(
                timeout=TIMEOUT,
                follow_redirects=True,
                limits=httpx.Limits(
                    max_connections=_MAX_INFLIGHT,
                    max_keepalive_connections=_MAX_INFLIGHT,
                ),
            )
        return _client_obj


def _close_client() -> None:
    global _client_obj
    with _client_lock:
        if _client_obj is not None:
            try:
                _client_obj.close()
            except Exception:
                pass
            _client_obj = None


atexit.register(_close_client)


def _pace() -> None:
    """Public hook (also used by tests) — reserve and wait for one slot."""
    _PACER.wait()


def _retry_after(resp: httpx.Response | None) -> float:
    """Seconds to wait from `Retry-After`, clamped; 0 when absent/invalid."""
    if resp is None:
        return 0.0
    raw = (resp.headers.get("Retry-After") or "").strip()
    if not raw:
        return 0.0
    value = 0.0
    try:
        value = float(raw)
    except ValueError:
        try:
            when = parsedate_to_datetime(raw)
            value = max(0.0, when.timestamp() - time.time())
        except Exception:
            return 0.0
    return min(max(0.0, value), _MAX_RETRY_AFTER)


def _backoff(attempt: int, resp: httpx.Response | None = None) -> float:
    """Equal-jitter exponential backoff, or the server's Retry-After."""
    hinted = _retry_after(resp)
    if hinted > 0:
        return hinted
    base = min(2.0 ** attempt * 1.5, 20.0)
    return base / 2 + random.uniform(0, base / 2)


def _request(method: str, url: str, *, payload: dict | None = None,
             params: dict | None = None, attempts: int | None = None) -> Any:
    """Call the ANA API through pacing, the in-flight cap and the breaker."""
    attempts = attempts or _RETRY_ATTEMPTS
    headers = _headers()  # fail fast on missing config, before taking a slot
    last: Exception | None = None

    for attempt in range(attempts):
        try:
            _BREAKER.check()
        except Throttled:
            _METRICS.bump("fast_fails")
            raise

        _PACER.wait()
        with _INFLIGHT:
            started = time.monotonic()
            try:
                resp = _client().request(method, url, headers=headers,
                                         json=payload, params=params)
            except httpx.TransportError as exc:
                _METRICS.record("error", (time.monotonic() - started) * 1000)
                last = exc
                if attempt == attempts - 1:
                    break
                _METRICS.bump("retries")
                time.sleep(_backoff(attempt))
                continue

            latency_ms = (time.monotonic() - started) * 1000
            status = resp.status_code

            if status in _THROTTLE_STATUS:
                _METRICS.record("throttled", latency_ms)
                _BREAKER.throttle()
                if attempt == attempts - 1:
                    raise Throttled(
                        f"ANA returned {status} after {attempts} attempts; "
                        "slow down or retry later",
                        _retry_after(resp) or _BREAKER_COOLDOWN,
                    )
                _METRICS.bump("retries")
                time.sleep(_backoff(attempt, resp))
                continue

            if status >= 400:
                # A real API-level rejection: surface it, don't retry forever.
                _METRICS.record("error", latency_ms)
                try:
                    detail = resp.json()
                except Exception:
                    detail = resp.text[:400]
                raise RuntimeError(
                    f"ANA API {status} for {method} {url.split('/t/')[-1]}: "
                    f"{json.dumps(detail)[:400] if isinstance(detail, (dict, list)) else detail}"
                )

            _METRICS.record("ok", latency_ms)
            _BREAKER.success()
            if not resp.content:
                return None
            return resp.json()

    raise RuntimeError(f"ANA API unavailable after {attempts} attempts: {last}")



# --------------------------------------------------------------------------
# Location resolution
# --------------------------------------------------------------------------


_CACHE_LOCK = threading.RLock()


def _load_location_cache() -> dict:
    with _CACHE_LOCK:
        if LOCATION_CACHE.exists():
            try:
                data = json.loads(LOCATION_CACHE.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                return {}
        return {}


def _save_location_cache(cache: dict) -> None:
    try:
        _atomic_write(LOCATION_CACHE, json.dumps(cache, indent=1))
    except Exception:
        pass


_lcache = _load_location_cache()


def lookup_locations(query: str, limit: int = 10) -> list[dict]:
    """Raw LocationAPI search, cached by (query, limit)."""
    key = f"{query.lower()}|{limit}"
    with _CACHE_LOCK:
        if key in _lcache:
            return _lcache[key]
    data = _request(
        "GET", f"{LOCATION}/locations",
        params={
            "searchString": query,
            "limit": limit,
            "searchableOnly": "true",
            "productTypes": "FLIGHT",
        },
    )
    locs = (data or {}).get("locations", []) or []
    slim = [
        {
            "name": l.get("name"),
            "iataCode": l.get("iataCode"),
            "code": l.get("code"),
            "type": l.get("type"),
            "city": (l.get("city") or {}).get("name") if isinstance(l.get("city"), dict) else l.get("city"),
            "country": l.get("countryCode") or (l.get("country") or {}).get("code") if isinstance(l.get("country"), dict) else l.get("countryCode"),
        }
        for l in locs
    ]
    with _CACHE_LOCK:
        _lcache[key] = slim
        _save_location_cache(dict(_lcache))
    return slim


_ANA_CODE_RE = re.compile(r"^(?:Cit|Air|AIR)[A-Za-z0-9_]+$")
IATA_RE = re.compile(r"^[A-Za-z]{3}$")


def resolve_location(value: str) -> dict:
    """
    Turn user input into an ANA location.

    Accepts:
      * an ANA internal code already (e.g. AirIn28Delhi732) -> used verbatim
      * a 3-letter IATA code (DEL, NRT, TYO) -> exact IATA match, city preferred
      * a place name ("New Delhi", "Tokyo Narita") -> best CITY/AIRPORT match
    """
    raw = (value or "").strip()
    if not raw:
        raise ValueError("location is empty")

    if _ANA_CODE_RE.match(raw):
        return {"input": raw, "code": raw, "iataCode": None, "name": raw, "type": "ASSUMED"}

    def pick(cands: list[dict], exact_iata: str | None) -> dict | None:
        if exact_iata:
            hits = [c for c in cands if (c.get("iataCode") or "").upper() == exact_iata]
            if hits:
                # A city entry covers every airport in that city; prefer it.
                cities = [c for c in hits if c.get("type") == "CITY"]
                return (cities or hits)[0]
        for pref in ("CITY", "AIRPORT"):
            hits = [c for c in cands if c.get("type") == pref]
            if hits:
                return hits[0]
        return cands[0] if cands else None

    if IATA_RE.match(raw):
        code = raw.upper()
        cands = lookup_locations(code, limit=30)
        hit = pick(cands, code)
        if hit:
            return {"input": raw, **hit}
        # Some airports are only reachable by full name; fall through to text.
        cands = lookup_locations(code, limit=10)
        hit = pick(cands, None)
        if hit:
            return {"input": raw, **hit}
        raise ValueError(f"ANA could not resolve IATA code {code}")

    cands = lookup_locations(raw, limit=10)
    hit = pick(cands, None)
    if hit:
        return {"input": raw, **hit}
    raise ValueError(f"ANA could not resolve location {raw!r}")


# --------------------------------------------------------------------------
# Fare shopping
# --------------------------------------------------------------------------


def _build_payload(origin_code: str, dest_code: str, bounds: list[dict],
                   cabin: str, pax: dict[str, int]) -> dict:
    return {
        "cabinClass": cabin,
        "currencyCode": "AUD",  # ANA returns JPY regardless; see docs
        "bounds": bounds,
        "passengerCounts": [
            {"passengerType": t, "count": int(pax.get(t, 0))} for t in PASSENGER_TYPES
        ],
    }


def _bound(origin_code: str, dest_code: str, date: str) -> dict:
    return {
        "departureDate": date,
        "origin": {"locationByCode": {"code": origin_code, "context": "LOCATION_ID"}},
        "destination": {"locationByCode": {"code": dest_code, "context": "LOCATION_ID"}},
    }


def _fmt_minutes(hhmm: str | None) -> str | None:
    if not hhmm or ":" not in hhmm:
        return hhmm
    h, m = hhmm.split(":")[:2]
    try:
        total = int(h) * 60 + int(m)
    except ValueError:
        return hhmm
    return f"{total // 60}h{total % 60:02d}m"


def _money(node: dict | None) -> dict | None:
    cash = ((node or {}).get("cash") or {}) if isinstance(node, dict) else {}
    if not cash:
        return None
    return {"amount": cash.get("amount"), "currency": cash.get("currencyCode")}


def _segments(full: dict) -> dict:
    return {s.get("id"): s for s in (full.get("flightSegments") or [])}


def _describe_bound(full: dict, option: dict, segs: dict) -> dict:
    legs = []
    for ref in option.get("boundSegmentIds") or []:
        s = segs.get(ref.get("id"), {})
        dep = s.get("departure") or {}
        arr = s.get("arrival") or {}
        mkt = s.get("marketingAirlineInfo") or {}
        op = s.get("operatingAirlineInfo") or {}
        conn = ref.get("connection") or {}
        legs.append({
            "flight": f"{mkt.get('airlineCode')}{mkt.get('flightNumber')}",
            "operated_by": (f"{op.get('airlineCode')}{op.get('flightNumber') or ''}".strip()
                            or None),
            "from": dep.get("iataCode"),
            "from_terminal": dep.get("terminal"),
            "depart": dep.get("dateTime"),
            "to": arr.get("iataCode"),
            "to_terminal": arr.get("terminal"),
            "arrive": arr.get("dateTime"),
            "duration": _fmt_minutes(s.get("duration")),
            "aircraft": s.get("equipmentType"),
            "layover": _fmt_minutes(conn.get("duration")) if conn else None,
        })
    return {
        "option_id": option.get("id"),
        "depart": (option.get("departure") or {}).get("dateTime"),
        "arrive": (option.get("arrival") or {}).get("dateTime"),
        "duration": _fmt_minutes(option.get("duration")),
        "stops": max(len(legs) - 1, 0),
        "marketing_airlines": [a.get("airlineCode") for a in option.get("marketingAirlines") or []],
        "operating_airlines": [a.get("airlineCode") for a in option.get("operatingAirlines") or []],
        "legs": legs,
    }


def _one_way_fares(full: dict, limit: int, names: dict[str, str] | None = None) -> list[dict]:
    segs = _segments(full)
    names = names or _fare_group_names(full)
    options = {o.get("id"): o for o in (full.get("boundFlightOptions") or [])}
    out = []
    for bp in full.get("boundFlightPriceOptions") or []:
        opt = options.get(bp.get("boundFlightOptionId"), {})
        itin = _describe_bound(full, opt, segs) if opt else {"option_id": bp.get("boundFlightOptionId")}
        fares = []
        for fgo in bp.get("fareGroupOptions") or []:
            if fgo.get("combinable") is False:
                continue
            best = None
            for po in fgo.get("paymentOptions") or []:
                for pr in po.get("priceOptions") or []:
                    ps = pr.get("priceSummary") or {}
                    total = _money(ps.get("total"))
                    if not total:
                        continue
                    prepay = ps.get("prepay") or {}
                    cand = {
                        "fare_code": fgo.get("fareGroupCode"),
                        "fare_name": names.get(fgo.get("fareGroupCode")),
                        "total": total,
                        "base": _money(prepay.get("base")),
                        "taxes": _money(prepay.get("taxesFeesChargesTotal")),
                        "seats_left": min(
                            [f.get("seatsLeft") for f in pr.get("fareInfos") or []
                             if f.get("seatsLeft") is not None] or [None]
                        ),
                        "booking_class": next(
                            (f.get("rbd") for f in pr.get("fareInfos") or [] if f.get("rbd")), None
                        ),
                    }
                    if not best or (cand["total"]["amount"] or 0) < (best["total"]["amount"] or 0):
                        best = cand
            if best:
                fares.append(best)
        fares.sort(key=lambda f: f["total"]["amount"] or 0)
        out.append({"itinerary": itin, "fares": fares})
    out.sort(key=lambda r: (r["fares"][0]["total"]["amount"] if r["fares"] else 1e18))
    return out[:limit]


def _fare_group_names(full: dict) -> dict[str, str]:
    return {f.get("code"): f.get("name") for f in (full.get("fareGroups") or [])}


def _combined_prices(result_set_id: str, bound_option_ids: list[str],
                     fare_group_option_ids: list[str]) -> dict:
    created = _request(
        "POST",
        f"{TRETAIL}/flightFareShopping/perBound/resultSets/{result_set_id}"
        "/combinedSelections/paymentOptions",
        payload={
            "selectedOptionIds": bound_option_ids,
            "fareGroupOptionIds": fare_group_option_ids,
        },
    )
    price_id = (created or {}).get("id")
    if not price_id:
        raise RuntimeError(f"combined selection returned no id: {created}")
    return _request(
        "GET",
        f"{TRETAIL}/flightFareShopping/perBound/resultSets/{result_set_id}"
        f"/combinedSelections/paymentOptions/{price_id}",
    )


def _round_trip_fares(full: dict, limit: int, max_combos: int) -> dict:
    """Retrieve ANA's combined round-trip (through-fare) price options.

    ANA returns every combinable fare construction for the chosen itinerary pair;
    the totals are authoritative even though individual options are not labelled
    with a fare code, so we report the full ladder rather than guess a mapping.
    """
    segs = _segments(full)
    names = _fare_group_names(full)
    options = {o.get("id"): o for o in (full.get("boundFlightOptions") or [])}

    options_by_bound: dict[int, list[dict]] = {}
    for bp in full.get("boundFlightPriceOptions") or []:
        bid = str(bp.get("boundFlightOptionId") or "")
        head = bid.split(".")[0]
        bound_no = int(head) if head.isdigit() else len(options_by_bound) + 1
        codes: dict[str, dict] = {}
        for fgo in bp.get("fareGroupOptions") or []:
            if fgo.get("combinable") is False:
                continue
            lowest = None
            best_price_option = None
            for po in fgo.get("paymentOptions") or []:
                for pr in po.get("priceOptions") or []:
                    t = _money(((pr.get("priceSummary") or {}).get("total")))
                    if t and t.get("amount") is not None:
                        if lowest is None or t["amount"] < lowest:
                            lowest = t["amount"]
                            best_price_option = pr
            if fgo.get("fareGroupCode") and fgo.get("id"):
                seats = None
                if best_price_option:
                    seats = min([f.get("seatsLeft") for f in best_price_option.get("fareInfos") or []
                                 if f.get("seatsLeft") is not None] or [None])
                codes[fgo["fareGroupCode"]] = {
                    "fgo_id": fgo.get("id"),
                    "leg_amount": lowest,
                    "seats_left": seats,
                    "fare_name": names.get(fgo.get("fareGroupCode")),
                }
        if codes:
            options_by_bound.setdefault(bound_no, []).append({
                "option_id": bid, "codes": codes,
                "min_leg": min((c["leg_amount"] or 1e18) for c in codes.values()
                               if c["leg_amount"] is not None) if any(
                                   c["leg_amount"] is not None for c in codes.values()) else 1e18,
            })

    bound_numbers = sorted(options_by_bound)
    if len(bound_numbers) < 2:
        return {"itineraries": [], "combined_options": [],
                "leg_fare_options": [], "note": "no combinable round-trip options"}

    from itertools import product as _product
    per_bound_lists = [sorted(options_by_bound[b], key=lambda o: o["min_leg"])
                       for b in bound_numbers]
    pair = _product(*per_bound_lists).__next__()  # cheapest option on each bound

    # Fare codes bookable on every leg of this pair.
    common = set(pair[0]["codes"])
    for o in pair[1:]:
        common &= set(o["codes"])
    if not common:
        common = {min(pair[0]["codes"],
                       key=lambda c: pair[0]["codes"][c]["leg_amount"] or 1e18)}
    pick = min(common, key=lambda c: pair[0]["codes"][c]["leg_amount"] or 1e18)

    combined_options: list[dict] = []
    note = None
    try:
        priced = _combined_prices(
            full.get("id") or "",
            [o["option_id"] for o in pair],
            [o["codes"][pick]["fgo_id"] for o in pair],
        )
        cfpo = (priced.get("combinedFlightPriceOptions") or [{}])[0]
        for o in cfpo.get("combinedPriceOptions") or []:
            total = _money(o.get("total"))
            if not total or total.get("amount") is None:
                continue
            prepay = o.get("prepay") or {}
            combined_options.append({
                "total": total,
                "base": _money(prepay.get("base")),
                "taxes": _money(prepay.get("taxesFeesChargesTotal")),
                "seats_left": min([f.get("seatsLeft") for f in o.get("fareInfos") or []
                                   if f.get("seatsLeft") is not None] or [None]),
                "booking_classes": [f.get("rbd") for f in o.get("fareInfos") or []],
            })
        # Deduplicate identical totals; keep the richest record.
        dedup: dict[int, dict] = {}
        for o in combined_options:
            amt = o["total"]["amount"]
            if amt not in dedup:
                dedup[amt] = o
        combined_options = sorted(dedup.values(), key=lambda o: o["total"]["amount"])
    except Exception as exc:
        note = f"combined fare lookup failed: {str(exc)[:160]}"

    leg_fare_options = []
    for b in bound_numbers:
        opts = []
        seen: set[tuple] = set()
        for o in options_by_bound[b]:
            for code, meta in o["codes"].items():
                key = (code, meta.get("leg_amount"))
                if key in seen:
                    continue
                seen.add(key)
                opts.append({
                    "fare_code": code,
                    "fare_name": meta.get("fare_name"),
                    "leg_amount": meta.get("leg_amount"),
                    "currency": "JPY",
                    "seats_left": meta.get("seats_left"),
                })
        opts.sort(key=lambda x: x["leg_amount"] or 1e18)
        leg_fare_options.append({"bound": b, "options": opts[:12]})

    itineraries = [_describe_bound(full, options.get(o["option_id"], {}), segs) for o in pair]
    result = {
        "itineraries": itineraries,
        "combined_lowest": combined_options[0] if combined_options else None,
        "combined_options": combined_options[:limit],
        "leg_fare_options": leg_fare_options,
        "note": note or ("Round-trip totals are ANA-combined through fares; the cheapest "
                         "combined option is usually far below the sum of two one-ways."),
    }
    return result




def _fx(targets: Iterable[str]) -> dict:
    """Approximate FX from JPY via open.er-api.com, cached for 6h."""
    targets = [t.upper() for t in targets if t]
    if not targets:
        return {}
    cache_file = CACHE_DIR / "fx.json"
    with _CACHE_LOCK:
        data = None
        if cache_file.exists():
            try:
                cached = json.loads(cache_file.read_text(encoding="utf-8"))
                if time.time() - cached.get("_ts", 0) < 6 * 3600:
                    data = cached
            except Exception:
                data = None
        if data is None:
            try:
                with httpx.Client(timeout=15) as client:
                    r = client.get("https://open.er-api.com/v6/latest/JPY")
                data = r.json()
                data["_ts"] = time.time()
                _atomic_write(cache_file, json.dumps(data))
            except Exception:
                return {}
    rates = data.get("rates") or {}
    return {t: rates.get(t) for t in targets if rates.get(t)}


# --------------------------------------------------------------------------
# Public tools
# --------------------------------------------------------------------------


@mcp.tool()
def ana_health() -> dict:
    """Report local throttling, breaker and request-health state.

    Cheap and offline: useful right after a burst of 403s to see whether the
    circuit breaker is open, what the observed throttle rate was, and how long
    the caller should wait. No credentials, no network.
    """
    return {
        "credentials_configured": bool(AUTH_TOKEN and ANA_KEY and ANA_SECRET),
        "pacing": {
            "min_gap_s": _MIN_GAP,
            "requests_per_min": round(60 / _MIN_GAP, 1) if _MIN_GAP else None,
            "max_inflight": _MAX_INFLIGHT,
            "shared_state": str(_RATE_STATE),
            "cross_process": _PACER._fcntl is not None,
        },
        "breaker": _BREAKER.state(),
        "metrics": _METRICS.snapshot(),
    }


@mcp.tool()
def ana_locations(query: str, limit: int = 10) -> dict:
    """Search ANA's location database to find the LOCATION_ID for a city/airport.

    Use this before ana_search_fares when unsure whether a place maps to a city
    (all airports) or a single airport. 3-letter queries return fuzzy matches, so
    results are annotated with `exact_iata_match`.

    Args:
        query: place name or IATA code, e.g. "Delhi", "NRT", "Tokyo".
        limit: max results (default 10).
    """
    lim = max(1, min(limit, 30))
    locs = lookup_locations(query.strip(), limit=lim)
    q = query.strip().upper()
    for l in locs:
        l["exact_iata_match"] = (l.get("iataCode") or "").upper() == q
    return {"query": query, "count": len(locs), "locations": locs}


@mcp.tool()
def ana_search_fares(
    origin: str,
    destination: str,
    departure_date: str,
    return_date: str | None = None,
    cabin: str = "ECONOMY",
    adults: int = 1,
    children: int = 0,
    infants: int = 0,
    max_options: int = 5,
    convert_to: str | None = None,
) -> dict:
    """Search ANA fares for a one-way or round-trip itinerary.

    Prices come from ANA's own reservation engine and are quoted in JPY.
    For round trips the true combined (through-fare) price is retrieved, which is
    usually much cheaper than two separate one-ways.

    Args:
        origin: IATA/city/place or ANA code, e.g. "DEL", "New Delhi".
        destination: same as origin, e.g. "NRT" or "Tokyo".
        departure_date: outbound date, YYYY-MM-DD.
        return_date: inbound date for a round trip, YYYY-MM-DD (omit for one-way).
        cabin: ECONOMY | PREMIUM_ECONOMY | BUSINESS | FIRST | ANY.
        adults: number of adults (>=1).
        children: number of children.
        infants: number of infants.
        max_options: max itineraries returned (1-20).
        convert_to: optional ISO currency (e.g. "INR","USD") for approximate totals.
    """
    cabin_u = (cabin or "ECONOMY").upper().replace(" ", "_")
    if cabin_u not in CABINS:
        raise ValueError(f"cabin must be one of {', '.join(CABINS)}")
    _validate_date(departure_date, "departure_date")
    if return_date:
        _validate_date(return_date, "return_date")
        if return_date <= departure_date:
            raise ValueError("return_date must be after departure_date")
    if adults < 1:
        raise ValueError("at least one adult is required")

    o = resolve_location(origin)
    d = resolve_location(destination)

    bounds = [_bound(o["code"], d["code"], departure_date)]
    if return_date:
        bounds.append(_bound(d["code"], o["code"], return_date))

    pax = {"ADT": adults, "CHD": children, "INF": infants, "BNN": 0}
    payload = _build_payload(o["code"], d["code"], bounds, cabin_u, pax)

    created = _request("POST", f"{TRETAIL}/flightFareShopping/perBound/resultSets",
                       payload=payload)
    result_set_id = (created or {}).get("id")
    if not result_set_id:
        return {"error": "ANA did not return a resultSet", "detail": created}

    full = _request(
        "GET",
        f"{TRETAIL}/flightFareShopping/perBound/resultSets/{result_set_id}",
    )
    total = full.get("totalResults")

    result: dict[str, Any] = {
        "query": {
            "origin": {k: o.get(k) for k in ("input", "name", "iataCode", "code", "type")},
            "destination": {k: d.get(k) for k in ("input", "name", "iataCode", "code", "type")},
            "departure_date": departure_date,
            "return_date": return_date,
            "cabin": cabin_u,
            "passengers": {k: v for k, v in pax.items() if v},
            "trip": "round_trip" if return_date else "one_way",
        },
        "currency": "JPY",
        "total_results": total,
        "result_set_id": result_set_id,
    }

    if not total:
        result["itineraries"] = []
        result["note"] = "ANA returned no flights for this date/cabin."
        return result

    if return_date:
        rt = _round_trip_fares(full, max(1, min(max_options, 20)), max_combos=3)
        result["itineraries"] = rt["itineraries"]
        result["combined_lowest"] = rt["combined_lowest"]
        result["combined_options"] = rt["combined_options"]
        result["leg_fare_options"] = rt["leg_fare_options"]
        if rt.get("note"):
            result["note"] = rt["note"]
    else:
        result["itineraries"] = _one_way_fares(full, max(1, min(max_options, 20)))

    if convert_to:
        rates = _fx([convert_to])
        rate = rates.get(convert_to.upper())
        if rate:
            result["fx"] = {f"JPY_{convert_to.upper()}": rate,
                            "note": "approximate, via open.er-api.com"}

            def conv(amount):
                return round(amount * rate, 2) if amount else amount

            def annotate(entry):
                if (entry.get("total") or {}).get("amount"):
                    entry["converted_total"] = conv(entry["total"]["amount"])

            for it in result["itineraries"]:
                for f in it.get("fares") or []:
                    annotate(f)
            annotate(result.get("combined_lowest") or {})
            for f in result.get("combined_options") or []:
                annotate(f)
    return result


@mcp.tool()
def ana_cheapest_dates(
    origin: str,
    destination: str,
    start_date: str,
    end_date: str,
    cabin: str = "ECONOMY",
    adults: int = 1,
    step_days: int = 1,
) -> dict:
    """Scan a date range and report the cheapest available ANA fare per date.

    Runs one search per date, so keep ranges modest (<= 31 days) and expect it to
    take a while — ANA throttles bursts.

    Args:
        origin: IATA/city/place or ANA code.
        destination: IATA/city/place or ANA code.
        start_date: first date to check, YYYY-MM-DD.
        end_date: last date to check, YYYY-MM-DD (inclusive).
        cabin: ECONOMY | PREMIUM_ECONOMY | BUSINESS | FIRST | ANY.
        adults: number of adults.
        step_days: check every N days (default 1).
    """
    _validate_date(start_date, "start_date")
    _validate_date(end_date, "end_date")
    if end_date < start_date:
        raise ValueError("end_date must be on/after start_date")
    cabin_u = (cabin or "ECONOMY").upper().replace(" ", "_")
    if cabin_u not in CABINS:
        raise ValueError(f"cabin must be one of {', '.join(CABINS)}")
    step = max(1, step_days)

    o = resolve_location(origin)
    d = resolve_location(destination)

    cur = dt.date.fromisoformat(start_date)
    last = dt.date.fromisoformat(end_date)
    rows = []
    while cur <= last:
        date_s = cur.isoformat()
        row: dict[str, Any] = {"date": date_s}
        try:
            payload = _build_payload(
                o["code"], d["code"],
                [_bound(o["code"], d["code"], date_s)],
                cabin_u, {"ADT": adults, "CHD": 0, "INF": 0, "BNN": 0},
            )
            created = _request(
                "POST", f"{TRETAIL}/flightFareShopping/perBound/resultSets", payload=payload)
            rid = (created or {}).get("id")
            if not rid:
                row.update(available=False, note="no resultSet")
            else:
                full = _request(
                    "GET", f"{TRETAIL}/flightFareShopping/perBound/resultSets/{rid}")
                if not full.get("totalResults"):
                    row.update(available=False, note="no flights")
                else:
                    fares = _one_way_fares(full, limit=20)
                    flat = [(f["total"]["amount"], r) for r in fares for f in r["fares"]
                            if (f.get("total") or {}).get("amount")]
                    flat.sort(key=lambda x: x[0])
                    if flat:
                        amount, r = flat[0]
                        itin = r["itinerary"]
                        row.update(
                            available=True,
                            cheapest_total=amount,
                            currency="JPY",
                            stops=itin.get("stops"),
                            duration=itin.get("duration"),
                            depart=(itin.get("legs") or [{}])[0].get("depart"),
                            arrive=itin.get("arrive"),
                            flights=[l.get("flight") for l in itin.get("legs") or []],
                            fare_code=flat[0][1]["fares"][0].get("fare_code"),
                            options=len(fares),
                        )
                    else:
                        row.update(available=False, note="no priced fares")
        except Exception as exc:
            row.update(available=None, error=str(exc)[:200])
        rows.append(row)
        cur += dt.timedelta(days=step)

    available = [r for r in rows if r.get("cheapest_total")]
    best = min(available, key=lambda r: r["cheapest_total"]) if available else None
    return {
        "query": {
            "origin": o.get("iataCode") or o.get("name"),
            "destination": d.get("iataCode") or d.get("name"),
            "range": [start_date, end_date],
            "cabin": cabin_u,
            "adults": adults,
        },
        "currency": "JPY",
        "cheapest": best,
        "dates": rows,
    }


@mcp.tool()
def ana_fx(targets: str = "INR,USD,EUR") -> dict:
    """Approximate FX rates from JPY (ANA quotes fares in JPY).

    Args:
        targets: comma-separated ISO currency codes, e.g. "INR,USD".
    """
    codes = [c.strip().upper() for c in targets.split(",") if c.strip()]
    rates = _fx(codes)
    return {
        "base": "JPY",
        "rates": rates,
        "source": "open.er-api.com (approximate, cached up to 6h)",
    }


# --------------------------------------------------------------------------
# Handoff: freeze a quote, then hand the human a script for ANA's own app
# --------------------------------------------------------------------------

BOOKING_APP = "https://booking.ana.co.jp/"
HANDOFF_TTL_MINUTES = 15


def _fingerprint(facts: dict) -> str:
    blob = json.dumps(facts, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def _total_of(fare: dict | None) -> int | None:
    total = (fare or {}).get("total") or {}
    amount = total.get("amount")
    return amount if isinstance(amount, int) else None


def _amount_of(node: dict | None) -> int | None:
    amount = (node or {}).get("amount")
    return amount if isinstance(amount, int) else None


def _flight_sequence(itinerary: dict) -> list[str]:
    return [leg.get("flight") for leg in itinerary.get("legs") or []]


def _total_variants(amount: int | None) -> list[str]:
    if amount is None:
        return []
    return [f"{amount:,}", f"¥{amount:,}", str(amount)]


def _browser_script(query: dict, itineraries: list[dict],
                    amount: int | None) -> dict:
    """Deterministic replay script for ANA's booking app.

    The app holds search criteria in memory and never reads query parameters —
    `URLSearchParams` appears only inside its HTTP client, `location.search`
    never — so a deep link that carries an itinerary does not exist. The handoff
    is therefore a short script to execute against the page, an assertion on the
    price, and a hard stop before passenger details.
    """
    variants = _total_variants(amount)
    round_trip = bool(query.get("return_date"))

    steps: list[dict[str, Any]] = [
        {"action": "open", "url": BOOKING_APP},
        {"action": "select", "target": "trip type",
         "value": "return" if round_trip else "one-way"},
        {"action": "type", "target": "origin",
         "value": query["origin"].get("iataCode") or query["origin"].get("code")},
        {"action": "type", "target": "destination",
         "value": query["destination"].get("iataCode") or query["destination"].get("code")},
        {"action": "select", "target": "departure date", "value": query["departure_date"]},
    ]
    if round_trip:
        steps.append({"action": "select", "target": "return date",
                      "value": query["return_date"]})

    passengers = query.get("passengers") or {}
    if passengers and passengers != {"ADT": 1}:
        steps.append({"action": "set", "target": "passengers", "value": passengers})
    if (query.get("cabin") or "ECONOMY") != "ECONOMY":
        steps.append({"action": "select", "target": "cabin", "value": query["cabin"]})

    steps.append({"action": "submit", "target": "search flights"})

    for i, itin in enumerate(itineraries, start=1):
        steps.append({
            "action": "select",
            "target": f"bound {i} option",
            "match": {"flights": _flight_sequence(itin), "depart": itin.get("depart")},
            "note": "match on flight numbers and departure time, not row position",
        })

    steps.append({
        "action": "assert_text",
        "target": "price shown by ANA",
        "any_of": variants,
        "on_mismatch": "stop and call ana_verify_handoff; never continue with a different total",
    })
    steps.append({
        "action": "stop",
        "before": "passenger details",
        "reason": "identity, documents, payment and 3-D Secure belong to the human",
    })

    return {
        "app": BOOKING_APP,
        "executor": "browser-use (accessibility tree), or a human",
        "deep_link_available": False,
        "deep_link_note": "ANA ignores query parameters, so criteria must be replayed. "
                          "This is a script, not a URL.",
        "script": steps,
        "assert_total": amount,
        "assert_text_any_of": variants,
    }


def _build_packet(res: dict, *, fare_code: str | None, option_index: int,
                  ttl_minutes: int = HANDOFF_TTL_MINUTES) -> dict:
    """Turn a fare search result into a handoff packet (no network access)."""
    query = res.get("query") or {}
    itineraries = res.get("itineraries") or []
    if not itineraries:
        return {"error": "no itineraries to hand off",
                "detail": res.get("note") or "ANA returned no flights"}

    round_trip = bool(query.get("return_date"))

    if round_trip:
        fare = res.get("combined_lowest")
        if not fare:
            return {"error": "no combined round-trip fare available",
                    "detail": res.get("note") or "select both bounds in ANA's app"}
        basis = "combined"
        fare_label = "ANA combined through-fare (unlabelled in ANA's response)"
        bound_itins = itineraries[:2]
    else:
        if option_index < 0 or option_index >= len(itineraries):
            return {"error": f"option_index {option_index} out of range",
                    "available": len(itineraries)}
        row = itineraries[option_index]
        fares = row.get("fares") or []
        if not fares:
            return {"error": "chosen itinerary has no fares"}
        if fare_code:
            match = next((f for f in fares if f.get("fare_code") == fare_code.upper()), None)
            if not match:
                return {"error": f"fare {fare_code!r} is not offered on this itinerary",
                        "available": [f.get("fare_code") for f in fares]}
            fare = match
        else:
            fare = fares[0]
        basis = "one_way"
        fare_label = fare.get("fare_name") or fare.get("fare_code")
        bound_itins = [row["itinerary"]]

    amount = _total_of(fare)
    if amount is None:
        return {"error": "selected fare has no total amount"}

    now = dt.datetime.now(dt.timezone.utc)
    facts = {
        "query": {k: query.get(k) for k in
                  ("departure_date", "return_date", "cabin", "passengers", "trip")},
        "flights": [_flight_sequence(i) for i in bound_itins],
        "fare_code": fare.get("fare_code"),
        "total": amount,
        "currency": (fare.get("total") or {}).get("currency") or "JPY",
    }
    fp = _fingerprint(facts)

    return {
        "handoff_id": f"h_{now:%Y%m%dT%H%M%S}_{fp}",
        "created": now.isoformat(timespec="seconds"),
        "expires": (now + dt.timedelta(minutes=ttl_minutes)).isoformat(timespec="seconds"),
        "ttl_minutes": ttl_minutes,
        "currency": facts["currency"],
        "basis": basis,
        "quote": {
            "total": amount,
            "base": _amount_of(fare.get("base")),
            "taxes": _amount_of(fare.get("taxes")),
            "seats_left": fare.get("seats_left"),
            "fare_code": fare.get("fare_code"),
            "fare_name": fare_label,
        },
        "query": query,
        "itineraries": bound_itins,
        "fingerprint": fp,
        "browser": _browser_script(query, bound_itins, amount),
        "rules": {
            "price_is_a_snapshot": "ANA result sets expire; re-verify before use",
            "verify_before_typing": "call ana_verify_handoff and abort on any drift",
            "no_pii_in_this_packet": True,
            "human_pays": "payment, 3-D Secure and the final booking are the human's",
            "one_packet_one_decision": "do not reuse a handoff for a different date or cabin",
        },
    }


@mcp.tool()
def ana_build_handoff(
    origin: str,
    destination: str,
    departure_date: str,
    return_date: str | None = None,
    cabin: str = "ECONOMY",
    adults: int = 1,
    children: int = 0,
    infants: int = 0,
    fare_code: str | None = None,
    option_index: int = 0,
    ttl_minutes: int = HANDOFF_TTL_MINUTES,
) -> dict:
    """Freeze a specific quote and return everything needed to hand it to a human.

    Use this when the user says "show me", "open it", "I'll book it" — not for
    browsing. The packet restates the exact flights and fare, carries a
    fingerprint, expires in 15 minutes, and includes a browser script to replay
    the search in ANA's own app plus the total that must appear there.

    ANA's booking app does not accept query parameters, so there is no deep link
    to an itinerary; the script is the handoff. This tool never books, never
    creates a cart and never touches payment.

    Args:
        origin: departure IATA/city/place or ANA code.
        destination: arrival IATA/city/place or ANA code.
        departure_date: YYYY-MM-DD.
        return_date: YYYY-MM-DD for a round trip; omit for one-way.
        cabin: ECONOMY | PREMIUM_ECONOMY | BUSINESS | FIRST | ANY.
        adults: adults (>=1).
        children: children.
        infants: infants.
        fare_code: one-way only; e.g. "ECOSTD". Defaults to the cheapest fare.
        option_index: one-way only; which itinerary (0 = cheapest).
        ttl_minutes: packet lifetime, 1-60. Default 15.
    """
    ttl = max(1, min(int(ttl_minutes or HANDOFF_TTL_MINUTES), 60))
    if return_date and fare_code:
        raise ValueError("fare_code applies to one-way handoffs only; round-trip "
                         "handoffs use ANA's combined through-fare, which ANA does "
                         "not label with a fare code")

    res = ana_search_fares(origin, destination, departure_date, return_date,
                           cabin, adults, children, infants, max_options=20)
    if res.get("error"):
        return res
    return _build_packet(res, fare_code=fare_code, option_index=option_index,
                         ttl_minutes=ttl)


@mcp.tool()
def ana_verify_handoff(packet: dict) -> dict:
    """Re-price a handoff packet against ANA right now.

    Call this immediately before showing a total, opening ANA's app, or letting
    anyone type passenger details. Returns whether the exact itinerary is still
    offered, at what price, and the drift from the packet's quoted total.

    Verdicts: "ok" (same itinerary, same price) · "price_changed" (same flights,
    new total) · "seats_gone" (fare or itinerary withdrawn) · "itinerary_gone".
    Never trusts the packet's own numbers.

    Args:
        packet: the object returned by ana_build_handoff.
    """
    query = (packet or {}).get("query") or {}
    required = ("origin", "destination", "departure_date")
    missing = [k for k in required if not query.get(k)]
    if missing:
        raise ValueError(f"packet is missing query fields: {', '.join(missing)}")

    quoted = (packet.get("quote") or {}).get("total")
    want = [_flight_sequence(i) for i in packet.get("itineraries") or []]
    fare_code = (packet.get("quote") or {}).get("fare_code")

    res = ana_search_fares(
        query["origin"].get("input") or query["origin"].get("code"),
        query["destination"].get("input") or query["destination"].get("code"),
        query["departure_date"],
        query.get("return_date"),
        query.get("cabin") or "ECONOMY",
        (query.get("passengers") or {}).get("ADT", 1),
        (query.get("passengers") or {}).get("CHD", 0),
        (query.get("passengers") or {}).get("INF", 0),
        max_options=20,
    )
    if res.get("error"):
        return {"handoff_id": packet.get("handoff_id"), "verdict": "itinerary_gone",
                "detail": res.get("error")}

    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    itineraries = res.get("itineraries") or []

    if query.get("return_date"):
        current = res.get("combined_lowest")
        current_amount = _total_of(current)
        matched = bool(itineraries) and [
            _flight_sequence(i) for i in itineraries[:2]] == want
    else:
        row = None
        for candidate in itineraries:
            if _flight_sequence(candidate["itinerary"]) == (want[0] if want else []):
                row = candidate
                break
        if row is None and itineraries:
            row = itineraries[0]  # itinerary changed under us
        matched = bool(row) and _flight_sequence(row["itinerary"]) == (want[0] if want else [])
        if row:
            fares = row.get("fares") or []
            current = next((f for f in fares if f.get("fare_code") == fare_code), None) \
                if fare_code else (fares[0] if fares else None)
        else:
            current = None
        current_amount = _total_of(current)

    if current_amount is None:
        verdict = "seats_gone"
    elif not matched:
        verdict = "itinerary_gone"
    elif quoted is not None and current_amount != quoted:
        verdict = "price_changed"
    else:
        verdict = "ok"

    drift = (current_amount - quoted) if (current_amount is not None and quoted is not None) else None
    return {
        "handoff_id": packet.get("handoff_id"),
        "checked_at": now,
        "verdict": verdict,
        "itinerary_matched": matched,
        "quoted_total": quoted,
        "current_total": current_amount,
        "currency": packet.get("currency") or "JPY",
        "drift": drift,
        "drift_pct": round(drift / quoted * 100, 2) if drift is not None and quoted else None,
        "seats_left": (current or {}).get("seats_left"),
        "advice": {
            "ok": "safe to show this total and continue to ANA's app",
            "price_changed": "tell the human the new total before anything is typed; "
                             "rebuild the handoff if they accept it",
            "seats_gone": "that fare is no longer offered; re-shop and offer the next one up",
            "itinerary_gone": "the exact flights are no longer sold; re-shop",
        }.get(verdict),
    }


@mcp.tool()
def ana_record_booking(
    pnr: str,
    quoted_total: int,
    paid_total: int | None = None,
    currency: str = "JPY",
    handoff_id: str | None = None,
    ticket_numbers: str | None = None,
    notes: str | None = None,
) -> dict:
    """Reconcile what a human paid against what the agent quoted.

    Pure arithmetic — no network, and nothing is written to disk. Feed it the
    confirmation the human reads back (PNR, amount paid) and it reports whether
    the agent's arithmetic survived a human checkout.

    Args:
        pnr: ANA booking reference, 5-8 alphanumerics.
        quoted_total: the total the agent quoted, in whole currency units.
        paid_total: what the confirmation says; defaults to quoted_total.
        currency: ISO code, default JPY.
        handoff_id: the handoff this booking came from, if any.
        ticket_numbers: comma-separated e-ticket numbers, if known.
        notes: free text, e.g. "added 1 checked bag at checkout".
    """
    ref = (pnr or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{5,8}", ref):
        raise ValueError("pnr must be 5-8 letters/digits as printed on the confirmation")
    if quoted_total is None or quoted_total < 0:
        raise ValueError("quoted_total must be a non-negative integer")
    paid = quoted_total if paid_total is None else int(paid_total)
    drift = paid - int(quoted_total)
    pct = round(drift / quoted_total * 100, 2) if quoted_total else None

    if drift == 0:
        status = "reconciled"
        summary = "paid exactly the quoted total"
    elif abs(drift) <= 1:
        status = "reconciled"
        summary = "rounding only"
    elif drift > 0:
        status = "discrepancy"
        summary = f"paid {drift:,} {currency} more than quoted"
    else:
        status = "discrepancy"
        summary = f"paid {abs(drift):,} {currency} less than quoted"

    return {
        "status": status,
        "summary": summary,
        "pnr": ref,
        "currency": currency.upper(),
        "quoted_total": int(quoted_total),
        "paid_total": paid,
        "drift": drift,
        "drift_pct": pct,
        "handoff_id": handoff_id,
        "tickets": [t.strip() for t in (ticket_numbers or "").split(",") if t.strip()],
        "notes": notes,
        "persisted": False,
        "privacy": "not stored; this server keeps no booking, passenger or payment data",
    }


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _validate_date(value: str, field: str) -> None:
    try:
        dt.date.fromisoformat(value)
    except Exception:
        raise ValueError(f"{field} must be YYYY-MM-DD, got {value!r}") from None


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
