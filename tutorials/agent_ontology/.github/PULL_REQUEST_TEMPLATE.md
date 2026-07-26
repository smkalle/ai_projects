# Pull requests

- Keep changes inside `tutorials/agent_ontology/` unless explicitly cross-project.
- The canonical code lives in `ontoguard/`. Do not reintroduce the removed root duplicates.
- Run from `ontoguard/`:
  - `ruff check app tests cli.py`
  - `ruff format --check app tests cli.py`
  - `mypy --config-file pyproject.toml app cli.py`
  - `pytest -q`
- Three tests encode the thesis: `test_t6_committed_set_in_exactly_one_place`,
  `test_t12_no_deprecated_sampling_params`, `test_t13_ledger_verdict_is_deterministic`.
  Do not weaken them.
- Pinned fixtures in `app/scenarios.py` are the source of reproducibility; do not modify.