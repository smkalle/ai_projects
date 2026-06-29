# AGENTS.md

High-signal, repo-specific guidance for coding agents. Run everything from `gemma4-e2b-app/`.

## Layout

- `gemma4-e2b-app/` is the runnable app; everything below runs from there.
  - `server.py` — FastAPI backend that proxies to llama-server or Ollama via the OpenAI-compatible API.
  - `ui.html` — single-file frontend, **no build step**. Keep it self-contained; do not introduce a bundler.
  - `test_server.py` — pytest suite (151 tests, ~3 s, no model required).
  - `cli-tester/` — `showcase.sh`, `bench-sweep.sh`, `build-llama-server.sh`. These hit a **live** backend on `:8081`; they are not mocked and not part of pytest. `bench-sweep.sh` has a Termux shebang (`/data/data/com.termux/...`).
  - `patch-ui-stats.py`, `patch-mobile-sidebar.py` — one-purpose maintenance scripts that edit `ui.html`/`server.py` in place. Idempotent: re-running prints `[skip]` for already-applied blocks and `[warn]` if a target vanished. Must be run from `gemma4-e2b-app/` (they `sys.exit` otherwise).
  - `gemma4-e2b-tutorial.html` — standalone interactive tutorial, not wired into the server.
- Root `install.sh` / `install.bat` / `MANIFEST.txt` are distribution only.

## Commands

```bash
pip install -r requirements.txt
python server.py                          # UI on http://127.0.0.1:8000
BACKEND=ollama python server.py           # force Ollama instead of llama.cpp
pytest test_server.py -v                  # full suite
pytest test_server.py -k "status"         # filter by name
pytest test_server.py::TestPayloadBuilders::test_llama_payload_forwards_tools_and_tool_choice  # single test
python -m py_compile server.py test_server.py   # syntax check
pytest test_server.py --cov=server        # needs pytest-cov
```

A model backend is required for live chat but **not** for tests: start `llama-server` on `:8081` or Ollama on `:11434`. Tests mock `httpx.AsyncClient` and `server.get_backend`.

## Gotchas

- **Python 3.10+ is actually required**, even though README/CONTRIBUTING say 3.9+. `server.py` uses PEP 604 `str | list` annotations (e.g. `Message.content`) with no `from __future__ import annotations`, which raises `TypeError` on 3.9. Match this when editing Pydantic models; do not "fix" it to 3.9 syntax without a reason.
- No `pytest.ini` / `pyproject.toml` / `conftest.py` exists. Async tests use explicit `@pytest.mark.asyncio` (pytest-asyncio strict mode) — copy that pattern for new async tests.
- `test_server.py` sets module-level env defaults via `os.environ.setdefault(...)` **before** importing `server` (lines 40-43), then imports `app`, `_build_*_payload`, `get_backend` etc. directly. The `TestClient` fixture uses `raise_server_exceptions=False`, so 500s return responses instead of raising — match that when adding tests that assert on error status codes.
- Payload builders `_build_llama_payload` / `_build_ollama_payload` must forward `tools` and `tool_choice` when present. This was a real regression (see `gemma4-e2b-app/SCENARIO_STREAK.md`); `TestPayloadBuilders`, `TestShowcase08FunctionCalling`, and `TestRegressionBenchmarks.test_tool_payload_builder_microbenchmark` (1000 iterations, `<250ms`) guard it — keep them passing when touching the chat path.
- The audit log persists to `~/gemma4-audit.jsonl` (outside the repo, gitignored). `DELETE /api/logs` clears only the in-memory ring buffer, never the file.
- `API_TOKEN` enforces `Authorization: Bearer <token>` on all `/api/*` routes. Set it whenever binding `HOST=0.0.0.0`. The UI stores the token in `sessionStorage` under key `gemma4_api_token` (not `localStorage`); chat history lives in `localStorage` keys `gemma4_chats` / `gemma4_active`.
- Images are resized to 1024 px longest side and re-encoded as PNG before embedding; WAV duration is capped at `MAX_AUDIO_SECONDS` (30 s). Pillow is optional at runtime (upload still works without it, with looser validation).

## Env vars

Runtime config is env-driven: `BACKEND` (`auto`|`llama`|`ollama`), `LLAMA_SERVER_URL`, `OLLAMA_URL`, `MODEL_NAME`, `HOST`, `PORT`, `API_TOKEN`, `CORS_ORIGINS`, `MAX_IMAGE_MB`, `MAX_AUDIO_MB`, `MAX_AUDIO_SECONDS`. Defaults live at `server.py:36-46`.

## Style

- 4-space indent; snake_case functions/vars; PascalCase Pydantic models; uppercase env-derived constants (`MODEL_NAME`).
- Extend the existing `_build_*_payload` / small-helper pattern rather than duplicating request shaping.
- Mock network calls in tests; do not add real-HTTP integration tests without flagging them as manual.

## Commits & PRs

Short imperative subjects under ~72 chars. PRs: describe the user-visible change, list test commands run, note backend assumptions, attach screenshots/recordings for UI changes.

## Do not commit

Model weights, `~/gemma4-audit.jsonl`, uploaded media, `.venv/`, `__pycache__/`, `.pytest_cache/`, secrets/`.env`. (`.gitignore` covers the generated ones.)
