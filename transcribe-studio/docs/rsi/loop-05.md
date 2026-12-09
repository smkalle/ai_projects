# Loop 05 — mobile and narrow screens

**Theme:** the tailnet link gets opened on a phone; 390 px is the real target.

## What changed

- `scripts/audit-viewport.js` (new): headless Chromium over CDP at 390/768/1280,
  reporting horizontal overflow and controls smaller than 40 px. Zero deps.
  Run with `npm run audit:viewport -- <url>`.
- **Touch floors**: buttons, selects, summaries and password inputs get
  `min-height: 40px`; `@media (pointer: coarse)` lifts them to 44 px and grows
  the sample tiles, segmented control, player and word targets.
- **Phone layout**: `max-width: 400px` tightens body/card padding; the status
  line takes its own row; long file names wrap (`overflow-wrap: anywhere`) so a
  filename cannot force sideways scroll.
- Audit deliberately ignores inline text links and hidden chrome (pills, hints,
  footer) so it measures actual controls, not prose.

## Verification

Before (live, previous commit):

```
FAIL  390px — small targets: select#model 316x36, select#language 316x36, summary 314x36, button#submit 93x37
FAIL  768px — small targets: …
FAIL  1280px — small targets: …
```

After:

```
$ npm run audit:viewport -- http://127.0.0.1:8896/
PASS  390px — no overflow, targets >= 40px
PASS  768px — no overflow, targets >= 40px
PASS  1280px — no overflow, targets >= 40px
```

`npm test` — 58 pass. Screenshots at 390 px show the wrapped header, stacked
fields, 3+2 export buttons, and a complete transcript with no sideways scroll.

## Findings fed forward

- Autostarting a sample scrolls to the result (`scrollIntoView`), which is right
  for the user but means a screenshot at 390 px starts mid-page. Documentation
  shots must be taken without `#sample=…` or after scrolling to top.
- The audio element's displayed duration rounds 1.9 s down to `0:01`; that is
  the browser's formatting, not transcript data. Not worth intervening.
- Vertical rhythm on a phone is long before the result appears; the sticky-ish
  action bar is a possible later loop, but it would cost scroll space.

## Sign-off

- [x] Three viewports audited with zero overflow.
- [x] Controls meet the 40 px floor (44 px on coarse pointers).
- [x] Phone screenshot reviewed.
