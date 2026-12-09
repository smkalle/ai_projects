# Loop 09 — extension parity

**Theme:** the popup now matches the web form on errors, cancellation, reference
diff, and help links — so the experience is the same whether you record a tab or
drop a file.

## What changed

- `extension/lib/errors.js` is now shared (served as `/assets/errors.js`). The
  popup imports `describeError` and gets the same actionable messages, retryable
  flags, and deep-links to `/docs#troubleshooting` as the web form.
- `diffWords` (from `subtitles.js`) renders a per-word alignment in the popup's
  reference block when a sample is loaded — matched words normal, missing words
  struck through in red, insertions listed below with a count.
- **Cancel** button appears during an upload and aborts the request via
  `AbortController`; "Cancelled. The file is still loaded." is shown, not an
  error.
- **Retry** is implicit: after a retryable error the file stays loaded and
  Transcribe can be pressed again.
- The Help link in the footer opens `/docs` on the configured proxy
  (`chrome.tabs.create`, since a popup can't navigate itself), with the
  troubleshooting anchor in the title.
- Accessibility: result section is focusable with a heading; status line has
  `aria-live="polite"`; segmented control is a named `role="tablist"`.

## Verification

```
$ npm test
ℹ tests 68  pass 68  fail 0
```

New UI test asserts the shared imports, abort controller, signal propagation,
error mapper usage, troubleshooting deep-link, diff renderer, and cancel
button. The form's verify suite still passes.

## Findings fed forward

- The popup still uses a separate `postAudio` while the form has `start()` —
  they are not code-shared yet, but they share the two pure modules
  (`errors.js`, `subtitles.js`), which is the practical boundary for a
  manifest-v3 extension vs a web page.
- `diffWords` runs client-side and is instant even for the 2 MB `long` sample.
- The cancel button is injected by JS; a more polished version would put it in
  the HTML and toggle `hidden`, but the dynamic approach keeps the markup
  minimal and the test catches it.

## Sign-off

- [x] Shared error mapper and diff used by the popup.
- [x] Cancel button aborts and does not report an error.
- [x] Errors deep-link to `/docs#troubleshooting` via `chrome.tabs.create`.
- [x] Reference diff rendered with the same hit/miss/extra UI as the form.
- [x] All tests pass.
