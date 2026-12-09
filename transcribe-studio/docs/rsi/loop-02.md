# Loop 02 — accessibility

**Theme:** a keyboard-only or screen-reader user should get through the form
without guessing.

## What changed

- **Skip link** to `#main`, with the card made programmatically focusable.
- **File input** is now visually hidden instead of `display:none`, so it stays in
  the tab order; focus is drawn on the whole drop zone via `:focus-within`, and
  the input is described by the format/size hint.
- **Segmented control** is a named group (`role="group"`), and the focused radio
  paints a ring on its label.
- **Busy state**: the form gets `aria-busy="true"` for the duration of a request.
- **Result focus**: after a transcript arrives, focus moves to the result region
  (which has a heading for screen readers) instead of only scrolling.
- **Focus rings** everywhere (`:focus-visible`), including the docs page.
- **Reduced motion** is honoured.
- Screen-reader-only utility class added; nothing is hidden from sighted users.

## Verification

```
$ npm test
ℹ tests 41  pass 41  fail 0
```

New test asserts the skip link, focusable main, described file input, named
mode group, focusable result, atomic live status, the scripted busy flag, and
the three focus/reduced-motion CSS rules.

```
$ npm run verify -- --no-tests
PASS  GET / serves the form — 200, CSP, docs link, skip link, no inline JS
...
10/10 checks passed
```

Manual: tab order is skip link → help → file input → model → language →
verbatim/clean → timestamps → credentials → Transcribe. Every stop shows a ring.
The file input still opens the picker with Enter and with a click on the drop
zone (label association unchanged).

## Findings fed forward

- The status line is already `role="status"`; when loop 03 adds retry/cancel
  buttons they must not steal focus mid-request.
- `aria-busy` is set on the form but the individual controls stay enabled — that
  is intentional (changing the next request's options is harmless), and it is
  worth stating in the docs.

## Sign-off

- [x] Keyboard path verified by tab order and focus styles.
- [x] Automated assertions in `tests/ui.test.js` and `scripts/verify.js`.
- [x] No visual regression at 880 px.
