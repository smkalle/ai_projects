# AGENTS.md

OntoGuard — neurosymbolic guardrail demo. LLM proposes actions; a Pydantic
"Door" + OWL/SHACL "Ledger" veto before any side effect. The canonical
architecture doc is `ontoguard/README.md`; read it first. This file only
covers what an agent will get wrong without help.

The thesis in one line: **"Pydantic at the door, ontology at the ledger"**
(both gates are deterministic Python — model quality affects cost/latency,
never correctness).

## Where to edit

The real project is in **`ontoguard/`**. The following files at the repo root
look like they belong to the project but are stale and must not be edited:

- `graph.py`, `ledger.py`, `schemas.py` — byte-identical copies of
  `ontoguard/app/*`.
- `streamlit_app.py`, `install.sh` — older divergent copies
  (md5-mismatched against `ontoguard/`).
- `ontoguard.tar.gz` — packaged snapshot; ignore.

These files have been removed; the canonical `ontoguard/` tree is the only
runnable source. If you need to re-introduce them, regenerate from
`ontoguard/` rather than copy.

```
ontoguard/app/        schemas.py (Door), ledger.py (Ledger), graph.py (agent loop),
                      llm.py (Gemini ladder), scenarios.py (pinned fixtures)
ontoguard/ontology/   commerce.ttl (TBox), shapes.ttl (SHACL), world.ttl (ABox)
ontoguard/tests/      test_gates.py  (20 functions → 23 collected: T13 is ×3)
```

**Deliverable:** `app/schemas.py` + `app/ledger.py`. Everything else is packaging.

## Commands

All commands run from `ontoguard/` — `pytest.ini` sets `testpaths = tests`
and the tests import `app.*`.

```bash
cd ontoguard
./install.sh            # full install; venv at $ONTO_VENV or ~/.venvs/ontoguard
./install.sh --core     # deterministic core only (~15 MB; no streamlit/pyarrow)
./run.sh                # streamlit UI on :8501 (PORT=9000 ./run.sh to override)
pytest -q               # 23 tests
pytest tests/test_gates.py::test_t6_committed_set_in_exactly_one_place   # one test
```

- `./install.sh` requires **Python 3.10–3.13** (pinned deps). If `python3`
  resolves to something else, set `ONTO_PYTHON=python3.13 ./install.sh`.
- `install.sh` copies `.env.example` → `.env` (mode 600); add `GEMINI_API_KEY`
  for live mode.
- `./run.sh` exits 1 without the venv — run `./install.sh` first.

## Fixture mode is the demo

Without `GEMINI_API_KEY` the app runs in **fixture mode**: deterministic,
demonstrates every capability, no network. Live mode adds nothing to
correctness — both gates are pure Python that never call a model. The pinned
fixtures in `app/scenarios.py` (`BY_KEY`) are the source of reproducibility —
**do not remove or modify them**. Sampling params (`temperature`, `top_p`,
`top_k`, `candidate_count`) are removed on Gemini 3.5/3.6, so there is no
API-level determinism knob; the fixtures are the only one.

## Three tests encode the thesis — do not break

- **T6** (`test_t6_committed_set_in_exactly_one_place`): greps
  `committed = True` in `app/` and asserts exactly **one** hit. The single
  site is at **`ontoguard/app/graph.py:179`**. A second commit site fails the
  build — that's the point.
- **T13** (`test_t13_ledger_verdict_is_deterministic`, parametrized ×3):
  the Ledger verdict signature must be identical across repeated runs
  regardless of rung. If this breaks, something non-symbolic has leaked into
  `app/ledger.py`.
- **T12** (`test_t12_no_deprecated_sampling_params`): the `config={...}`
  block in `app/llm.py` must **not** contain `temperature`, `top_p`,
  `top_k`, or `candidate_count`. Only `response_mime_type`,
  `response_json_schema`, `thinking_config` belong there.

## Gemini ladder & escalation

L0 = `gemini-3.5-flash-lite`, L1 = `gemini-3.6-flash`
(env: `ONTO_MODEL_L0`, `ONTO_MODEL_L1`).
`ONTO_LADDER_MAX=0` pins to L0; `=1` allows one escalation.

Escalation rules (`app/graph.py:next_rung`):
- Door failure → escalate (schema compliance is a capability)
- Novel Ledger violation → escalate once
- **Identical violation twice → `Impossible` exception, abort**

The two-strikes rule stops burning tokens on a proposal the ontology has
already proven unsatisfiable. It is not about model capability — it is a
statement that the request cannot be satisfied.

## Failure classes ↔ where to fix

| Failure | Mechanism | File |
|---|---|---|
| **F1** wrong enum (`"probably shipped"`) | Pydantic `Literal` | `app/schemas.py` |
| **F2** payout to `SupportRep` | OWL `disjointWith` (Buyer ⊥ SupportRep) — surfaced as contradiction by `owlrl` | `ontology/commerce.ttl` |
| **F3** second refund on refunded order | SHACL terminal-state shape on `IssueRefund` (world `:hasStatus :Refunded`) | `ontology/shapes.ttl` |
| unknown order or recipient | closed-world IRI existence check in `app/ledger.py` | `app/ledger.py` |
| amount above order total | deterministic amount bound in `app/ledger.py` | `app/ledger.py` |

The ontology also defines a `TransitiveProperty` (`escalatesTo` on
`SupportRep`) — demoed by `rdfs_inference_demo` in `app/ledger.py` and
covered by T4. Domain/range inference on `returnsTo` (Buyer → Seller) is
what makes the F2 contradiction fire.

## Symbolic layer

- OWL 2 **RL** via `owlrl` + `pyshacl` (not DL). Disjointness surfaces as
  contradiction, not classification. Fine at ~100 triples.
- The Ledger is fail-closed: reasoner or SHACL errors surface as a
  non-conforming verdict rather than being absorbed.
- `world_snapshot` is immutable per run; no concurrent writers.
- The Ledger validates the **proposed action**, not the reasoning — an agent
  can pass both gates while being right for the wrong reason.
- `_detect_contradictions` reads `owl:disjointWith` pairs from the ontology,
  so adding a new disjoint axiom in `commerce.ttl` is honoured without code
  changes.
- Pinned versions in `ontoguard/requirements.txt`: rdflib 7.1.1, owlrl 7.1.2,
  pyshacl 0.29.0, pydantic 2.13.4, google-genai 2.14.0, streamlit 1.41.1,
  python-dotenv 1.0.1, pytest 8.3.4. `--core` mode installs only the
  rdflib/owlrl/pyshacl/pydantic/pytest subset. Don't bump without re-running
  T13.

## Stale prose

The canonical `ontoguard/README.md` previously reported 19 tests; it now reports
23. The change reflects the additional closed-world and amount semantics tests
(`test_door_rejects_extra_fields`, `test_ledger_rejects_unknown_order`,
`test_ledger_rejects_unknown_recipient`, `test_ledger_rejects_amount_above_order_total`).
Trust `pytest --collect-only` as the source of truth.