# Scenarios

One coherent journey, documented twice: as **prompts a human types**, and as
**claims a machine checks**.

| File | Purpose |
|---|---|
| `prompts.md` | The 20-prompt script for Delhi → Tokyo at Christmas, with the required behaviour for each turn. Paste one at a time. |
| `expected.json` | The same journey as data: flights, durations, prices, invariants. |
| `verify.py` | Replays it against ANA and compares. Structural claims fail hard; prices drift and only warn. |

The narrative version — stage map, trap prompts, handoff boundary — is
[`../docs/SCENARIO.md`](../docs/SCENARIO.md).

## Run the checks

```bash
python3 scenarios/verify.py             # live: locations, fares, round trip, dates, business, HND, FX
python3 scenarios/verify.py --quick     # live: skip the slow date scan and Haneda
python3 scenarios/verify.py --offline   # no network, captured fixtures only
python3 scenarios/verify.py --strict    # a moved price counts as a failure
```

It needs nothing but Python 3.10+ and a network connection (or `--offline`).
Output is one line per claim:

```
PASS  one-way flights
      NH5946 + NH808 (expected NH5946, NH808)
PASS  combined beats two one-ways
      combined 380,360 < one-ways 621,820 (saving 241,460)
WARN  round-trip combined total
      expected 380360, got 392140 JPY (+11,780 / +3.1%)
```

## Why prompts and checks are separate

A prompt script proves an *agent* behaves. A price check proves the *document*
still tells the truth. They fail for different reasons and get fixed by different
people, so they live apart.

`prompts.md` is for reviewing an agent — read the expected behaviour, run the
prompt, see whether it complies. `verify.py` is for CI and for the routine "are
these numbers still real?" question, and it can fail without any model in the
loop.

## Adapting it to another route

1. Copy `expected.json`, change origin/destination/dates.
2. Run `verify.py` and read what actually came back.
3. Update the values to match reality, and keep the structural invariants.
4. Rewrite `prompts.md` so the vague openers sound like a person, not a form.

Keep the traps (Act 3). They generalise to every route: never sum one-ways,
never take payment, never book a date the user didn't confirm, never promise a
hold.
