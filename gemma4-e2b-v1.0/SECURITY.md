# Security Policy

This app is designed for local-first model use. By default the UI server binds to `127.0.0.1` and accepts requests from local browser origins.

## Local Exposure

Only bind to a network interface when you need LAN access:

```bash
HOST=0.0.0.0 API_TOKEN="$(openssl rand -hex 16)" python server.py
```

When `API_TOKEN` is set, `/api/*` endpoints require `Authorization: Bearer <token>`. The browser UI prompts for the token and stores it in `sessionStorage`.

## Sensitive Data

- Do not commit model weights, prompts containing private data, generated audit logs, uploads, or `.env` files.
- Audit events are written to `~/gemma4-audit.jsonl`.
- Uploaded images and audio are converted to base64 for model requests; treat them as sensitive local data.

## Reporting Issues

Open a GitHub issue with reproduction steps, affected endpoint or file, and whether the server was exposed beyond localhost. Do not include secrets, private prompts, or uploaded media in the issue.
