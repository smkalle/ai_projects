# Loop 08 — sample integrity gate

**Theme:** the bundled clips are load-bearing for demos; a broken manifest or
missing file must be caught before it reaches the UI.

## What changed

- `scripts/check-samples.js` (new): validates `index.json` and every
  referenced file. Checks IDs, uniqueness, file existence and size (< 1 MB),
  reference transcript length, language code, duration > 0, and source
  attribution (dataset, URL, CC0 licence). Exit code is non-zero on any
  problem; `--json` for CI. Runs in ~30 ms.
- `/health` now carries `samples: { ok, checkedAt, detail }`, refreshed every
  5 minutes. The form's `/health` polling already surfaces it; the extension
  can read it too.
- `npm run check:samples` — one-command gate. Added to `package.json`.
- Unit tests: happy path passes; a fixture with a missing file fails as
  expected. The test uses a custom `--index` to isolate the failure.

## Verification

```
$ npm test
ℹ tests 67  pass 67  fail 0

$ npm run check:samples
OK  5 samples, 2 sources

$ npm run verify -- --no-tests
...
PASS  GET /health describes the proxy — ok, auth on, 2 models, samples ok
13/13 checks passed
```

Manual: break a file name in `index.json` → `check:samples` exits 1 with a
clear message; fix it → passes.

## Findings fed forward

- The gate is fast enough to run on every deploy, and the 5-minute refresh on
  `/health` catches drift if someone edits the manifest without restarting.
- The checker is pure Node with no deps; it could be called from a pre-commit
  hook or a GitHub Action without adding complexity.
- The extension's popup doesn't yet read `samples.ok` — loop 09 will add it.

## Sign-off

- [x] Checker validates every field that the UI trusts.
- [x] Wired into `/health` with a timestamp so the UI can decide freshness.
- [x] Unit tests cover pass and fail paths.
- [x] `verify` includes the samples gate.
