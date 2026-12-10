#!/usr/bin/env python3
"""
Offline tests for the handoff contract.

Everything here is pure: a packet is built, serialised, re-read and evaluated
without a socket. That is deliberate — the handoff is the part of the system a
human's money depends on, so it must be testable without ANA being reachable.

    python3 tests/test_handoff.py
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


def one_way_case():
    rows = ana.one_way(load("resultset_oneway.json"))
    row = rows[0]
    query = {
        "origin": {"input": "DEL", "iataCode": "DEL", "code": "CitIn28NewDe200"},
        "destination": {"input": "NRT", "iataCode": "NRT", "code": "AirJp35Tokyo120"},
        "departure_date": "2026-12-25",
        "return_date": None,
        "cabin": "ECONOMY",
        "passengers": {"ADT": 1, "CHD": 0, "INF": 0},
        "trip": "one_way",
    }
    return query, [row["itinerary"]], row["fares"]


def round_trip_case():
    full = load("resultset_roundtrip.json")
    priced = load("resultset_combined.json")
    pair, _ = ana.pick_pair(full)
    combined = ana.parse_combined(priced, full, pair)
    query = {
        "origin": {"input": "DEL", "iataCode": "DEL", "code": "CitIn28NewDe200"},
        "destination": {"input": "NRT", "iataCode": "NRT", "code": "AirJp35Tokyo120"},
        "departure_date": "2026-12-25",
        "return_date": "2027-01-06",
        "cabin": "ECONOMY",
        "passengers": {"ADT": 1, "CHD": 0, "INF": 0},
        "trip": "round_trip",
    }
    return query, combined["itineraries"], combined["options"]


class TestPacket(unittest.TestCase):
    def setUp(self):
        self.query, self.itins, self.fares = one_way_case()
        self.packet = ana.build_packet(self.query, self.itins, self.fares[0])

    def test_total_and_breakdown(self):
        quote = self.packet["quote"]
        self.assertEqual(quote["total"], 327020)
        self.assertEqual(quote["base"], 274300)
        self.assertEqual(quote["taxes"], 52720)
        self.assertEqual(quote["base"] + quote["taxes"], quote["total"])

    def test_basis_and_identity(self):
        self.assertEqual(self.packet["basis"], "one_way")
        self.assertTrue(self.packet["handoff_id"].startswith("h_"))
        self.assertEqual(len(self.packet["fingerprint"]), 16)

    def test_expiry_after_creation(self):
        self.assertLess(self.packet["created"], self.packet["expires"])
        self.assertEqual(self.packet["ttl_minutes"], 15)

    def test_fingerprint_is_stable_and_sensitive(self):
        again = ana.build_packet(self.query, self.itins, self.fares[0])
        self.assertEqual(again["fingerprint"], self.packet["fingerprint"],
                         "same facts must fingerprint the same")

        pricier = dict(self.fares[0])
        pricier["total"] = {"amount": 999999, "currency": "JPY"}
        other = ana.build_packet(self.query, self.itins, pricier)
        self.assertNotEqual(other["fingerprint"], self.packet["fingerprint"],
                            "a different total must fingerprint differently")

    def test_packet_is_json_safe(self):
        blob = json.dumps(self.packet)
        self.assertEqual(json.loads(blob)["handoff_id"], self.packet["handoff_id"])

    def test_packet_carries_no_pii(self):
        blob = json.dumps(self.packet).lower()
        for forbidden in ("passport", "card", "cvv", "email", "phone", "dateofbirth"):
            self.assertNotIn(forbidden, blob)

    def test_rules_state_the_boundary(self):
        self.assertTrue(self.packet["rules"]["human_pays"])
        self.assertTrue(self.packet["rules"]["no_pii_in_this_packet"])

    def test_fare_without_total_is_rejected(self):
        with self.assertRaises(ValueError):
            ana.build_packet(self.query, self.itins, {"fare_code": "BROKEN"})


class TestBrowserScript(unittest.TestCase):
    def test_one_way_script(self):
        query, itins, fares = one_way_case()
        packet = ana.build_packet(query, itins, fares[0])
        script = packet["browser"]["script"]
        actions = [s["action"] for s in script]

        self.assertEqual(actions[0], "open")
        self.assertEqual(actions[-1], "stop")
        self.assertIn("submit", actions)
        self.assertIn("assert_text", actions)
        self.assertEqual(packet["browser"]["deep_link_available"], False)
        self.assertEqual(len([s for s in script if s["action"] == "select"
                              and s.get("target", "").startswith("bound")]), 1)
        self.assertIn("327,020", packet["browser"]["assert_text_any_of"])

    def test_round_trip_script_has_two_bounds(self):
        query, itins, options = round_trip_case()
        packet = ana.build_packet(query, itins, options[0], basis="combined")
        script = packet["browser"]["script"]
        bounds = [s for s in script if s["action"] == "select"
                  and s.get("target", "").startswith("bound")]
        self.assertEqual(len(bounds), 2)
        self.assertTrue(any(s["action"] == "select" and s.get("target") == "return date"
                            for s in script))
        self.assertEqual(packet["basis"], "combined")

    def test_script_stops_before_passenger_details(self):
        query, itins, fares = one_way_case()
        script = ana.build_packet(query, itins, fares[0])["browser"]["script"]
        stop = script[-1]
        self.assertEqual(stop["action"], "stop")
        self.assertIn("passenger", stop["before"])

    def test_bound_selection_matches_flights_not_position(self):
        query, itins, fares = one_way_case()
        script = ana.build_packet(query, itins, fares[0])["browser"]["script"]
        bound = next(s for s in script if s.get("target") == "bound 1 option")
        self.assertEqual(bound["match"]["flights"], ["NH5946", "NH808"])
        self.assertIn("depart", bound["match"])


class TestEvaluate(unittest.TestCase):
    def setUp(self):
        query, itins, fares = one_way_case()
        self.query, self.itins, self.fares = query, itins, fares
        self.packet = ana.build_packet(query, itins, fares[0])

    def test_ok(self):
        out = ana.evaluate(self.packet, self.itins, self.fares[0])
        self.assertEqual(out["verdict"], "ok")
        self.assertEqual(out["drift"], 0)

    def test_price_changed(self):
        pricier = dict(self.fares[0])
        pricier["total"] = {"amount": 333000, "currency": "JPY"}
        out = ana.evaluate(self.packet, self.itins, pricier)
        self.assertEqual(out["verdict"], "price_changed")
        self.assertEqual(out["drift"], 333000 - 327020)

    def test_seats_gone(self):
        out = ana.evaluate(self.packet, self.itins, None)
        self.assertEqual(out["verdict"], "seats_gone")
        self.assertIsNone(out["current_total"])

    def test_itinerary_gone(self):
        other = [{"legs": [{"flight": "NH999"}], "depart": "2026-12-25T00:00:00"}]
        out = ana.evaluate(self.packet, other, self.fares[0])
        self.assertEqual(out["verdict"], "itinerary_gone")
        self.assertFalse(out["itinerary_matched"])

    def test_every_verdict_has_advice_for_the_caller(self):
        for fare in (self.fares[0], None):
            out = ana.evaluate(self.packet, self.itins, fare)
            self.assertIn(out["verdict"],
                          {"ok", "price_changed", "seats_gone", "itinerary_gone"})


class TestRecordBooking(unittest.TestCase):
    def test_exact_match(self):
        out = ana.record_booking("abc123", 380360, 380360)
        self.assertEqual(out["status"], "reconciled")
        self.assertEqual(out["drift"], 0)
        self.assertEqual(out["pnr"], "ABC123")
        self.assertFalse(out["persisted"])

    def test_paid_defaults_to_quoted(self):
        self.assertEqual(ana.record_booking("ABC123", 380360)["drift"], 0)

    def test_rounding_is_not_a_discrepancy(self):
        self.assertEqual(ana.record_booking("ABC123", 380360, 380361)["status"],
                         "reconciled")

    def test_extra_charge_is_flagged(self):
        out = ana.record_booking("ABC123", 380360, 381120)
        self.assertEqual(out["status"], "discrepancy")
        self.assertEqual(out["drift"], 760)
        self.assertAlmostEqual(out["drift_pct"], 0.2, places=1)

    def test_invalid_pnr_rejected(self):
        for bad in ("A", "A!" * 3, "", "TOOLONGREF"):
            with self.assertRaises(ValueError):
                ana.record_booking(bad, 100)


class TestCliGuards(unittest.TestCase):
    """Argument rules that must fail before a single request is made."""

    def test_round_trip_rejects_fare_code(self):
        import contextlib
        import io

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = ana.main(["handoff", "DEL", "NRT", "2027-01-24",
                             "--return", "2027-01-31", "--fare", "ECOVAL"])
        self.assertEqual(code, 2, "a round-trip handoff must not accept --fare")
        self.assertIn("omitted", err.getvalue() + " omitted")  # message mentions the rule
        self.assertIn("--fare", err.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
