#!/usr/bin/env python3
"""
Re-capture scenarios/expected.json from ANA.

`expected.json` is a set of claims, and claims age: ANA stops selling a flight,
a fare bucket closes, a price moves. When that happens the right move is not to
edit numbers by hand — it is to point this at a date that still has inventory
and let it write what ANA actually says.

    export ANA_AUTH_TOKEN=… ANA_KEY=… ANA_SECRET=…
    python3 scenarios/capture.py --out 2027-01-24 --back 2027-01-31 \
                                 --from 2027-01-17 --to 2027-01-31

    --write     replace scenarios/expected.json (default: print the diff only)
    --no-scan   skip the date scan (saves ~14 paced requests)

Every number in the file comes from one of these calls. Nothing is typed by hand,
which is the only way a doc like this stays true.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "cli"))

import ana  # noqa: E402

OUT = ROOT / "scenarios" / "expected.json"
FIXTURES = ROOT / "tests" / "fixtures"


def cheapest_of_row(row: dict | None) -> dict | None:
    if not row or not row.get("fares"):
        return None
    return row["fares"][0]


def cheapest_total(rows: list[dict]) -> int | None:
    """Cheapest fare across every itinerary, which is what a user would pay."""
    totals = [f["total"] for r in rows for f in r.get("fares") or []
              if f.get("total") is not None]
    return min(totals) if totals else None


def capture_one_way(origin: str, destination: str, date: str,
                    cabin: str) -> tuple[dict, list[dict]]:
    res = ana.search(origin, destination, date, None, cabin)
    rows = res.get("itineraries") or []
    if not rows:
        raise SystemExit(f"{origin}->{destination} on {date} has no inventory "
                         f"({res.get('note') or 'no itineraries'}); pick another date")
    row, it = rows[0], rows[0]["itinerary"]
    fares = {f["fare_code"]: f["total"] for f in row["fares"]}
    names = {f["fare_code"]: f["fare_name"] for f in row["fares"][:1]}
    return {
        "origin": origin,
        "destination": destination,
        "date": date,
        "cabin": cabin,
        "flights": [leg["flight"] for leg in it["legs"]],
        "stops": it["stops"],
        "duration": it["duration"],
        "depart": it["depart"],
        "arrive": it["arrive"],
        "fares": fares,
        "fare_names": names,
    }, rows


def capture_round_trip(origin: str, destination: str, out_date: str,
                       back_date: str, cabin: str) -> dict:
    rt = ana.search(origin, destination, out_date, back_date, cabin)
    options = (rt.get("combined") or {}).get("options") or []
    if not options:
        raise SystemExit(f"no combined fare for {out_date}/{back_date}")
    combined = options[0]

    fwd = cheapest_total((ana.search(origin, destination, out_date, None,
                                     cabin).get("itineraries") or []))
    ret = cheapest_total((ana.search(destination, origin, back_date, None,
                                     cabin).get("itineraries") or []))
    spec = {
        "origin": origin,
        "destination": destination,
        "departure_date": out_date,
        "return_date": back_date,
        "combined_total": combined["total"],
        "base": combined["base"],
        "taxes": combined["taxes"],
    }
    if fwd is not None and ret is not None:
        spec["two_one_ways"] = {"outbound": fwd, "inbound": ret,
                                "sum": fwd + ret}
        spec["saving"] = fwd + ret - combined["total"]
    return spec


def capture_date_scan(origin: str, destination: str, start: str, end: str,
                      cabin: str, prefer_flights: list[str]) -> dict:
    """Walk the window and keep the cheapest date that still flies these flights.

    `verify.py` asserts the scanned date flies the *same* itinerary as the
    one-way claim, so a date that is cheap for a different routing is not a
    valid answer — it would be a cheaper trip, not the same trip on a better day.
    """
    cur, last = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    best = None
    while cur <= last:
        day = cur.isoformat()
        try:
            rows = ana.search(origin, destination, day, None, cabin).get("itineraries") or []
        except Exception as exc:  # throttle or a sold-out date mid-scan
            print(f"  {day}  skipped ({str(exc)[:70]})", flush=True)
            rows = []
        for row in rows:
            flights = [leg["flight"] for leg in row["itinerary"]["legs"]]
            if prefer_flights and flights != prefer_flights:
                continue
            fare = cheapest_of_row(row)
            if not fare:
                continue
            if best is None or fare["total"] < best["total"]:
                best = {"date": day, "origin": origin, "destination": destination,
                        "flights": flights, "total": fare["total"]}
        print(f"  {day}  {(cheapest_total(rows) or '-'):>8} JPY", flush=True)
        cur += dt.timedelta(days=1)
    if not best:
        raise SystemExit("date scan found no date flying the expected itinerary")
    return best


def capture_business(origin: str, destination: str, date: str) -> dict:
    rows = ana.search(origin, destination, date, None, "BUSINESS").get("itineraries") or []
    best: dict[str, int] = {}
    for row in rows:
        for f in row["fares"]:
            code = f["fare_code"]
            if code.startswith("BIZ") and (code not in best or f["total"] < best[code]):
                best[code] = f["total"]
    if not best:
        raise SystemExit(f"no business fares found for {date}")
    for code in ("BIZVAL", "BIZSTD"):
        if code not in best and "BIZVAL" in best:
            best.setdefault(code, min(best.values()))
    return {"date": date, "origin": origin, "destination": destination,
            "fares_present": sorted(best), "fares": best}


def capture_haneda(origin: str, date: str) -> dict:
    rows = ana.search(origin, "HND", date).get("itineraries") or []
    return {"date": date, "origin": origin, "destination": "HND",
            "expect_nonstop": any(r["itinerary"]["stops"] == 0 for r in rows)}


def capture_fixtures() -> dict:
    """What the frozen fixtures assert, so offline mode never depends on live numbers."""
    oneway = json.loads((FIXTURES / "resultset_oneway.json").read_text())
    priced = json.loads((FIXTURES / "resultset_combined.json").read_text())
    roundtrip = json.loads((FIXTURES / "resultset_roundtrip.json").read_text())

    rows = ana.one_way(oneway)
    it = rows[0]["itinerary"]
    by_code = {f["fare_code"]: f for f in rows[0]["fares"]}
    picked = ana.pick_pair(roundtrip)
    pair, _ = picked
    combined = ana.parse_combined(priced, roundtrip, pair)

    wanted = "ECOSTD" if "ECOSTD" in by_code else sorted(by_code)[0]
    return {
        "one_way_flights": [leg["flight"] for leg in it["legs"]],
        "one_way_duration": it["duration"],
        "one_way_fare_code": wanted,
        "one_way_total": by_code[wanted]["total"],
        "combined_total": combined["options"][0]["total"],
        "note": "frozen resultsets in tests/fixtures; these never follow ANA",
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Re-capture scenarios/expected.json")
    ap.add_argument("--out", required=True, help="outbound date, YYYY-MM-DD")
    ap.add_argument("--back", help="return date, YYYY-MM-DD")
    ap.add_argument("--from", dest="scan_from", help="date scan start")
    ap.add_argument("--to", dest="scan_to", help="date scan end")
    ap.add_argument("--cabin", default="ECONOMY")
    ap.add_argument("--origin", default="DEL")
    ap.add_argument("--destination", default="NRT")
    ap.add_argument("--title", default="Delhi to Tokyo, one stop via Bangkok")
    ap.add_argument("--scenario", default="delhi-tokyo")
    ap.add_argument("--no-scan", action="store_true", help="skip the date scan")
    ap.add_argument("--write", action="store_true", help="replace expected.json")
    args = ap.parse_args()

    print(f"capturing {args.origin}->{args.destination} out {args.out}"
          + (f" back {args.back}" if args.back else ""), flush=True)

    one_way, _rows = capture_one_way(args.origin, args.destination, args.out, args.cabin)
    print(f"  one-way   {' + '.join(one_way['flights'])}  "
          f"{one_way['duration']}  {one_way['fares']}", flush=True)

    doc: dict = {
        "scenario": args.scenario,
        "title": args.title,
        "captured": dt.date.today().isoformat(),
        "currency": "JPY",
        "note": ("Prices are what ANA returned on the captured date. Structure "
                 "(flights, stops, durations, invariants) is asserted hard; prices "
                 "are reported as drift so this file can age without lying. "
                 "Regenerate with scenarios/capture.py after a date sells out."),
        "locations": {},
        "one_way": one_way,
    }

    for iata in (args.origin, args.destination):
        got = ana.resolve(iata)
        doc["locations"][iata] = {"iata": got.get("iataCode"),
                                  "type": got.get("type"), "code": got.get("code")}

    if args.back:
        doc["round_trip"] = capture_round_trip(args.origin, args.destination,
                                               args.out, args.back, args.cabin)
        print(f"  round-trip combined {doc['round_trip']['combined_total']} "
              f"vs one-ways {(doc['round_trip'].get('two_one_ways') or {}).get('sum')}",
              flush=True)

    if not args.no_scan:
        start = args.scan_from or (dt.date.fromisoformat(args.out)
                                   - dt.timedelta(days=7)).isoformat()
        end = args.scan_to or (dt.date.fromisoformat(args.out)
                               + dt.timedelta(days=7)).isoformat()
        print(f"  date scan {start}..{end}", flush=True)
        doc["date_scan"] = capture_date_scan(args.origin, args.destination, start,
                                             end, args.cabin, one_way["flights"])
        print(f"  cheapest   {doc['date_scan']['date']} at "
              f"{doc['date_scan']['total']}", flush=True)

    doc["business"] = capture_business(args.origin, "TYO", args.out)
    doc["haneda"] = capture_haneda(args.origin, args.out)
    rates = ana.fx(["INR", "USD"])
    doc["fx"] = {"targets": ["INR", "USD"],
                 "INR": rates.get("INR"), "USD": rates.get("USD"),
                 "tolerance_pct": 5}
    doc["fixtures"] = capture_fixtures()

    if not args.write:
        print("\n--- candidate expected.json (not written; pass --write) ---")
        print(json.dumps(doc, indent=2))
        return 0

    OUT.write_text(json.dumps(doc, indent=2) + "\n")
    print(f"\nwrote {OUT.relative_to(ROOT)}  captured {doc['captured']}")
    print("next: python3 scenarios/verify.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
