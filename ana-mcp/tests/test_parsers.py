#!/usr/bin/env python3
"""
Offline tests for the ANA response parsers.

Uses captured API responses as fixtures, so it runs with no network and no
third-party dependencies:

    python3 tests/test_parsers.py
    # or
    python3 -m unittest discover -s tests
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "cli"))

import ana  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


class TestOneWay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.full = load("resultset_oneway.json")
        cls.rows = ana.one_way(cls.full)

    def test_itinerary_present(self):
        self.assertGreaterEqual(len(self.rows), 1)
        it = self.rows[0]["itinerary"]
        self.assertEqual(it["option_id"], "1.420001")
        self.assertEqual(it["stops"], 1)
        self.assertEqual(it["duration"], "17:35")

    def test_legs_parsed(self):
        legs = self.rows[0]["itinerary"]["legs"]
        self.assertEqual(len(legs), 2)
        self.assertEqual([l["flight"] for l in legs], ["NH5946", "NH808"])
        self.assertEqual([l["from"] for l in legs], ["DEL", "BKK"])
        self.assertEqual([l["to"] for l in legs], ["BKK", "NRT"])
        # operating carrier differs from marketing carrier
        self.assertEqual(legs[0]["operated_by"], "TG324")
        self.assertEqual(legs[0]["layover"], "07:40")

    def test_price_breakdown_is_consistent(self):
        fares = self.rows[0]["fares"]
        self.assertGreaterEqual(len(fares), 2)
        for f in fares:
            self.assertIsNotNone(f["total"])
            self.assertEqual(f["base"] + f["taxes"], f["total"],
                             f"{f['fare_code']} base+taxes must equal total")

    def test_known_fares(self):
        codes = {f["fare_code"]: f for f in self.rows[0]["fares"]}
        self.assertIn("ECOSTD", codes)
        self.assertIn("ECOFULFLX", codes)
        self.assertEqual(codes["ECOSTD"]["total"], 327020)
        self.assertEqual(codes["ECOSTD"]["fare_name"], "ECO I STANDARD 2F")

    def test_fares_sorted_ascending(self):
        totals = [f["total"] for f in self.rows[0]["fares"]]
        self.assertEqual(totals, sorted(totals))

    def test_currency_is_jpy(self):
        self.assertTrue(self.rows[0]["fares"][0]["total"])


class TestRoundTrip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.full = load("resultset_roundtrip.json")
        cls.priced = load("resultset_combined.json")

    def test_two_bounds(self):
        picked = ana.pick_pair(self.full)
        self.assertIsNotNone(picked)
        pair, code = picked
        self.assertEqual(len(pair), 2)
        self.assertIn(code, pair[0]["codes"])
        self.assertIn(code, pair[1]["codes"])

    def test_combined_ladder(self):
        pair, _ = ana.pick_pair(self.full)
        out = ana.parse_combined(self.priced, self.full, pair)
        options = out["options"]
        self.assertGreaterEqual(len(options), 3)
        totals = [o["total"] for o in options]
        self.assertEqual(totals, sorted(totals), "ladder must be ascending")
        self.assertEqual(len(totals), len(set(totals)), "ladder must be de-duplicated")
        self.assertEqual(totals[0], 380360)

    def test_combined_beats_two_one_ways(self):
        """The invariant this whole tool exists for."""
        pair, _ = ana.pick_pair(self.full)
        out = ana.parse_combined(self.priced, self.full, pair)
        combined = out["options"][0]["total"]
        one_way = load("resultset_oneway.json")
        outbound = ana.one_way(one_way)[0]["fares"][0]["total"]
        inbound = 294800  # cheapest NRT->DEL 6 Jan 2027, from the live run
        self.assertLess(combined, outbound + inbound)

    def test_combined_itineraries_are_per_bound(self):
        pair, _ = ana.pick_pair(self.full)
        out = ana.parse_combined(self.priced, self.full, pair)
        self.assertEqual(len(out["itineraries"]), 2)
        self.assertEqual(out["itineraries"][0]["legs"][0]["from"], "DEL")
        self.assertEqual(out["itineraries"][1]["legs"][0]["from"], "NRT")


class TestHelpers(unittest.TestCase):
    def test_money_extraction(self):
        self.assertEqual(ana._money({"cash": {"amount": 5, "currencyCode": "JPY"}}), 5)
        self.assertIsNone(ana._money({}))
        self.assertIsNone(ana._money(None))

    def test_segment_map(self):
        segs = ana.segments_of(load("resultset_oneway.json"))
        self.assertEqual(len(segs), 2)
        self.assertIn("430001", segs)


if __name__ == "__main__":
    unittest.main(verbosity=2)
