# Contributing

The canonical project lives in `ontoguard/`. The root `AGENTS.md` and `ontoguard/README.md` are the source of truth.

## Workflow

1. From `ontoguard/`, run `./install.sh --core` (or full install) to create a venv.
2. Make changes only inside `ontoguard/`; do not reintroduce the deprecated root duplicates.
3. From `ontoguard/`:
   - `ruff check app tests cli.py`
   - `ruff format --check app tests cli.py`
   - `mypy --config-file pyproject.toml app cli.py`
   - `pytest -q`
4. Pin fixtures stay exactly as written. The fixtures in `app/scenarios.py` are the only determinism knob, since Gemini 3.5/3.6 removed temperature/top_p/top_k/candidate_count.
5. Three tests encode the thesis: T6 (commit site), T12 (no deprecated sampling params), T13 (Ledger verdict is deterministic). Don't weaken them.

## Ontology edits

- Add new `owl:disjointWith` axioms in `ontology/commerce.ttl`. `_detect_contradictions` in `app/ledger.py` reads them from the expanded graph, so no Python change is needed.
- Closed-world existence and amount bounds live in `app/ledger.py:_validate_references`. If you add a new entity kind, extend that helper and add an acceptance test.

## PR checklist

- [ ] `pytest -q` shows 23 tests passing from `ontoguard/`.
- [ ] `ruff`, `ruff format`, and `mypy` are clean.
- [ ] No new `committed = True` outside `app/graph.py`.
- [ ] No new sampling parameter in `app/llm.py`'s `config =` block.
- [ ] If you touched the ontology, the new axiom is reachable from the tests.