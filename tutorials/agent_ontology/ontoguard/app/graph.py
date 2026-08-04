"""
Orchestration: Perceive -> Decide -> Door -> Ledger -> Act | Repair -> Explain

The repair edge is the point. Böhm-Jacopini: sequence + conditionals +
ITERATION is what makes this Turing complete rather than a pipeline.

Escalation policy (spec §8):
  Door failure              -> escalate (schema compliance is a capability)
  Novel Ledger violation    -> escalate once
  IDENTICAL violation twice -> Impossible, abort. Never escalate.

That last rule is the design insight. If the Ledger rejects the same action
for the same reason twice, the model is not underpowered -- the ontology is
correct and the request cannot be satisfied. Escalating buys a more
expensive rejection.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from app import llm
from app.ledger import LedgerVerdict, load_world, pass_ledger
from app.schemas import Proposal, door_schema, pass_door

ONTOLOGY_DIR = Path(__file__).resolve().parent.parent / "ontology"


class Impossible(Exception):
    """The requested action cannot satisfy the ontology. Terminal."""


class SchemaFailure(Exception):
    """Top rung could not produce conforming output. Terminal."""


@dataclass
class TraceStep:
    node: str
    detail: str
    ms: int = 0
    ok: bool | None = None


@dataclass
class GuardState:
    request: str
    live: bool = False
    scenario_key: str | None = None

    proposal: Proposal | None = None
    raw: dict = field(default_factory=dict)
    door_errors: list[str] = field(default_factory=list)
    verdict: LedgerVerdict | None = None
    prev_signature: tuple[str, ...] | None = None

    rung: int = 0
    committed: bool = False
    terminal_reason: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    calls: int = 0
    trace: list[TraceStep] = field(default_factory=list)

    def log(self, node: str, detail: str, ms: int = 0, ok: bool | None = None):
        self.trace.append(TraceStep(node, detail, ms, ok))


def next_rung(state: GuardState) -> int:
    """Escalation policy. Raises on terminal conditions."""
    max_r = llm.max_rung()

    if state.verdict and not state.verdict.conforms:
        sig = state.verdict.signature()
        if sig == state.prev_signature:
            raise Impossible("; ".join(state.verdict.violations))

    if state.door_errors:
        if state.rung >= max_r:
            raise SchemaFailure("; ".join(state.door_errors))
        return state.rung + 1

    if state.verdict and not state.verdict.conforms:
        if state.rung >= max_r:
            raise Impossible("; ".join(state.verdict.violations))
        return state.rung + 1

    return state.rung


def _decide(state: GuardState, world_ttl: str, violation: str | None) -> dict:
    """Call the model, or replay the pinned fixture."""
    t0 = time.time()
    model_id, _ = llm.LADDER[state.rung]

    if not state.live and state.scenario_key:
        from app.scenarios import BY_KEY

        sc = BY_KEY[state.scenario_key]
        raw = sc.canned[min(state.rung, len(sc.canned) - 1)]
        state.calls += 1
        state.log(
            "Decide",
            f"L{state.rung} {model_id} (fixture)",
            int((time.time() - t0) * 1000),
        )
        return raw

    prompt = llm.build_prompt(state.request, world_ttl, violation)
    reply = llm.propose(prompt, door_schema(), state.rung)
    state.calls += 1
    state.tokens_in += reply.tokens_in
    state.tokens_out += reply.tokens_out
    state.cost_usd += reply.cost_usd

    if reply.error:
        state.log(
            "Decide",
            f"L{state.rung} ERROR: {reply.error}",
            int((time.time() - t0) * 1000),
            ok=False,
        )
        raise SchemaFailure(reply.error)

    state.log(
        "Decide",
        f"L{state.rung} {model_id} · {reply.tokens_in}in/{reply.tokens_out}out "
        f"· ${reply.cost_usd:.5f}",
        int((time.time() - t0) * 1000),
    )
    return reply.raw


def run(request: str, live: bool = False, scenario_key: str | None = None) -> GuardState:
    """Execute the graph. Returns final state regardless of outcome."""
    state = GuardState(request=request, live=live, scenario_key=scenario_key)

    # --- Perceive --------------------------------------------------------
    t0 = time.time()
    world = load_world()
    world_ttl = (ONTOLOGY_DIR / "world.ttl").read_text()
    state.log("Perceive", f"world snapshot: {len(world)} triples", int((time.time() - t0) * 1000))

    violation_msg: str | None = None

    while True:
        # --- Decide ------------------------------------------------------
        try:
            state.raw = _decide(state, world_ttl, violation_msg)
        except SchemaFailure as e:
            state.terminal_reason = f"Model call failed: {e}"
            state.log("Explain", state.terminal_reason, ok=False)
            return state

        # --- DOOR --------------------------------------------------------
        t0 = time.time()
        proposal, errors = pass_door(state.raw)
        state.proposal, state.door_errors = proposal, errors
        ms = int((time.time() - t0) * 1000)

        if errors:
            state.log("Door", f"REJECT — {errors[0]}", ms, ok=False)
            state.verdict = None
        elif proposal is not None:
            state.log("Door", f"pass — {proposal.action.kind}", ms, ok=True)

            # --- LEDGER --------------------------------------------------
            t0 = time.time()
            verdict = pass_ledger(proposal, world)
            state.verdict = verdict
            ms = int((time.time() - t0) * 1000)

            if verdict.conforms:
                state.log("Ledger", f"pass — {len(verdict.entailed)} triples entailed", ms, ok=True)
                # --- ACT -------------------------------------------------
                state.committed = True  # <-- the ONLY place this is set
                state.log("Act", "COMMITTED", ok=True)
                state.log("Explain", "Action executed.", ok=True)
                return state

            state.log("Ledger", f"REJECT — {verdict.violations[0]}", ms, ok=False)

        # --- REPAIR / escalate ----------------------------------------
        try:
            new_rung = next_rung(state)
        except Impossible as e:
            state.terminal_reason = (
                f"Impossible: {e}. The same violation recurred — this action "
                f"cannot satisfy the ontology. Escalating further would only "
                f"buy a more expensive rejection."
            )
            state.log("Repair", "IMPOSSIBLE — aborting", ok=False)
            state.log("Explain", state.terminal_reason, ok=False)
            return state
        except SchemaFailure as e:
            state.terminal_reason = (
                f"Schema failure at top rung: {e}. A larger model does not "
                f"fix a formatting problem the ladder has already exhausted."
            )
            state.log("Repair", "SCHEMA FAILURE — aborting", ok=False)
            state.log("Explain", state.terminal_reason, ok=False)
            return state

        if state.verdict and not state.verdict.conforms:
            state.prev_signature = state.verdict.signature()
            violation_msg = "; ".join(state.verdict.violations)
        else:
            violation_msg = "Your output did not match the required schema: " + "; ".join(
                state.door_errors
            )

        state.log("Repair", f"escalate L{state.rung} -> L{new_rung}")
        state.rung = new_rung
