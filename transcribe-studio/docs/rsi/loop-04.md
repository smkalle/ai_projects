# Loop 04 — proxy hardening

**Theme:** the proxy now has limits and a browser-facing policy, not just a token.

## What changed

- **Rate limiting** (`server/ratelimit.js`, new): fixed-window limiter, default
  60 requests/minute per client. Clients are identified by a SHA-256 prefix of
  the proxy token (never the raw secret) or by IP when unauthenticated. 429
  carries `Retry-After`; the key table is pruned and hard-capped.
- **CORS policy**: only the extension (`chrome-extension://…`), same-origin
  pages and `ALLOWED_ORIGINS` receive `Access-Control-Allow-Origin`. A random
  website can no longer spend the proxy's Cohere key from a visitor's browser —
  relevant if `COHERE_API_KEY` lives on the server and `PROXY_TOKEN` is unset.
- **405 with `Allow`** for pages/assets/health and for non-POST API calls.
- **Request ceilings**: `REQUEST_TIMEOUT_MS` (120 s) on the server,
  `MAX_BODY_MB` (96) on the body, documented alongside `RATE_LIMIT`.
- **Security headers** on every response: `X-Content-Type-Options: nosniff`,
  `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`; CSP gains
  `frame-ancestors 'none'`.
- **413 fixed**: an oversized body used to destroy the socket before the error
  could be written. It now pauses the request, answers 413 with a hint, sends
  `Connection: close`, and only then tears the request down.
- `/health` reports `maxBodyMB` and `rateLimitPerMinute`.

## Verification

```
$ npm test
ℹ tests 57  pass 57  fail 0

$ npm run verify -- --no-tests
13/13 checks passed
```

New tests: limiter window/reset, independent keys, disabled mode, pruning; live
405s with `Allow`, closed CORS for `evil.example` and allowed for an extension
origin, a 2 MB body against a 1 MB test ceiling → 413 with a hint, and a
dedicated single-request proxy → second call 429 + numeric `Retry-After`.
The key still never appears in the log.

## Findings fed forward

- Rate limiting is per-process; a multi-instance deploy would need a shared
  store. Out of scope for a tailnet single-user proxy, and noted in the docs.
- `Retry-After` is computed from the current window, not a sliding average —
  honest enough for a ceiling, and tested.
- The client's 20-minute cap (loop 03) is now longer than the proxy's 120 s
  receive timeout, which is correct: the timeout covers the upload, not Cohere's
  processing.

## Sign-off

- [x] Limits and policy implemented and unit-tested.
- [x] Live checks include the failure paths, not only the happy path.
- [x] README and `.env.example` document every new knob.
