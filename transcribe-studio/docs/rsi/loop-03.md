# Loop 03 — cancel, timeouts, actionable errors

**Theme:** a long request must be stoppable, and a failure must tell the user
what to do next instead of printing a status code.

## What changed

- `extension/lib/errors.js` (new, shared, pure): maps 400/401/413/429/5xx, network
  drops, and aborts into `{ message, hint, retryable }`, plus `isRetryable`.
  Served to the web form as `/assets/errors.js`.
- **Cancel** button appears while a request is in flight and aborts it via
  `AbortController`; focus returns to Transcribe afterwards. A user cancel is
  reported as "Cancelled. The file is still loaded." — not as an error.
- **20-minute ceiling** aborts a wedged request and explains the limit.
- **Try again** appears for retryable failures (network, 429, 5xx) and reuses the
  loaded file.
- **Hint line** under the actions shows the next step plus a link to the docs.
- Token failures open Credentials and move focus to the token (or submit).
- `start()` is re-entrancy guarded, so double submits cannot race.

## Verification

```
$ npm test
ℹ tests 49  pass 49  fail 0
```

Seven new unit tests cover the mapper: 401 not retryable, 413 points at WAV,
429 retryable, 5xx keeps the message, 400 keeps the proxy's hint, network drop
blames reachability, abort reads as cancellation. `tests/ui.test.js` asserts the
abort plumbing and that errors route through the mapper; `verify` checks the new
asset, the cancel/retry markup and the asset list on the live surface.

Manual: sample → no key → the error names the missing key and links docs, with
no Try again (correct: retrying cannot help). With a key, Cancel is visible
during the request and stops the spinner immediately.

## Findings fed forward

- The mapper is the natural place to add error-class docs anchors once
  `/docs#troubleshooting` exists (loop 06).
- The proxy still accepts a stalled connection for up to 20 minutes; that is
  loop 04's job, not the client's.
- Cancel is client-side only. The proxy still finishes its upstream call, which
  is acceptable for a single-user tool but must be stated in the docs.

## Sign-off

- [x] Unit tests for every error class.
- [x] Cancel/retry/limits wired and asserted.
- [x] Live verify green (10/10).
