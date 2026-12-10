#!/usr/bin/env python3
"""
ana.py — ANA booking API CLI and conformance tester.

Talks to ANA's own booking API directly (no MCP, no third-party deps). Use it to
verify the API still behaves as documented in docs/ANA_API.md, to sanity-check
the MCP server, or to grab fares from a shell.

Examples
--------
    python3 ana.py locations "New Delhi"
    python3 ana.py search DEL NRT 2026-12-25
    python3 ana.py search DEL NRT 2026-12-25 --return 2027-01-06 --convert INR
    python3 ana.py search DEL NRT 2026-12-25 --cabin BUSINESS
    python3 ana.py cheapest DEL NRT 2026-12-20 2026-12-27
    python3 ana.py handoff DEL NRT 2026-12-25 --return 2027-01-06
    python3 ana.py verify packet.json
    python3 ana.py record ABC123 380360 --paid 380360
    python3 ana.py fx INR,USD
    python3 ana.py selftest
    python3 ana.py selftest --quick
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.oms.ana.co.jp/t/ana.co.jp"
TRETAIL = f"{API}/tRetailAPI"
LOCATION = f"{API}/LocationAPI"

LOCALE = os.environ.get("ANA_LOCALE", "en-AU")


def _headers() -> dict[str, str]:
    """Request headers built from the environment.

    ANA's booking SPA ships these client credentials in its public JS bundle;
    they are not bundled here, so export them before running the CLI.
    """
    missing = [
        name
        for name in ("ANA_AUTH_TOKEN", "ANA_KEY", "ANA_SECRET")
        if not os.environ.get(name, "").strip()
    ]
    if missing:
        raise SystemExit(
            "Missing ANA credentials: "
            + ", ".join(missing)
            + ".\nExport them first, e.g.\n"
            '  export ANA_AUTH_TOKEN="$(...)"  ANA_KEY="$(...)"  ANA_SECRET="$(...)"\n'
            "See SECURITY.md for how to read them from booking.ana.co.jp."
        )
    return {
        "Authorization": f"Bearer {os.environ['ANA_AUTH_TOKEN'].strip()}",
        "Accept-Language": LOCALE,
        "Content-Type": "application/json",
        "key": os.environ["ANA_KEY"].strip(),
        "secret": os.environ["ANA_SECRET"].strip(),
        # ANA's WAF returns 403 for the default `Python-urllib/x.y` agent.
        # Any explicit, non-urllib UA is accepted.
        "User-Agent": "ana-mcp/1.0 (+https://github.com/smkalle/ai_projects)",
    }

CABINS = ("ECONOMY", "PREMIUM_ECONOMY", "BUSINESS", "FIRST", "ANY")
CACHE = Path.home() / ".cache" / "ana-cli"
CACHE.mkdir(parents=True, exist_ok=True)
MIN_GAP = float(os.environ.get("ANA_MIN_GAP", "1.0"))
CACHE_DIR = Path(os.environ.get("ANA_MCP_CACHE", Path.home() / ".local/share/ana-mcp/cache"))
RATE_STATE = Path(os.environ.get("ANA_RATE_STATE", CACHE_DIR / "rate.json"))
_last = 0.0


# --------------------------------------------------------------------------
# transport
# --------------------------------------------------------------------------


def _write_slot(next_at: float) -> None:
    tmp = RATE_STATE.with_name(f".{RATE_STATE.name}.{os.getpid()}.tmp")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(json.dumps({"next_at": next_at, "granted_at": time.time()}))
    os.replace(tmp, RATE_STATE)


def _pace() -> None:
    """Wait for a slot in the machine-wide pacing budget.

    Mirrors mcp/server.py's pacer (docs/RESILIENCE.md, Set 2): the reservation
    lives in the same `rate.json` under an `flock`, so a CLI run and a running
    MCP server cannot add up to a burst against the same egress IP.
    """
    global _last
    try:
        import fcntl
    except ImportError:  # non-POSIX: degrade to process-local pacing
        fcntl = None

    if fcntl is None:
        wait = MIN_GAP - (time.monotonic() - _last)
        if wait > 0:
            time.sleep(wait)
        _last = time.monotonic()
        return

    lock_path = RATE_STATE.with_suffix(RATE_STATE.suffix + ".lock")
    while True:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with open(lock_path, "a+", encoding="utf-8") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                now = time.time()
                try:
                    next_at = float(json.loads(RATE_STATE.read_text())["next_at"])
                except Exception:
                    next_at = 0.0
                if now >= next_at:
                    _write_slot(now + MIN_GAP + random.uniform(0, MIN_GAP * 0.25))
                    return
                delay = next_at - now
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)
        time.sleep(min(delay, 0.5))


def call(method: str, url: str, payload: dict | None = None,
         params: dict | None = None, attempts: int = 5) -> dict:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    body = json.dumps(payload).encode() if payload is not None else None
    last: Exception | None = None
    for attempt in range(attempts):
        _pace()
        req = urllib.request.Request(url, data=body, headers=_headers(), method=method)
        try:
            with urllib.request.urlopen(req, timeout=50) as resp:
                raw = resp.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            detail = exc.read()[:300].decode(errors="replace")
            if exc.code in (403, 429, 500, 502, 503, 504):
                last = RuntimeError(f"HTTP {exc.code} (throttled) {detail}")
                if attempt < attempts - 1:
                    time.sleep(min(2 ** attempt * 1.5, 20) + random.uniform(0, 1))
                    continue
                raise last
            raise RuntimeError(f"HTTP {exc.code}: {detail}") from None
        except urllib.error.URLError as exc:
            last = exc
            if attempt < attempts - 1:
                time.sleep(min(2 ** attempt * 1.5, 20))
                continue
            raise
    raise RuntimeError(f"request failed: {last}")


# --------------------------------------------------------------------------
# locations
# --------------------------------------------------------------------------

_CACHE_FILE = CACHE / "locations.json"
_lcache: dict = {}
if _CACHE_FILE.exists():
    try:
        _lcache = json.loads(_CACHE_FILE.read_text())
    except Exception:
        _lcache = {}


def _save_lcache() -> None:
    try:
        _CACHE_FILE.write_text(json.dumps(_lcache, indent=1))
    except Exception:
        pass


def raw_locations(query: str, limit: int = 10) -> list[dict]:
    key = f"{query.lower()}|{limit}"
    if key in _lcache:
        return _lcache[key]
    data = call("GET", f"{LOCATION}/locations", params={
        "searchString": query, "limit": limit,
        "searchableOnly": "true", "productTypes": "FLIGHT",
    })
    locs = data.get("locations", []) or []
    _lcache[key] = locs
    _save_lcache()
    return locs


_CODE_RE = re.compile(r"^(?:Cit|Air|AIR)[A-Za-z0-9_]+$")
_IATA_RE = re.compile(r"^[A-Za-z]{3}$")


def resolve(value: str) -> dict:
    raw = (value or "").strip()
    if not raw:
        raise SystemExit("empty location")
    if _CODE_RE.match(raw):
        return {"input": raw, "code": raw, "iataCode": None, "name": raw, "type": "ASSUMED"}
    if _IATA_RE.match(raw):
        code = raw.upper()
        cands = raw_locations(code, 30)
        hits = [c for c in cands if (c.get("iataCode") or "").upper() == code]
        if hits:
            cities = [c for c in hits if c.get("type") == "CITY"]
            return {"input": raw, **(cities or hits)[0]}
    cands = raw_locations(raw, 10)
    for pref in ("CITY", "AIRPORT"):
        for c in cands:
            if c.get("type") == pref:
                return {"input": raw, **c}
    if cands:
        return {"input": raw, **cands[0]}
    raise SystemExit(f"could not resolve {raw!r}")


# --------------------------------------------------------------------------
# fares
# --------------------------------------------------------------------------


def make_resultset(origin: str, destination: str, date: str,
                   return_date: str | None, cabin: str,
                   adults: int = 1, children: int = 0, infants: int = 0) -> tuple[str, dict]:
    o, d = resolve(origin), resolve(destination)
    bounds = [{
        "departureDate": date,
        "origin": {"locationByCode": {"code": o["code"], "context": "LOCATION_ID"}},
        "destination": {"locationByCode": {"code": d["code"], "context": "LOCATION_ID"}},
    }]
    if return_date:
        bounds.append({
            "departureDate": return_date,
            "origin": {"locationByCode": {"code": d["code"], "context": "LOCATION_ID"}},
            "destination": {"locationByCode": {"code": o["code"], "context": "LOCATION_ID"}},
        })
    payload = {
        "cabinClass": cabin,
        "currencyCode": "AUD",
        "bounds": bounds,
        "passengerCounts": [
            {"passengerType": "ADT", "count": adults},
            {"passengerType": "CHD", "count": children},
            {"passengerType": "INF", "count": infants},
            {"passengerType": "BNN", "count": 0},
        ],
    }
    created = call("POST", f"{TRETAIL}/flightFareShopping/perBound/resultSets", payload)
    rid = created.get("id")
    if not rid:
        raise RuntimeError(f"no resultSet: {created}")

    # ANA does not store empty result sets, so GETting one returns
    # OJ-04-0036 "Result set ID does not exist or has expired". That is not an
    # expiry — it means no flights were sold for this date. Report it as such.
    if not created.get("totalResults"):
        return rid, {
            "id": rid,
            "totalResults": 0,
            "supplierErrors": created.get("supplierErrors") or [],
            "flightSegments": [],
            "boundSummaries": [],
            "boundFlightOptions": [],
            "boundFlightPriceOptions": [],
            "fareGroups": [],
        }
    return rid, call("GET", f"{TRETAIL}/flightFareShopping/perBound/resultSets/{rid}")


def _money(node):
    cash = ((node or {}).get("cash") or {}) if isinstance(node, dict) else {}
    return cash.get("amount") if cash else None


def segments_of(full: dict) -> dict:
    return {s.get("id"): s for s in full.get("flightSegments") or []}


def describe_bound(option: dict, segs: dict) -> dict:
    legs = []
    for ref in option.get("boundSegmentIds") or []:
        s = segs.get(ref.get("id"), {})
        dep, arr = s.get("departure") or {}, s.get("arrival") or {}
        mkt, op = s.get("marketingAirlineInfo") or {}, s.get("operatingAirlineInfo") or {}
        conn = ref.get("connection") or {}
        legs.append({
            "flight": f"{mkt.get('airlineCode')}{mkt.get('flightNumber')}",
            "operated_by": f"{op.get('airlineCode') or ''}{op.get('flightNumber') or ''}" or None,
            "from": dep.get("iataCode"), "depart": dep.get("dateTime"),
            "to": arr.get("iataCode"), "arrive": arr.get("dateTime"),
            "duration": s.get("duration"), "aircraft": s.get("equipmentType"),
            "layover": conn.get("duration"),
        })
    return {
        "option_id": option.get("id"),
        "duration": option.get("duration"),
        "stops": max(len(legs) - 1, 0),
        "depart": (option.get("departure") or {}).get("dateTime"),
        "arrive": (option.get("arrival") or {}).get("dateTime"),
        "legs": legs,
    }


def one_way(full: dict) -> list[dict]:
    segs = segments_of(full)
    names = {f.get("code"): f.get("name") for f in full.get("fareGroups") or []}
    opts = {o.get("id"): o for o in full.get("boundFlightOptions") or []}
    out = []
    for bp in full.get("boundFlightPriceOptions") or []:
        itin = describe_bound(opts.get(bp.get("boundFlightOptionId"), {}), segs)
        fares = []
        for fgo in bp.get("fareGroupOptions") or []:
            best = None
            for po in fgo.get("paymentOptions") or []:
                for pr in po.get("priceOptions") or []:
                    ps = pr.get("priceSummary") or {}
                    total = _money(ps.get("total"))
                    if total is None:
                        continue
                    if best is None or total < best["total"]:
                        pre = ps.get("prepay") or {}
                        best = {
                            "fare_code": fgo.get("fareGroupCode"),
                            "fare_name": names.get(fgo.get("fareGroupCode")),
                            "total": total,
                            "base": _money(pre.get("base")),
                            "taxes": _money(pre.get("taxesFeesChargesTotal")),
                            "seats_left": min([f.get("seatsLeft") for f in pr.get("fareInfos") or []
                                               if f.get("seatsLeft") is not None] or [None]),
                            "booking_class": next((f.get("rbd") for f in pr.get("fareInfos") or []
                                                   if f.get("rbd")), None),
                        }
            if best:
                fares.append(best)
        fares.sort(key=lambda f: f["total"])
        out.append({"itinerary": itin, "fares": fares})
    out.sort(key=lambda r: r["fares"][0]["total"] if r["fares"] else 1 << 60)
    return out


def pick_pair(full: dict) -> tuple[list[dict], str] | None:
    """Cheapest flight option per bound plus a fare code bookable on all of them."""
    opts = {o.get("id"): o for o in full.get("boundFlightOptions") or []}
    by_bound: dict[int, list[dict]] = {}
    for bp in full.get("boundFlightPriceOptions") or []:
        bid = str(bp.get("boundFlightOptionId") or "")
        head = bid.split(".")[0]
        no = int(head) if head.isdigit() else len(by_bound) + 1
        codes = {}
        for fgo in bp.get("fareGroupOptions") or []:
            low = None
            for po in fgo.get("paymentOptions") or []:
                for pr in po.get("priceOptions") or []:
                    t = _money(((pr.get("priceSummary") or {}).get("total")))
                    if t is not None and (low is None or t < low):
                        low = t
            if fgo.get("fareGroupCode") and fgo.get("id"):
                codes[fgo["fareGroupCode"]] = {"fgo_id": fgo["id"], "leg": low}
        if codes:
            by_bound.setdefault(no, []).append({
                "option_id": bid, "codes": codes,
                "min": min((c["leg"] for c in codes.values() if c["leg"] is not None),
                           default=1 << 60),
            })
    bounds = sorted(by_bound)
    if len(bounds) < 2:
        return None
    pair = [min(by_bound[b], key=lambda o: o["min"]) for b in bounds]
    common = set(pair[0]["codes"])
    for o in pair[1:]:
        common &= set(o["codes"])
    code = min(common or set(pair[0]["codes"]),
               key=lambda c: pair[0]["codes"][c]["leg"] or 1 << 60)
    return pair, code


def parse_combined(priced: dict, full: dict, pair: list[dict]) -> dict:
    """Turn a combined-pricing response into itineraries + a de-duplicated ladder."""
    segs = segments_of(full)
    opts = {o.get("id"): o for o in full.get("boundFlightOptions") or []}
    cpo = ((priced.get("combinedFlightPriceOptions") or [{}])[0]
           .get("combinedPriceOptions") or [])
    rows = []
    for o in cpo:
        total = _money(o.get("total"))
        if total is None:
            continue
        pre = o.get("prepay") or {}
        rows.append({"total": total, "base": _money(pre.get("base")),
                     "taxes": _money(pre.get("taxesFeesChargesTotal")),
                     "seats_left": min([f.get("seatsLeft") for f in o.get("fareInfos") or []
                                        if f.get("seatsLeft") is not None] or [None])})
    dedup = {}
    for r in rows:
        dedup.setdefault(r["total"], r)
    return {
        "itineraries": [describe_bound(opts.get(o["option_id"], {}), segs) for o in pair],
        "options": sorted(dedup.values(), key=lambda r: r["total"]),
    }


def combined(full: dict) -> dict:
    """Query ANA's combined (through-fare) pricing for the cheapest option pair."""
    picked = pick_pair(full)
    if not picked:
        return {"itineraries": [], "options": []}
    pair, code = picked
    created = call(
        "POST",
        f"{TRETAIL}/flightFareShopping/perBound/resultSets/{full.get('id')}"
        "/combinedSelections/paymentOptions",
        {"selectedOptionIds": [o["option_id"] for o in pair],
         "fareGroupOptionIds": [o["codes"][code]["fgo_id"] for o in pair]},
    )
    priced = call(
        "GET",
        f"{TRETAIL}/flightFareShopping/perBound/resultSets/{full.get('id')}"
        f"/combinedSelections/paymentOptions/{created.get('id')}",
    )
    return parse_combined(priced, full, pair)


def search(origin, destination, date, return_date=None, cabin="ECONOMY",
           adults=1, children=0, infants=0) -> dict:
    rid, full = make_resultset(origin, destination, date, return_date, cabin,
                               adults, children, infants)
    total = full.get("totalResults")
    base = {"result_set_id": rid, "total_results": total}
    if not total:
        errors = full.get("supplierErrors") or []
        return {
            **base,
            "trip": "round_trip" if return_date else "one_way",
            "itineraries": [] if not return_date else None,
            "combined": {"itineraries": [], "options": []} if return_date else None,
            "note": "ANA sold no flights for this date/cabin"
                    + (f" ({errors[0].get('errorCode')})" if errors else ""),
        }
    if return_date:
        c = combined(full)
        return {**base, "trip": "round_trip", "combined": c}
    return {**base, "trip": "one_way", "itineraries": one_way(full)}


# --------------------------------------------------------------------------
# handoff
# --------------------------------------------------------------------------

BOOKING_APP = "https://booking.ana.co.jp/"
HANDOFF_TTL_MINUTES = 15


def _fingerprint(facts: dict) -> str:
    blob = json.dumps(facts, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def _amount(node):
    """Accept a bare int (CLI internal) or {"amount": int} (API shape)."""
    if isinstance(node, int):
        return node
    if isinstance(node, dict):
        value = node.get("amount")
        return value if isinstance(value, int) else None
    return None


def _seq(itinerary: dict) -> list[str]:
    return [leg.get("flight") for leg in itinerary.get("legs") or []]


def _variants(amount) -> list[str]:
    if amount is None:
        return []
    return [f"{amount:,}", f"¥{amount:,}", str(amount)]


def browser_script(query: dict, itineraries: list[dict], amount) -> dict:
    """Replay script for ANA's own app. There is no criteria deep link: the app
    keeps search state in memory and never reads query parameters."""
    round_trip = bool(query.get("return_date"))
    steps = [
        {"action": "open", "url": BOOKING_APP},
        {"action": "select", "target": "trip type", "value": "return" if round_trip else "one-way"},
        {"action": "type", "target": "origin",
         "value": (query["origin"].get("iataCode") or query["origin"].get("code"))},
        {"action": "type", "target": "destination",
         "value": (query["destination"].get("iataCode") or query["destination"].get("code"))},
        {"action": "select", "target": "departure date", "value": query["departure_date"]},
    ]
    if round_trip:
        steps.append({"action": "select", "target": "return date",
                      "value": query["return_date"]})
    if (query.get("passengers") or {}) not in ({}, {"ADT": 1}):
        steps.append({"action": "set", "target": "passengers",
                      "value": query["passengers"]})
    if (query.get("cabin") or "ECONOMY") != "ECONOMY":
        steps.append({"action": "select", "target": "cabin", "value": query["cabin"]})
    steps.append({"action": "submit", "target": "search flights"})
    for i, itin in enumerate(itineraries, 1):
        steps.append({"action": "select", "target": f"bound {i} option",
                      "match": {"flights": _seq(itin), "depart": itin.get("depart")}})
    steps.append({"action": "assert_text", "target": "price shown by ANA",
                  "any_of": _variants(amount),
                  "on_mismatch": "stop and re-quote; never continue with a different total"})
    steps.append({"action": "stop", "before": "passenger details",
                  "reason": "identity, payment and 3-D Secure belong to the human"})
    return {"app": BOOKING_APP, "executor": "browser-use (accessibility tree), or a human",
            "deep_link_available": False,
            "deep_link_note": "ANA ignores query parameters; this is a script, not a URL.",
            "script": steps, "assert_total": amount,
            "assert_text_any_of": _variants(amount)}


def build_packet(query: dict, itineraries: list[dict], fare: dict,
                 ttl_minutes: int = HANDOFF_TTL_MINUTES,
                 basis: str = "one_way") -> dict:
    """Freeze one quote into a handoff packet. Pure: no network, no clock games."""
    amount = _amount((fare or {}).get("total"))
    if amount is None:
        raise ValueError("fare has no total amount")
    total_node = fare.get("total")
    currency = (total_node.get("currency") if isinstance(total_node, dict) else None) or "JPY"
    now = dt.datetime.now(dt.timezone.utc)
    facts = {
        "query": {k: query.get(k) for k in
                  ("departure_date", "return_date", "cabin", "passengers", "trip")},
        "flights": [_seq(i) for i in itineraries],
        "fare_code": fare.get("fare_code"),
        "total": amount,
        "currency": currency,
    }
    fp = _fingerprint(facts)
    return {
        "handoff_id": f"h_{now:%Y%m%dT%H%M%S}_{fp}",
        "created": now.isoformat(timespec="seconds"),
        "expires": (now + dt.timedelta(minutes=ttl_minutes)).isoformat(timespec="seconds"),
        "ttl_minutes": ttl_minutes,
        "currency": currency,
        "basis": basis,
        "quote": {
            "total": amount,
            "base": _amount(fare.get("base")),
            "taxes": _amount(fare.get("taxes")),
            "seats_left": fare.get("seats_left"),
            "fare_code": fare.get("fare_code"),
            "fare_name": (fare.get("fare_name")
                          or ("ANA combined through-fare" if basis == "combined" else None)),
        },
        "query": query,
        "itineraries": itineraries,
        "fingerprint": fp,
        "browser": browser_script(query, itineraries, amount),
        "rules": {
            "price_is_a_snapshot": "ANA result sets expire; re-verify before use",
            "verify_before_typing": "abort on any drift",
            "no_pii_in_this_packet": True,
            "human_pays": "payment and the final booking are the human's",
        },
    }


def evaluate(packet: dict, itineraries: list[dict], fare: dict | None) -> dict:
    """Compare a fresh search against a packet. Pure."""
    quoted = (packet.get("quote") or {}).get("total")
    want = [_seq(i) for i in packet.get("itineraries") or []]
    got = [_seq(i) for i in itineraries]
    matched = bool(want) and got[:len(want)] == want
    current = _amount((fare or {}).get("total"))

    if current is None:
        verdict = "seats_gone"
    elif not matched:
        verdict = "itinerary_gone"
    elif quoted is not None and current != quoted:
        verdict = "price_changed"
    else:
        verdict = "ok"

    drift = current - quoted if (current is not None and quoted is not None) else None
    return {
        "handoff_id": packet.get("handoff_id"),
        "checked_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "verdict": verdict,
        "itinerary_matched": matched,
        "quoted_total": quoted,
        "current_total": current,
        "currency": packet.get("currency") or "JPY",
        "drift": drift,
        "drift_pct": round(drift / quoted * 100, 2) if drift is not None and quoted else None,
        "seats_left": (fare or {}).get("seats_left"),
    }


def record_booking(pnr: str, quoted_total: int, paid_total: int | None = None,
                   currency: str = "JPY") -> dict:
    """Reconcile what was paid against what was quoted. Pure, stores nothing."""
    ref = (pnr or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{5,8}", ref):
        raise ValueError("pnr must be 5-8 letters/digits as printed on the confirmation")
    paid = int(quoted_total if paid_total is None else paid_total)
    drift = paid - int(quoted_total)
    status = "reconciled" if abs(drift) <= 1 else "discrepancy"
    return {
        "status": status,
        "pnr": ref,
        "currency": currency.upper(),
        "quoted_total": int(quoted_total),
        "paid_total": paid,
        "drift": drift,
        "drift_pct": round(drift / quoted_total * 100, 2) if quoted_total else None,
        "persisted": False,
    }


# --------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------


def render_search(res: dict) -> str:
    lines = [f"trip={res['trip']}  results={res['total_results']}  currency=JPY"]
    empty = (not res.get("itineraries")
             and not ((res.get("combined") or {}).get("options")))
    if empty and res.get("note"):
        lines.append(f"\n{res['note']}")
        return "\n".join(lines)
    if res["trip"] == "one_way":
        for i, row in enumerate(res["itineraries"], 1):
            it = row["itinerary"]
            lines.append(f"\n[{i}] {it['duration']}  {it['stops']} stop(s)  "
                         f"{it['depart']} -> {it['arrive']}")
            for leg in it["legs"]:
                op = f" (op {leg['operated_by']})" if leg["operated_by"] and \
                    leg["operated_by"] != leg["flight"] else ""
                lines.append(f"    {leg['flight']}{op:14s} {leg['from']} {leg['depart'][11:16]}"
                             f" -> {leg['to']} {leg['arrive'][11:16]}"
                             f"  {leg['duration']} {leg['aircraft'] or ''}")
            for f in row["fares"]:
                lines.append(f"      {f['fare_code']:<10} {f['total']:>8} JPY"
                             f"  (base {f['base']} + tax {f['taxes']})"
                             f"  seats {f['seats_left']}  {f['fare_name']}")
    else:
        for it in res["combined"]["itineraries"]:
            lines.append(f"\n leg {it['option_id']}: {it['duration']}  {it['stops']} stop(s)")
            for leg in it["legs"]:
                lines.append(f"    {leg['flight']:8s} {leg['from']} {leg['depart'][:16]}"
                             f" -> {leg['to']} {leg['arrive'][:16]}")
        opts = res["combined"]["options"]
        if opts:
            lines.append(f"\n combined lowest: {opts[0]['total']} JPY"
                         f"  (base {opts[0]['base']} + tax {opts[0]['taxes']})"
                         f"  seats {opts[0]['seats_left']}")
            lines.append(f" combined ladder: {[o['total'] for o in opts]}")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------


def cmd_locations(args) -> int:
    locs = raw_locations(args.query, args.limit)
    if args.json:
        print(json.dumps(locs, indent=1))
        return 0
    q = args.query.upper()
    for l in locs:
        mark = "*" if (l.get("iataCode") or "").upper() == q else " "
        print(f"{mark} {l.get('name',''):<34} iata={str(l.get('iataCode')):<4} "
              f"type={l.get('type',''):<12} code={l.get('code')}")
    return 0


def cmd_search(args) -> int:
    cabin = args.cabin.upper().replace(" ", "_")
    if cabin not in CABINS:
        print(f"error: cabin must be one of {', '.join(CABINS)}", file=sys.stderr)
        return 2
    res = search(args.origin, args.destination, args.departure,
                 args.return_date, cabin, args.adults, args.children, args.infants)
    if args.convert:
        rate = fx([args.convert]).get(args.convert.upper())
        if rate:
            res["fx"] = {f"JPY_{args.convert.upper()}": rate}
    if args.json:
        print(json.dumps(res, indent=1))
    else:
        print(render_search(res))
        if res.get("fx"):
            k, v = next(iter(res["fx"].items()))
            print(f"\n (approximate {k} = {v} — from open.er-api.com)")
    return 0


def cmd_cheapest(args) -> int:
    import datetime as dt
    cabin = args.cabin.upper().replace(" ", "_")
    cur, last = dt.date.fromisoformat(args.start), dt.date.fromisoformat(args.end)
    rows, best = [], None
    while cur <= last:
        d = cur.isoformat()
        try:
            res = search(args.origin, args.destination, d, None, cabin, args.adults)
            fares = [(f["total"], r) for r in res["itineraries"] for f in r["fares"]]
            fares.sort(key=lambda x: x[0])
            if fares:
                amt, r = fares[0]
                row = {"date": d, "available": True, "cheapest": amt,
                       "stops": r["itinerary"]["stops"],
                       "duration": r["itinerary"]["duration"],
                       "flights": [l["flight"] for l in r["itinerary"]["legs"]],
                       "fare_code": r["fares"][0]["fare_code"], "options": len(res["itineraries"])}
                if best is None or amt < best["cheapest"]:
                    best = row
            else:
                row = {"date": d, "available": False, "note": "no fares"}
        except Exception as exc:
            row = {"date": d, "available": None, "error": str(exc)[:160]}
        rows.append(row)
        print(json.dumps(row) if args.json else
              (f"{row['date']}  {row.get('cheapest','-')!s:>8} JPY  "
               f"{row.get('duration',''):<7} {row.get('stops','')!s:<3} "
               f"{','.join(row.get('flights') or []) or row.get('note') or row.get('error','')}"),
              flush=True)
        cur += dt.timedelta(days=max(1, args.step))
    if best and not args.json:
        print(f"\ncheapest: {best['date']} at {best['cheapest']} JPY "
              f"({best['duration']}, {best['stops']} stop(s), {best['fare_code']})")
    return 0


def render_handoff(packet: dict) -> str:
    q = packet["query"]
    quote = packet["quote"]
    out = [
        f"HANDOFF {packet['handoff_id']}",
        f"  basis      {packet['basis']}   expires {packet['expires']} "
        f"({packet['ttl_minutes']} min)",
        f"  route      {q['origin'].get('iataCode') or q['origin'].get('code')} -> "
        f"{q['destination'].get('iataCode') or q['destination'].get('code')}   "
        f"{q['departure_date']}"
        + (f" / {q['return_date']}" if q.get("return_date") else ""),
        f"  cabin      {q['cabin']}   passengers {q.get('passengers')}",
    ]
    for i, itin in enumerate(packet["itineraries"], 1):
        out.append(f"  bound {i}    {' + '.join(_seq(itin))}   {itin.get('duration')}   "
                   f"{itin.get('stops')} stop(s)   {itin.get('depart')}")
    out.append(f"  fare       {quote.get('fare_code') or '—'}  {quote.get('fare_name') or ''}".rstrip())
    out.append(f"  total      {quote['total']:,} {packet['currency']}"
               f"   (base {quote.get('base')} + tax {quote.get('taxes')})"
               f"   seats {quote.get('seats_left')}")
    out.append(f"  fingerprint {packet['fingerprint']}")
    out.append("  ANA has no deep link for an itinerary, so replay this:")
    for i, step in enumerate(packet["browser"]["script"], 1):
        target = step.get("target") or ""
        value = step.get("value")
        match = step.get("match")
        if step["action"] == "open":
            detail = f" {step.get('url')}"
        elif step["action"] == "stop":
            detail = f" before {step.get('before')}"
        else:
            detail = (f" = {value}" if value is not None else
                      (f" match {match}" if match else ""))
        out.append(f"    {i}. {step['action']:<12} {target}{detail}".rstrip())
    if packet["browser"]["assert_text_any_of"]:
        out.append(f"  ASSERT the total reads one of "
                   f"{packet['browser']['assert_text_any_of']} before continuing.")
    out.append("  STOP before passenger details — payment is yours.")
    return "\n".join(out)


def cmd_handoff(args) -> int:
    cabin = args.cabin.upper().replace(" ", "_")
    if cabin not in CABINS:
        print(f"error: cabin must be one of {', '.join(CABINS)}", file=sys.stderr)
        return 2
    if args.return_date and args.fare:
        print("error: --fare cannot be used with --return — ANA's combined "
              "round-trip fare is a single unlabelled construction, not a fare "
              "code. Omit --fare for round trips.", file=sys.stderr)
        return 2
    o, d = resolve(args.origin), resolve(args.destination)
    res = search(args.origin, args.destination, args.departure, args.return_date,
                 cabin, args.adults, args.children, args.infants)
    query = {
        "origin": {"input": args.origin, "iataCode": o.get("iataCode"), "code": o.get("code")},
        "destination": {"input": args.destination, "iataCode": d.get("iataCode"),
                        "code": d.get("code")},
        "departure_date": args.departure,
        "return_date": args.return_date,
        "cabin": cabin,
        "passengers": {"ADT": args.adults, "CHD": args.children, "INF": args.infants},
        "trip": "round_trip" if args.return_date else "one_way",
    }

    if args.return_date:
        combined = res.get("combined") or {}
        options = combined.get("options") or []
        if not options:
            print("error: ANA returned no combined round-trip fare", file=sys.stderr)
            return 1
        if args.option < 0 or args.option >= len(options):
            print(f"error: --option {args.option} out of range (0-{len(options) - 1})",
                  file=sys.stderr)
            return 2
        packet = build_packet(query, combined["itineraries"],
                              options[args.option], args.ttl, basis="combined")
    else:
        rows = res.get("itineraries") or []
        if not rows:
            print("error: no itineraries", file=sys.stderr)
            return 1
        if args.option < 0 or args.option >= len(rows):
            print(f"error: --option {args.option} out of range (0-{len(rows) - 1})",
                  file=sys.stderr)
            return 2
        row = rows[args.option]
        fares = row.get("fares") or []
        if args.fare:
            fare = next((f for f in fares if f["fare_code"] == args.fare.upper()), None)
            if not fare:
                print(f"error: fare {args.fare!r} not offered; available "
                      f"{[f['fare_code'] for f in fares]}", file=sys.stderr)
                return 2
        else:
            fare = fares[0]
        packet = build_packet(query, [row["itinerary"]], fare, args.ttl)

    print(json.dumps(packet, indent=1) if args.json else render_handoff(packet))
    return 0


def cmd_verify(args) -> int:
    raw = sys.stdin.read() if args.packet == "-" else Path(args.packet).read_text()
    packet = json.loads(raw)
    q = packet["query"]
    src = q["origin"].get("input") or q["origin"].get("code")
    dst = q["destination"].get("input") or q["destination"].get("code")
    res = search(src, dst, q["departure_date"], q.get("return_date"),
                 q.get("cabin") or "ECONOMY",
                 (q.get("passengers") or {}).get("ADT", 1),
                 (q.get("passengers") or {}).get("CHD", 0),
                 (q.get("passengers") or {}).get("INF", 0))

    if q.get("return_date"):
        combined = res.get("combined") or {}
        fare = (combined.get("options") or [None])[0]
        itineraries = combined.get("itineraries") or []
    else:
        want = _seq((packet.get("itineraries") or [{}])[0])
        rows = res.get("itineraries") or []
        row = next((r for r in rows if _seq(r["itinerary"]) == want),
                   rows[0] if rows else None)
        itineraries = [row["itinerary"]] if row else []
        fares = (row or {}).get("fares") or []
        code = (packet.get("quote") or {}).get("fare_code")
        fare = (next((f for f in fares if f["fare_code"] == code), None)
                if code else (fares[0] if fares else None))

    out = evaluate(packet, itineraries, fare)
    if args.json:
        print(json.dumps(out, indent=1))
    else:
        print(f"handoff      {out['handoff_id']}")
        print(f"checked      {out['checked_at']}")
        print(f"verdict      {out['verdict']}  (itinerary matched: {out['itinerary_matched']})")
        print(f"quoted       {out['quoted_total']}  current {out['current_total']} "
              f"{out['currency']}")
        print(f"drift        {out['drift']} ({out['drift_pct']}%)   seats {out['seats_left']}")
    return 0 if out["verdict"] == "ok" else 1


def cmd_record(args) -> int:
    out = record_booking(args.pnr, args.quoted, args.paid, args.currency)
    if args.json:
        print(json.dumps(out, indent=1))
    else:
        print(f"{out['status'].upper()}  PNR {out['pnr']}  "
              f"quoted {out['quoted_total']:,} / paid {out['paid_total']:,} "
              f"{out['currency']}  drift {out['drift']:+,} ({out['drift_pct']}%)")
        print("nothing stored — this server keeps no booking or passenger data")
    return 0 if out["status"] == "reconciled" else 1


def fx(targets: list[str]) -> dict:
    cache = CACHE / "fx.json"
    data = None
    if cache.exists():
        try:
            c = json.loads(cache.read_text())
            if time.time() - c.get("_ts", 0) < 6 * 3600:
                data = c
        except Exception:
            data = None
    if data is None:
        req = urllib.request.Request("https://open.er-api.com/v6/latest/JPY")
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.loads(r.read())
        data["_ts"] = time.time()
        cache.write_text(json.dumps(data))
    rates = data.get("rates") or {}
    return {t.upper(): rates.get(t.upper()) for t in targets if rates.get(t.upper())}


def cmd_fx(args) -> int:
    codes = [c.strip() for c in args.targets.split(",") if c.strip()]
    print(json.dumps(fx(codes), indent=1))
    return 0


def cmd_selftest(args) -> int:
    checks: list[tuple[str, bool, str]] = []

    def check(name, fn):
        try:
            ok, detail = fn()
        except Exception as exc:
            ok, detail = False, f"exception: {str(exc)[:160]}"
        checks.append((name, ok, detail))
        print(f"{'PASS' if ok else 'FAIL'}  {name}\n      {detail}", flush=True)
        return ok

    def locations():
        d = resolve("DEL")
        n = resolve("NRT")
        ok = (d.get("iataCode") == "DEL" and d.get("type") == "CITY"
              and n.get("iataCode") == "NRT" and n.get("type") == "AIRPORT")
        return ok, f"DEL -> {d.get('code')} ({d.get('type')}), NRT -> {n.get('code')} ({n.get('type')})"

    def _first_sellable(start_days=45, tries=6, step=7):
        """Find a date that still has inventory.

        Hard-coded dates rot: ANA stops selling a flight and a conformance test
        that asserts a specific day starts failing for the wrong reason. This
        walks forward from ~45 days out until it finds a date that returns
        flights, then the checks assert behaviour rather than one day's price.
        """
        base = dt.date.today()
        for i in range(tries):
            day = (base + dt.timedelta(days=start_days + i * step)).isoformat()
            res = search("DEL", "NRT", day)
            if res["itineraries"]:
                return day, res
        return None, None

    def oneway():
        day, res = _first_sellable()
        if not day:
            return False, "no sellable DEL->NRT date found in the next ~3 months"
        rows = res["itineraries"]
        f = rows[0]["fares"][0]
        ok = (f["total"] and f["base"] is not None and f["taxes"] is not None
              and f["base"] + f["taxes"] == f["total"])
        return ok, (f"{day}: {rows[0]['itinerary']['stops']} stop(s) "
                    f"{rows[0]['itinerary']['duration']} "
                    f"{f['fare_code']}={f['total']} (base {f['base']}+tax {f['taxes']})")

    def roundtrip():
        day, out = _first_sellable()
        if not day:
            return False, "no sellable outbound date"
        back_day = (dt.date.fromisoformat(day) + dt.timedelta(days=7)).isoformat()
        back = search("NRT", "DEL", back_day)
        if not back["itineraries"]:
            return False, f"no NRT->DEL inventory on {back_day}"
        rt = search("DEL", "NRT", day, back_day)
        opts = rt["combined"]["options"]
        if not opts:
            return False, f"no combined fare for {day}/{back_day}"
        sep = (out["itineraries"][0]["fares"][0]["total"]
               + back["itineraries"][0]["fares"][0]["total"])
        comb = opts[0]["total"]
        return comb < sep, (f"{day}/{back_day}: combined {comb} vs two one-ways "
                            f"{sep} (saving {sep - comb})")

    def fxcheck():
        r = fx(["INR"])
        return bool(r.get("INR")), f"JPY->INR {r.get('INR')}"

    check("locations: DEL/NRT resolve to city/airport", locations)
    check("one-way: fare totals split into base + taxes", oneway)
    if not args.quick:
        check("round-trip: combined fare beats two one-ways", roundtrip)
    check("fx: JPY->INR available", fxcheck)

    failed = [c for c in checks if not c[1]]
    print(f"\n{len(checks) - len(failed)}/{len(checks)} checks passed")
    return 0 if not failed else 1


# --------------------------------------------------------------------------
# entrypoint
# --------------------------------------------------------------------------


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="ANA booking API CLI / conformance test")
    sub = p.add_subparsers(dest="cmd", required=True)

    pl = sub.add_parser("locations", help="search ANA locations")
    pl.add_argument("query")
    pl.add_argument("--limit", type=int, default=10)
    pl.add_argument("--json", action="store_true")
    pl.set_defaults(func=cmd_locations)

    ps = sub.add_parser("search", help="fare search (one-way or round-trip)")
    ps.add_argument("origin")
    ps.add_argument("destination")
    ps.add_argument("departure")
    ps.add_argument("--return", dest="return_date", default=None)
    ps.add_argument("--cabin", default="ECONOMY")
    ps.add_argument("--adults", type=int, default=1)
    ps.add_argument("--children", type=int, default=0)
    ps.add_argument("--infants", type=int, default=0)
    ps.add_argument("--convert", default=None)
    ps.add_argument("--json", action="store_true")
    ps.set_defaults(func=cmd_search)

    pc = sub.add_parser("cheapest", help="cheapest fare per date in a range")
    pc.add_argument("origin")
    pc.add_argument("destination")
    pc.add_argument("start")
    pc.add_argument("end")
    pc.add_argument("--cabin", default="ECONOMY")
    pc.add_argument("--adults", type=int, default=1)
    pc.add_argument("--step", type=int, default=1)
    pc.add_argument("--json", action="store_true")
    pc.set_defaults(func=cmd_cheapest)

    ph = sub.add_parser("handoff", help="freeze a quote into a handoff packet")
    ph.add_argument("origin")
    ph.add_argument("destination")
    ph.add_argument("departure")
    ph.add_argument("--return", dest="return_date", default=None)
    ph.add_argument("--cabin", default="ECONOMY")
    ph.add_argument("--adults", type=int, default=1)
    ph.add_argument("--children", type=int, default=0)
    ph.add_argument("--infants", type=int, default=0)
    ph.add_argument("--fare", default=None, help="one-way fare code, e.g. ECOSTD")
    ph.add_argument("--option", type=int, default=0, help="itinerary index (0 = cheapest)")
    ph.add_argument("--ttl", type=int, default=HANDOFF_TTL_MINUTES)
    ph.add_argument("--json", action="store_true")
    ph.set_defaults(func=cmd_handoff)

    pv = sub.add_parser("verify", help="re-price a handoff packet from a file")
    pv.add_argument("packet", help="path to packet JSON, or - for stdin")
    pv.add_argument("--json", action="store_true")
    pv.set_defaults(func=cmd_verify)

    pr = sub.add_parser("record", help="reconcile a paid booking against the quote")
    pr.add_argument("pnr")
    pr.add_argument("quoted", type=int)
    pr.add_argument("--paid", type=int, default=None)
    pr.add_argument("--currency", default="JPY")
    pr.add_argument("--json", action="store_true")
    pr.set_defaults(func=cmd_record)

    pf = sub.add_parser("fx", help="JPY FX rates")
    pf.add_argument("targets", nargs="?", default="INR,USD,EUR")
    pf.set_defaults(func=cmd_fx)

    pt = sub.add_parser("selftest", help="verify the API matches the docs")
    pt.add_argument("--quick", action="store_true",
                    help="skip the slow round-trip check")
    pt.set_defaults(func=cmd_selftest)

    args = p.parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
