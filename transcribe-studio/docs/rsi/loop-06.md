# Loop 06 — troubleshooting, linked from every error

**Theme:** errors say *what* happened; the docs now say *why* and *what next*,
and the form links straight to the matching row.

## What changed

- `/docs#troubleshooting` (new section): a table of every message the form can
  produce — missing proxy token, missing Cohere key, Cohere 401, 413, 429,
  unreachable proxy, Cohere 502, timestamps off, wrong language, client-side
  cancel, stale sample manifest — with cause and shortest fix. Ends with where to
  look (`/health`, the proxy log) and what the log line contains.
- TOC gains a Troubleshooting entry, so it is discoverable without an error.
- `uploader.js` now points error hints at `/docs#troubleshooting` instead of the
  docs front page, and the link text says "troubleshooting".
- `docs/troubleshooting.png` keeps the rendered table for the repo history.

## Verification

```
$ npm test
ℹ tests 58  pass 58  fail 0
```

`tests/server.test.js` asserts the section id and three representative rows;
`tests/ui.test.js` asserts the fragment URL; `verify` asserts the section is in
the served page. Screenshot at 880 px shows all eleven rows readable, links
styled, no overflow (the table is narrow enough at this width; narrower
viewports scroll the table wrapper already present in `docs.css`).

## Findings fed forward

- The table duplicates the proxy's hint strings by design: one is for a glance,
  one for diagnosis. They must be edited together; the test only guarantees the
  section exists, so loop 10's final sweep re-reads both.
- "Cancel keeps the proxy working" is now documented, closing the loop-03 note.
- The error link is a fragment, so it works with the strict `default-src 'none'`
  CSP — no script needed to scroll.

## Sign-off

- [x] Every error class has a row.
- [x] Errors deep-link to the section.
- [x] Section verified in the served HTML and by screenshot.
