# Repository Guidelines

## Project Structure & Module Organization

This repository packages a local Gemma 4 E2B studio. The runnable app lives in `gemma4-e2b-app/`: `server.py` is the FastAPI backend, `ui.html` is the single-file browser UI, and `requirements.txt` lists runtime dependencies. `gemma4-e2b-app/test_server.py` contains the endpoint and payload-builder test suite. Helper patch scripts (`patch-ui-stats.py`, `patch-mobile-sidebar.py`) should remain small, one-purpose maintenance utilities. CLI and benchmark assets are under `gemma4-e2b-app/cli-tester/`. Top-level `install.sh`, `install.bat`, `README.md`, and `MANIFEST.txt` support distribution.

## Build, Test, and Development Commands

Run app commands from `gemma4-e2b-app/`.

```bash
pip install -r requirements.txt
python server.py
```

This starts the FastAPI UI proxy on `http://localhost:8000`. Start either `llama-server` on port `8081` or Ollama on port `11434` first for live model responses.

```bash
BACKEND=ollama python server.py
LLAMA_SERVER_URL=http://127.0.0.1:8081 BACKEND=llama python server.py
pytest test_server.py -v
pytest test_server.py -v -k status
```

Use the backend environment variables to force local integration behavior. Tests mock external HTTP calls, so they do not require a model process.

## Coding Style & Naming Conventions

Use Python 3.9+ and keep backend code compatible with the existing FastAPI and Pydantic style. Follow 4-space indentation, snake_case for functions and variables, PascalCase for Pydantic models, and uppercase names for environment-derived constants such as `MODEL_NAME`. Prefer explicit endpoint names and small helper functions like `_build_llama_payload`. Keep frontend changes in `ui.html` self-contained unless a real build system is introduced.

## Testing Guidelines

Add pytest tests in `test_server.py` or split into `test_*.py` files if the suite grows. Name test classes by behavior area, such as `TestPayloadBuilders`, and test functions with `test_` plus the expected behavior. Mock network calls to llama.cpp and Ollama unless you are deliberately documenting a manual integration check. For coverage runs, install `pytest-cov` and use `pytest test_server.py --cov=server`.

## Commit & Pull Request Guidelines

Recent history uses short imperative commit subjects, for example `Add Rubber Ducky dashboard` and `Add agent evals console tutorial`. Keep subjects direct and under about 72 characters. Pull requests should describe the user-visible change, list test commands run, mention backend assumptions, and include screenshots or recordings for UI changes.

## Security & Configuration Tips

Do not commit model files, generated audit logs, uploaded media, or local secrets. Configure runtime behavior through environment variables such as `BACKEND`, `LLAMA_SERVER_URL`, `OLLAMA_URL`, `MODEL_NAME`, `HOST`, `PORT`, `API_TOKEN`, `CORS_ORIGINS`, `MAX_IMAGE_MB`, `MAX_AUDIO_MB`, and `MAX_AUDIO_SECONDS`.
