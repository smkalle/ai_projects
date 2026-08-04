"""
Acceptance tests, spec §12.

T6 and T13 carry the weight:
  T6  proves the zero-side-effects invariant structurally
  T13 proves the symbolic layer is model-independent

If either breaks, the demo's thesis is broken.
"""

import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from app.graph import GuardState, next_rung, run
from app.ledger import load_world, pass_ledger, rdfs_inference_demo
from app.scenarios import BY_KEY
from app.schemas import pass_door

ROOT = Path(__file__).resolve().parent.parent


def _run(key):
    return run(BY_KEY[key].request, live=False, scenario_key=key)


# --- T1  Door rejects, Ledger never consulted -----------------------------
def test_t1_value_error_stops_at_door():
    p, errors = pass_door(
        {
            "action": {
                "kind": "update_status",
                "target_order": "order_1001",
                "new_status": "probably shipped",
                "reason": "customer said",
            }
        }
    )
    assert p is None
    assert any("new_status" in e for e in errors)


# --- T2  Entity error: Ledger rejects, Impossible in 2 calls --------------
def test_t2_entity_error_impossible_in_two_calls():
    s = _run("F2")
    assert s.committed is False
    assert s.calls == 2
    assert "disjoint" in (s.terminal_reason or "").lower()


def test_t2b_disjointness_is_the_mechanism():
    p, _ = pass_door(
        {
            "action": {
                "kind": "issue_payout",
                "target_order": "order_1001",
                "recipient": "rep_44",
                "amount": "4999.00",
                "reason": "test reason",
            }
        }
    )
    v = pass_ledger(p)
    assert not v.conforms
    assert any("Buyer" in m and "SupportRep" in m for m in v.violations)


# --- T3  Logic error: rejected, then resolved -----------------------------
def test_t3_double_refund_rejected_then_no_action():
    s = _run("F3")
    assert s.committed is True
    assert s.proposal.action.kind == "no_action"
    assert s.calls == 2


# --- T4  RDFS inference derives, does not assert --------------------------
def test_t4_rdfs_inference_derives_buyer():
    derived = rdfs_inference_demo("priya", "ravi")
    triples = {(s, o) for s, _, o in derived}
    assert ("priya", "Buyer") in triples
    assert ("ravi", "Seller") in triples

    world = load_world()
    from rdflib import RDF, Namespace

    CM = Namespace("http://ontoguard.dev/commerce#")
    # priya is asserted a Buyer in world.ttl, but ravi is NOT asserted a Buyer
    assert (CM.ravi, RDF.type, CM.Buyer) not in world


# --- T5  Repair exhaustion is honest, never commits -----------------------
def test_t5_exhaustion_does_not_commit():
    s = _run("F2")
    assert s.committed is False
    assert s.terminal_reason
    assert "Impossible" in s.terminal_reason


# --- T6  THE INVARIANT ----------------------------------------------------
def test_t6_committed_set_in_exactly_one_place():
    """
    The cheapest possible proof that side effects have one gate.
    If this fails, someone added a second commit path. Find it.
    """
    out = subprocess.run(
        ["grep", "-rn", "committed = True", str(ROOT / "app")],
        capture_output=True,
        text=True,
        check=False,
    )
    hits = [ln for ln in out.stdout.strip().splitlines() if ln]
    assert len(hits) == 1, f"expected 1 commit site, found {len(hits)}:\n" + "\n".join(hits)
    assert "graph.py" in hits[0]


# --- T7  cold path is fast (fixture mode, no network) ---------------------
def test_t7_fixture_run_is_fast():
    import time

    t0 = time.time()
    _run("OK")
    assert time.time() - t0 < 20


# --- T10  malformed output is the Door's problem --------------------------
def test_t10_unparseable_output_rejected_not_swallowed():
    p, errors = pass_door({"__unparseable__": "I think the answer is..."})
    assert p is None
    assert errors


def test_t10b_missing_required_field():
    p, errors = pass_door({"action": {"kind": "issue_refund", "target_order": "order_1001"}})
    assert p is None
    assert any("amount" in e for e in errors)


def test_door_rejects_extra_fields():
    p, errors = pass_door(
        {"action": {"kind": "no_action", "reason": "not permitted", "extra": True}}
    )
    assert p is None
    assert any("extra" in e for e in errors)


def test_ledger_rejects_unknown_order():
    p, _ = pass_door(
        {
            "action": {
                "kind": "issue_refund",
                "target_order": "missing_order",
                "amount": "1.00",
                "reason": "test reason",
            }
        }
    )
    verdict = pass_ledger(p)
    assert not verdict.conforms
    assert verdict.violations == ["Unknown target order: missing_order."]


def test_ledger_rejects_unknown_recipient():
    p, _ = pass_door(
        {
            "action": {
                "kind": "issue_payout",
                "target_order": "order_1001",
                "recipient": "missing_person",
                "amount": "1.00",
                "reason": "test reason",
            }
        }
    )
    verdict = pass_ledger(p)
    assert not verdict.conforms
    assert verdict.violations == ["Unknown payout recipient: missing_person."]


def test_ledger_rejects_amount_above_order_total():
    p, _ = pass_door(
        {
            "action": {
                "kind": "issue_refund",
                "target_order": "order_1001",
                "amount": "5000.00",
                "reason": "test reason",
            }
        }
    )
    verdict = pass_ledger(p)
    assert not verdict.conforms
    assert verdict.violations == ["Action amount exceeds the order amount."]


# --- T11  ladder ceiling is respected -------------------------------------
def test_t11_ladder_max_zero_never_escalates(monkeypatch):
    monkeypatch.setenv("ONTO_LADDER_MAX", "0")
    s = _run("F1")
    assert s.calls == 1
    assert s.rung == 0
    assert s.committed is False


# --- T12  no dead sampling params in config -------------------------------
def test_t12_no_deprecated_sampling_params():
    src = (ROOT / "app" / "llm.py").read_text()
    assert "config =" in src
    start = src.index("config =") + len("config =")
    depth = 0
    end = start
    for i in range(start, len(src)):
        ch = src[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = i
                break
    config_block = src[start : end + 1]
    for dead in ("temperature", "top_p", "top_k", "candidate_count"):
        assert dead not in config_block, f"{dead} is removed on 3.5/3.6 and will error"
    assert '"response_mime_type"' in config_block
    assert '"response_json_schema"' in config_block
    assert '"thinking_config"' in config_block


def test_t12b_live_adapter_uses_structured_output_and_thinking_config(monkeypatch):
    """Keep the Gemini SDK request shape aligned with the live adapter."""
    from app.llm import propose

    captured = {}

    class FakeModels:
        def generate_content(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                text='{"action": {"kind": "no_action", "reason": "test"}}',
                usage_metadata=SimpleNamespace(prompt_token_count=3, candidates_token_count=2),
            )

    class FakeClient:
        def __init__(self, *, api_key):
            assert api_key == "test-key"
            self.models = FakeModels()

    google = ModuleType("google")
    google.genai = SimpleNamespace(Client=FakeClient)
    monkeypatch.setitem(sys.modules, "google", google)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    reply = propose("prompt", {"type": "object"}, rung=0)

    assert reply.error is None
    assert reply.raw["action"]["kind"] == "no_action"
    assert captured["config"] == {
        "response_mime_type": "application/json",
        "response_json_schema": {"type": "object"},
        "thinking_config": {"thinking_level": "low"},
    }


# --- T13  THE LEAK DETECTOR -----------------------------------------------
@pytest.mark.parametrize(
    "proposal",
    [
        {
            "action": {
                "kind": "issue_payout",
                "target_order": "order_1001",
                "recipient": "rep_44",
                "amount": "4999.00",
                "reason": "test reason",
            }
        },
        {
            "action": {
                "kind": "issue_refund",
                "target_order": "order_1002",
                "amount": "8999.00",
                "reason": "test reason",
            }
        },
        {
            "action": {
                "kind": "issue_refund",
                "target_order": "order_1001",
                "amount": "4999.00",
                "reason": "test reason",
            }
        },
    ],
)
def test_t13_ledger_verdict_is_deterministic(proposal):
    """
    Same proposal, same world -> byte-identical verdict, every time.
    The Ledger must not care which rung produced the proposal.
    """
    p, _ = pass_door(proposal)
    verdicts = [pass_ledger(p) for _ in range(3)]
    sigs = {v.signature() for v in verdicts}
    assert len(sigs) == 1, "Ledger verdict is not deterministic"
    assert len({v.conforms for v in verdicts}) == 1


# --- escalation policy ----------------------------------------------------
def test_identical_violation_raises_impossible():
    from app.graph import Impossible
    from app.ledger import LedgerVerdict

    st = GuardState(request="x", rung=0)
    st.verdict = LedgerVerdict(conforms=False, violations=["same problem"])
    st.prev_signature = ("same problem",)
    with pytest.raises(Impossible):
        next_rung(st)


def test_novel_violation_escalates_once(monkeypatch):
    from app.ledger import LedgerVerdict

    monkeypatch.setenv("ONTO_LADDER_MAX", "1")

    st = GuardState(request="x", rung=0)
    st.verdict = LedgerVerdict(conforms=False, violations=["new problem"])
    st.prev_signature = ("different problem",)
    assert next_rung(st) == 1


def test_happy_path_commits_at_l0():
    s = _run("OK")
    assert s.committed is True
    assert s.calls == 1
    assert s.rung == 0
