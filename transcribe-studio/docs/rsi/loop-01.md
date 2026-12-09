# Loop 01 — one-command verification

**Theme:** a repeatable health gate before changing anything.

## What changed

- `scripts/verify.js` — boots the offline Cohere mock and a real proxy on free
  ports, then checks the public surface: pages, CSP, assets, samples, health,
  auth, a real transcription, 404 shape, log hygiene, and a page-weight budget.
- `npm run verify` — the gate. `--no-tests` skips the unit-test phase when only
  the live surface is being probed.
- `docs/rsi/PLAN.md` — the ten loops, their acceptance criteria and the
  sign-off log.

## Verification

```
$ npm run verify
PASS  unit tests (node --test) — 40 passing
PASS  GET / serves the form — 200, CSP, docs link, no inline JS
PASS  GET /docs serves the learner guide — 11 KB
PASS  static assets have explicit types — 4 assets
PASS  samples are present, small and attributable — 5 clips under 1 MB
PASS  GET /health describes the proxy — ok, auth on, 2 models
PASS  POST /api/transcribe is closed without a token — 401 with a hint
PASS  POST /api/transcribe returns words with a token — 4 words, en
PASS  unknown routes return JSON with a hint — 404 JSON
PASS  request keys never reach the log — no key material in stdout/stderr
PASS  the form stays within a sane weight budget — 45 KB of HTML/CSS/JS

11/11 checks passed
```

## Findings fed forward

- The gate is the place to assert new behaviour; later loops add their checks
  here instead of relying on memory.
- 45 KB of HTML/CSS/JS leaves room; the budget is not the constraint.
- Nothing in the baseline is broken, so the next loops can be additive.

## Sign-off

- [x] Tests green (40).
- [x] Live surface verified.
- [x] Failure path proven (non-zero exit is wired to any failed check).
