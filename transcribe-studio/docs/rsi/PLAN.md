# RSI: ten improvement loops

Goal: raise `transcribe-studio` from "works in a demo" to "someone else can run it,
learn from it, and recover from failure without asking us". Each loop is
self-contained: implement → verify → sign off → write `loop-NN.md` → next.

"RSI" here means recursive self-improvement of the *product*, driven by the
previous loop's own findings — not a training loop.

## Rules used for every loop

1. One theme, one commit, no drive-by refactors.
2. Every behaviour change has a test, or a documented manual check if it is
   visual only.
3. `npm test` must stay green; failures are fixed, not skipped.
4. The live service is redeployed and re-checked after each push.
5. A loop is signed off only when its acceptance checks are written down with
   the result. Anything deferred is recorded in `loop-NN.md` and fed forward.

## The loops

| # | Theme | Why it is next | Acceptance (evidence) |
|---|-------|----------------|-----------------------|
| 01 | Baseline: one-command verification + loop log | We need a repeatable "is it healthy?" gate before changing anything | `npm run verify` runs tests and live route checks, exits non-zero on failure |
| 02 | Accessibility pass | The form is keyboard-reachable but has no skip link, no busy state, weak focus rings | Keyboard-only walkthrough; automated assertions on skip link, `aria-busy`, focus-visible styles |
| 03 | Cancel, timeouts, actionable errors | A 10-minute upload currently cannot be stopped, and errors only print text | Cancel button aborts; shared `describeError` maps 401/413/429/5xx/offline to next steps; unit tests |
| 04 | Proxy hardening | Public-by-tailnet endpoint with no rate limit, no request timeout, no 405 | 429 with `Retry-After`, 405 with `Allow`, body timeout, security headers, key never in logs |
| 05 | Mobile and narrow screens | Tailnet means phones; 390 px is the common case | 390 px screenshot with no horizontal scroll; touch targets ≥ 40 px; media-query tests |
| 06 | Troubleshooting docs, linked from errors | Errors tell you *what*, not *where to read more* | `/docs#troubleshooting` covers each error class; UI errors deep-link to it |
| 07 | Reference diff in the result | "94%" is a number; learners need to see *which* words differ | `diffWords` in `subtitles.js`, coloured diff in the reference block, unit tests incl. CJK |
| 08 | Sample integrity gate | Bundled clips are load-bearing for demos; a broken manifest is silent | `scripts/check-samples.js` validates ids, sizes, references, languages; wired into `/health` |
| 09 | Extension parity | The popup lags the web form: its own error text, no busy state, no docs on failure | Popup uses `describeError`, `aria-busy`, deep-links errors to `/docs#troubleshooting`; tests |
| 10 | Grand verification and release | Prove the whole thing, then hand a human a checklist | Full verify + budget + security sweep + 880/390 screenshots + `CHANGELOG` + human validation guide |

## Sign-off log

| Loop | Commit | Verify | Signed off |
|------|--------|--------|------------|
| 01 | | | |
| 02 | | | |
| 03 | | | |
| 04 | | | |
| 05 | | | |
| 06 | | | |
| 07 | | | |
| 08 | | | |
| 09 | | | |
| 10 | | | |
