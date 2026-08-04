# OntoGuard

A neurosymbolic guardrail demo. An LLM proposes actions; a formal ontology
vetoes the wrong ones **before any side effect occurs**.

> Agents are probabilistic and drift. Ontologies are formal specifications of a
> shared reality. Bolt the second onto the first and you get imagination with a
> mathematical guarantee.

## Quick start

```bash
./install.sh          # full install
./run.sh              # UI on :8501
pytest -q             # 23 tests
```

Works without an API key — fixture mode is fully deterministic and
demonstrates every capability. Add `GEMINI_API_KEY` to `.env` for live mode.

Use Python 3.10–3.13. If `python3` resolves to another version, select one
explicitly: `ONTO_PYTHON=python3.13 ./install.sh`.

Low-spec / UserLAnd: `./install.sh --core` skips Streamlit and pyarrow and
installs only the deterministic core (~15 MB). Tests still pass; no UI.

## The architecture

```
  LLM Output          Door            Ledger          Action
 (probabilistic)   (Pydantic)      (Ontology)      (side effect)
      ~~~~~   ──►  ┌──────┐  ──►  ┌────────┐  ──►  ┌──────┐
      ~~~~~        │ type │       │ logic  │       │ EXEC │
      ~~~~~        └──────┘       └────────┘       └──────┘
                      │               │
                   reject          reject
                      └───────┬───────┘
                              ▼
                        repair / escalate
```

**Invariant: zero side effects until both gates pass.** `committed` is set in
exactly one place. Test T6 greps for it — one line, or the build fails.

**Corollary:** because both gates are deterministic Python that never call a
model, a weaker LLM fails *more often* but can never produce a *wrong commit*.
Model quality affects cost and latency, never correctness.

## The three failure classes

| | Failure | Caught by | Mechanism |
|---|---|---|---|
| **F1** | `status: "probably shipped"` | Door | Pydantic `Literal` enum |
| **F2** | Payout to a support rep | Ledger | `:Buyer owl:disjointWith :SupportRep` |
| **F3** | Second refund on a refunded order | Ledger | `owl:FunctionalProperty` + SHACL terminal state |

F1 dies at the type layer. F2 and F3 pass every conventional check and are the
kind of thing that costs real money in production.

Observed on the fixtures:

```
F1: Door REJECT → escalate L0→L1 → commit          2 calls
F2: Ledger REJECT ×2 (identical) → Impossible      2 calls, no commit
F3: Ledger REJECT → L1 proposes no_action → commit 2 calls
OK: both gates pass at L0                          1 call
```

## Escalation policy

| Condition | Action | Why |
|---|---|---|
| Door failure | escalate | schema compliance is a capability |
| Novel Ledger violation | escalate once | better reasoning may find an alternative |
| **Identical violation twice** | **`Impossible` — abort** | the action is impossible; escalating buys a costlier rejection |

That third row is the design insight. If the Ledger rejects the same action for
the same reason twice, the model isn't underpowered — the ontology is right and
the request cannot be satisfied.

## Model ladder

| Rung | Model | $/1M in | $/1M out |
|---|---|---|---|
| L0 | `gemini-3.5-flash-lite` | 0.30 | 2.50 |
| L1 | `gemini-3.6-flash` | 1.50 | 7.50 |

`ONTO_LADDER_MAX=0` pins to L0. Typical run costs ~$0.004.

`temperature`, `top_p`, `top_k` and `candidate_count` are **removed** on this
model generation — passing them errors. `thinking_level` is the only knob.
There is therefore no API-level determinism, which is why the pinned fixtures
in `app/scenarios.py` are mandatory rather than a convenience.

## Layout

```
ontology/commerce.ttl    TBox — the axioms that do the work
ontology/shapes.ttl      SHACL constraints
ontology/world.ttl       ABox — 3 orders, 5 people
app/schemas.py           the Door
app/ledger.py            the Ledger (owlrl + pyshacl)
app/llm.py               Gemini client + ladder
app/graph.py             orchestration + escalation policy
app/scenarios.py         pinned fixtures
streamlit_app.py         UI
tests/test_gates.py      23 tests
```

`app/schemas.py` + `app/ledger.py` are the real deliverable. Everything else is
packaging.

## Two tests carry the weight

- **T6** — `committed = True` appears exactly once in `app/`. Structural proof
  of the invariant.
- **T13** — the Ledger returns byte-identical verdicts across repeated runs and
  regardless of which rung produced the proposal. If this breaks, something
  non-symbolic has leaked into the deterministic layer.

## Scope and guarantees

Fixture mode is deterministic and requires no network. `committed` is an in-memory eligibility marker for this demonstration; no external side effect is executed. The guarantee is conditional on the encoded ontology, SHACL shapes, and immutable world snapshot being correct and current.

The Ledger also rejects unknown orders and recipients, amounts above the recorded order total, terminal refunds, and ontology contradictions. `no_action` is a valid refusal outcome and does not represent an executed business action.

## CLI

Run the fixture scenarios without Streamlit:

```bash
python cli.py
```

Set `GEMINI_API_KEY` for live proposals. `ONTO_LADDER_MAX=0` limits the ladder to L0; the default allows one escalation.


- OWL 2 RL, not DL. Disjointness surfaces as contradiction, not classification.
  Fine at ~100 triples; needs a real reasoner at enterprise scale.
- Hand-authored ontology. Deriving relationships from live entity data is out
  of scope — this is deliberately the legible expert-system shape.
- `world_snapshot` is immutable per run. No concurrent writers. Production
  needs the Ledger reasoning over a *locked* view or the check is racy.
- The Ledger validates the proposed action, not the reasoning. An agent can
  pass both gates while being right for the wrong reason.
- Single provider, single outage surface. No hedge, by choice.
