#!/usr/bin/env python3
"""
Replay the scenario against ANA and check the claims in expected.json.

The scenario in docs/SCENARIO.md makes factual promises: these flights, this
duration, this price, and — the important one — a return that is cheaper than
two one-ways. This script keeps those promises honest.

    python3 scenarios/verify.py            # live, all checks
    python3 scenarios/verify.py --quick    # live, skip the slow date scan + HND
    python3 scenarios/verify.py --offline  # no network, fixtures only
    python3 scenarios/verify.py --strict   # price drift is a failure, not a warning

Exit codes: 0 all good · 1 a structural claim broke (or --strict drift) · 2 error.

Structural claims fail hard: wrong flights, wrong stop count, a combined fare
that is no longer cheaper than two one-ways. Prices drift by nature, so they are
reported with a delta and only fail under --strict.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "cli"))

import ana  # noqa: E402

EXPECTED = json.loads((ROOT / "scenarios" / "expected.json").read_text())

PASS, FAIL, WARN, SKIP = "PASS", "FAIL", "WARN", "SKIP"
results: list[tuple[str, str, str]] = []


def record(status: str, name: str, detail: str) -> None:
    results.append((status, name, detail))
    print(f"{status:5s} {name}\n      {detail}", flush=True)


def check(name: str, ok: bool, detail: str) -> bool:
    record(PASS if ok else FAIL, name, detail)
    return ok


def price_check(name: str, expected: int, actual: int | None, strict: bool) -> bool:
    if actual is None:
        record(WARN, name, f"expected {expected} JPY, but nothing was returned")
        return True
    if actual == expected:
        record(PASS, name, f"{actual} JPY (unchanged)")
        return True
    delta = actual - expected
    pct = delta / expected * 100
    status = FAIL if strict else WARN
    record(status, name,
           f"expected {expected}, got {actual} JPY ({delta:+,} / {pct:+.1f}%)")
    return status == PASS


def cheapest_of(row: dict | None) -> dict | None:
    if not row or not row.get("fares"):
        return None
    return row["fares"][0]


# --------------------------------------------------------------------------
# checks
# --------------------------------------------------------------------------

def check_locations(strict: bool) -> bool:
    ok = True
    for iata, want in EXPECTED["locations"].items():
        got = ana.resolve(iata)
        ok &= check(
            f"location {iata}",
            got.get("iataCode") == want["iata"]
            and got.get("type") == want["type"]
            and got.get("code") == want["code"],
            f"{got.get('code')} ({got.get('type')})",
        )
    return ok


def check_one_way(strict: bool) -> bool:
    spec = EXPECTED["one_way"]
    res = ana.search(spec["origin"], spec["destination"], spec["date"],
                     None, spec["cabin"])
    rows = res.get("itineraries") or []
    if not rows:
        return check("one-way returns itineraries", False, "no itineraries")

    row = rows[0]
    it = row["itinerary"]
    flights = [leg["flight"] for leg in it["legs"]]
    ok = True
    ok &= check("one-way flights", flights == spec["flights"],
                f"{' + '.join(flights)} (expected {', '.join(spec['flights'])})")
    ok &= check("one-way stops", it["stops"] == spec["stops"],
                f"{it['stops']} stop(s)")
    ok &= check("one-way duration", it["duration"] == spec["duration"],
                f"{it['duration']}")
    ok &= check("one-way departure", it["depart"] == spec["depart"],
                f"{it['depart']} -> {it['arrive']}")

    by_code = {f["fare_code"]: f for f in row["fares"]}
    for code, expected in spec["fares"].items():
        ok &= price_check(f"one-way {code}", expected,
                          (by_code.get(code) or {}).get("total"), strict)

    for code, f in by_code.items():
        if f["base"] is not None and f["taxes"] is not None:
            ok &= check(f"{code} base + taxes = total",
                        f["base"] + f["taxes"] == f["total"],
                        f"{f['base']} + {f['taxes']} = {f['total']}")

    if "ECOSTD" in by_code and "fare_names" in spec:
        want = spec["fare_names"].get("ECOSTD")
        ok &= check("ECOSTD fare name", by_code["ECOSTD"]["fare_name"] == want,
                    f"{by_code['ECOSTD']['fare_name']!r}")
    return ok


def check_round_trip(strict: bool) -> bool:
    spec = EXPECTED["round_trip"]
    out = ana.search(spec["origin"], spec["destination"], spec["departure_date"])
    back = ana.search(spec["destination"], spec["origin"], spec["return_date"])
    rt = ana.search(spec["origin"], spec["destination"],
                    spec["departure_date"], spec["return_date"])

    options = (rt.get("combined") or {}).get("options") or []
    if not options:
        return check("round-trip returns a combined fare", False, "no options")

    combined = options[0]
    ok = True
    ok &= price_check("round-trip combined total", spec["combined_total"],
                      combined["total"], strict)
    ok &= price_check("round-trip base", spec["base"], combined["base"], strict)
    ok &= price_check("round-trip taxes", spec["taxes"], combined["taxes"], strict)

    fwd = cheapest_of((out.get("itineraries") or [None])[0])
    ret = cheapest_of((back.get("itineraries") or [None])[0])
    if not fwd or not ret:
        record(WARN, "two one-ways", "could not price one leg; skipping comparison")
        return ok

    sep = fwd["total"] + ret["total"]
    ok &= check("combined beats two one-ways", combined["total"] < sep,
                f"combined {combined['total']:,} < one-ways {sep:,} "
                f"(saving {sep - combined['total']:,})")
    ok &= check("round-trip itinerary has two bounds",
                len((rt.get("combined") or {}).get("itineraries") or []) == 2,
                f"{len((rt.get('combined') or {}).get('itineraries') or [])} bound(s)")
    return ok


def check_date_scan(strict: bool) -> bool:
    spec = EXPECTED["date_scan"]
    res = ana.search(spec["origin"], spec["destination"], spec["date"])
    rows = res.get("itineraries") or []
    if not rows:
        return check("date scan returns itineraries", False, "no itineraries")
    row = rows[0]
    flights = [leg["flight"] for leg in row["itinerary"]["legs"]]
    ok = check("date scan same itinerary", flights == spec["flights"],
               f"{' + '.join(flights)} on {spec['date']}")
    ok &= price_check(f"date scan {spec['date']} total", spec["total"],
                      cheapest_of(row)["total"], strict)
    return ok


def check_business(strict: bool) -> bool:
    spec = EXPECTED["business"]
    res = ana.search(spec["origin"], spec["destination"], spec["date"], None,
                     "BUSINESS")
    rows = res.get("itineraries") or []
    codes = {f["fare_code"] for row in rows for f in row["fares"]}
    missing = [c for c in spec["fares_present"] if c not in codes]
    ok = check("business fares present", not missing,
               f"found {sorted(codes & set(spec['fares_present'])) or 'none'}"
               + (f", missing {missing}" if missing else ""))
    for code, expected in spec["fares"].items():
        actual = next((f["total"] for row in rows for f in row["fares"]
                       if f["fare_code"] == code), None)
        ok &= price_check(f"business {code}", expected, actual, strict)
    return ok


def check_haneda(strict: bool) -> bool:
    spec = EXPECTED["haneda"]
    res = ana.search(spec["origin"], spec["destination"], spec["date"])
    rows = res.get("itineraries") or []
    nonstops = [r for r in rows if r["itinerary"]["stops"] == 0]
    detail = (f"{len(nonstops)} nonstop(s)"
              + (": " + ", ".join(
                  " + ".join(l["flight"] for l in r["itinerary"]["legs"])
                  for r in nonstops[:2]) if nonstops else ""))
    return check("Haneda nonstop exists", bool(nonstops) == spec["expect_nonstop"],
                 detail)


def check_fx(strict: bool) -> bool:
    spec = EXPECTED["fx"]
    got = ana.fx(spec["targets"])
    ok = True
    for code in spec["targets"]:
        want = spec.get(code)
        actual = got.get(code)
        if not want or actual is None:
            ok &= check(f"fx {code}", False, f"no rate returned ({actual})")
            continue
        drift = abs(actual - want) / want * 100
        status = PASS if drift <= spec["tolerance_pct"] else (FAIL if strict else WARN)
        record(status, f"fx JPY->{code}",
               f"1 JPY = {actual} (expected ~{want}, {drift:.1f}% drift, "
               f"tolerance {spec['tolerance_pct']}%)")
        ok &= status == PASS
    return ok


# --------------------------------------------------------------------------
# offline
# --------------------------------------------------------------------------

def check_offline(strict: bool) -> bool:
    fixtures = ROOT / "tests" / "fixtures"
    oneway = json.loads((fixtures / "resultset_oneway.json").read_text())
    priced = json.loads((fixtures / "resultset_combined.json").read_text())
    roundtrip = json.loads((fixtures / "resultset_roundtrip.json").read_text())

    rows = ana.one_way(oneway)
    spec = EXPECTED["one_way"]
    it = rows[0]["itinerary"]
    ok = check("fixture: one-way flights",
               [l["flight"] for l in it["legs"]] == spec["flights"],
               f"{' + '.join(l['flight'] for l in it['legs'])}")
    ok &= check("fixture: one-way duration", it["duration"] == spec["duration"],
                it["duration"])
    by_code = {f["fare_code"]: f for f in rows[0]["fares"]}
    ok &= price_check("fixture: ECOSTD", spec["fares"]["ECOSTD"],
                      by_code["ECOSTD"]["total"], strict)

    picked = ana.pick_pair(roundtrip)
    if not picked:
        return check("fixture: round-trip has two bounds", False, "no pair")
    pair, _ = picked
    combined = ana.parse_combined(priced, roundtrip, pair)
    ok &= check("fixture: combined ladder is ascending",
                [o["total"] for o in combined["options"]]
                == sorted(o["total"] for o in combined["options"]),
                str([o["total"] for o in combined["options"]]))
    ok &= price_check("fixture: combined lowest",
                      EXPECTED["round_trip"]["combined_total"],
                      combined["options"][0]["total"], strict)
    return ok


# --------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description="Replay the DEL-NRT scenario")
    ap.add_argument("--quick", action="store_true",
                    help="skip the date scan and Haneda checks")
    ap.add_argument("--offline", action="store_true",
                    help="use captured fixtures, no network")
    ap.add_argument("--strict", action="store_true",
                    help="treat price drift as a failure")
    args = ap.parse_args()

    spec = EXPECTED
    print(f"scenario: {spec['scenario']} — {spec['title']}")
    print(f"captured: {spec['captured']}   mode: "
          f"{'offline' if args.offline else 'live'}"
          f"{' +strict' if args.strict else ''}\n")

    try:
        if args.offline:
            check_offline(args.strict)
        else:
            check_locations(args.strict)
            check_one_way(args.strict)
            check_round_trip(args.strict)
            if not args.quick:
                check_date_scan(args.strict)
                check_business(args.strict)
                check_haneda(args.strict)
            check_fx(args.strict)
    except SystemExit:
        raise
    except Exception as exc:  # network, throttle, schema change
        record(FAIL, "scenario run", f"{type(exc).__name__}: {exc}")
        return 2

    failed = [r for r in results if r[0] == FAIL]
    warned = [r for r in results if r[0] == WARN]
    print(f"\n{len(results) - len(failed) - len(warned)}/{len(results)} passed"
          + (f", {len(warned)} drifted" if warned else "")
          + (f", {len(failed)} failed" if failed else ""))
    if warned and not args.strict:
        print("price drift is a warning; re-run with --strict to fail on it")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
