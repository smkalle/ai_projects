# Scenarios

One coherent journey, documented twice: as **prompts a human types**, and as
**claims a machine checks**.

| File | Purpose |
|---|---|
| `prompts.md` | The 20-prompt script for Delhi → Tokyo in late January, with the required behaviour for each turn. Paste one at a time. |
| `expected.json` | The same journey as data: flights, durations, prices, invariants. Generated, never hand-edited. |
| `verify.py` | Replays it against ANA and compares. Structural claims fail hard; prices drift and only warn; a date ANA stopped selling reports `STALE`. |
| `capture.py` | Re-generates `expected.json` from live ANA when the capture ages out. |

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
      combined 236,980 < one-ways 435,100 (saving 198,120)
WARN  round-trip combined total
      expected 236980, got 248760 JPY (+11,780 / +5.0%)
```

Exit codes: `0` all good · `1` a structural claim broke · `2` error · `3` a
pinned date is no longer sold.

## Re-capture

A fare document rots. ANA stops selling a date, a bucket closes, a season turns
over. When `verify.py` reports `STALE`, do not edit numbers by hand — point the
capture at a date that still has inventory:

```bash
export ANA_AUTH_TOKEN=… ANA_KEY=… ANA_SECRET=…       # see ../SECURITY.md
python3 scenarios/capture.py --out 2027-01-24 --back 2027-01-31 \
                             --from 2027-01-17 --to 2027-01-31 --write
python3 scenarios/verify.py
```

It prints each step as it goes, picks the cheapest date in the scan window that
still flies the *same* itinerary, and writes every number it saw. Then update the
prose in [`../docs/SCENARIO.md`](../docs/SCENARIO.md) and
[`prompts.md`](prompts.md) to match — the two are checked against each other by
hand, and against ANA by `verify.py`.

## Why prompts and checks are separate

A prompt script proves an *agent* behaves. A price check proves the *document*
still tells the truth. They fail for different reasons and get fixed by different
people, so they live apart.
