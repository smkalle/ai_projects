# SECURITY

OntoGuard runs untrusted LLM output through two deterministic gates (Pydantic + OWL/SHACL) before any side effect.

- The canonical source of the project is `ontoguard/`. Avoid editing the deprecated root files; they have been removed and may be re-introduced only from `ontoguard/`.
- Fixture mode is the default. With `GEMINI_API_KEY` set, model output is sent to Google Gemini (3.5/3.6 generation). The fixed system prompt is in `app/llm.py:SYSTEM_PROMPT` and the user payload is the request plus the world snapshot.
- The Pydantic Door runs with `extra="forbid"`. Extra JSON fields are rejected before the Ledger is consulted.
- The Ledger is fail-closed. Reasoner or SHACL execution errors surface as a non-conforming verdict.
- The `world_snapshot` is immutable per run. Concurrent writers are out of scope for this demo.
- `app/ledger.py:_validate_references` performs closed-world IRI existence checks for `target_order`, `recipient`, and amount bounds before reasoning. Adding new entity types requires extending this check.
- API keys belong in `ontoguard/.env` (mode 600). Do not commit `.env`.

Report vulnerabilities through GitHub Security Advisories rather than public issues.