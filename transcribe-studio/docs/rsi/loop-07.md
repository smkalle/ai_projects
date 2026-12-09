# Loop 07 — reference diff in the result

**Theme:** "94% match" is a number; learners need to see *which* words differ.

## What changed

- `diffWords` (new in `extension/lib/subtitles.js`): LCS alignment of the reference
  against the hypothesis. Returns each reference token with a `matched` boolean,
  plus the words the model inserted. Uses the same tokenisation as `wordAccuracy`
  (character-level for unspaced CJK), so the percentage is identical.
- Reference block in the form now shows the diff: matched words in the default
  colour, missing words struck through in red, and a list of "heard but not in
  the reference" insertions. The score chip is replaced by a per-word percentage.
- Pure functions, so unit tests cover exact match, substitution, insertion,
  deletion, and CJK character-level parity with `wordAccuracy`.

## Verification

```
$ npm test
ℹ tests 65  pass 65  fail 0
```

New tests assert exact=100%, substitution marks both sides, insertions are extra
not missing, deletions are missing and lower the score, and CJK agrees with
`wordAccuracy`. UI test asserts the diff container, score element, extra
container, and the hit/miss styling rules.

Manual: open the form with `#sample=short` — the reference shows "the poet is
the man of metaphor" with the substituted word struck through and the insertion
listed.

## Findings fed forward

- The diff stays pure (no DOM), so it can be reused by the extension popup and
  the CLI when they get parity (loop 09).
- The extra-words list truncates at 12 items; a "N more" suffix keeps the UI
  compact but honest.
- The reference block is already `details`; opening it on a phone pushes the
  transcript down, which is correct for a collapsible deep-dive.

## Sign-off

- [x] `diffWords` exported, tested, parity with `wordAccuracy`.
- [x] Visual diff rendered in the form, styled for both spaced and CJK text.
- [x] All tests pass.
