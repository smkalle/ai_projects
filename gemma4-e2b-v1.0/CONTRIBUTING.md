# Contributing

Thanks for improving Gemma 4 E2B Local Studio. Keep changes small, tested, and local-first.

## Development Setup

```bash
cd gemma4-e2b-app
python -m pip install -r requirements.txt
python server.py
```

Start either `llama-server` on `:8081` or Ollama on `:11434` for live model testing. Unit tests mock model backends and do not require either service.

## Test Requirements

```bash
cd gemma4-e2b-app
python -m pytest test_server.py -q
python -m py_compile server.py test_server.py
```

For UI changes, also confirm the browser flow manually at `http://127.0.0.1:8000`.

## Code Guidelines

- Keep `server.py` FastAPI-compatible with Python 3.9+.
- Keep `ui.html` self-contained; do not add a frontend build step unless the project is intentionally restructured.
- Mock `server.get_backend` and `server.httpx.AsyncClient` in tests.
- Do not commit model files, audit logs, uploads, virtual environments, or generated caches.

## Pull Requests

Use short imperative titles, describe the user-visible change, list verification commands, and include screenshots or recordings for UI changes.
