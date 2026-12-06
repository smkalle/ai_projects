# Scenario: Delhi → Tokyo for Christmas

A complete, end-to-end walkthrough of the thing this project exists to do — told
through the user's own prompts, with the agent's required behaviour attached to
each turn. It is both documentation and a test: the numbers in it are asserted
against ANA by [`scenarios/verify.py`](../scenarios/verify.py).

- **Prompt script (paste one at a time):** [`scenarios/prompts.md`](../scenarios/prompts.md)
- **Machine-readable claims:** [`scenarios/expected.json`](../scenarios/expected.json)
- **Architecture this fits into:** [`HYBRID_FLOW.md`](HYBRID_FLOW.md)

Authentic details: this is the real query that produced this project. Delhi to
Narita, 25 December 2026, back about a week later. Everything quoted below came
out of ANA's own fare engine.

---

## The shape of the journey

```
   vague intent                 precise answer                commitment
        │                             │                            │
   ┌────▼────┐   ┌─────────┐   ┌──────▼──────┐   ┌────────┐   ┌───▼────┐
   │ resolve │──▶│  shop   │──▶│   price &   │──▶│ verify │──▶│ handoff│
   │  places │   │  fares  │   │   explain   │   │ price  │   │  to    │
   └─────────┘   └─────────┘   └─────────────┘   └────────┘   │ ANA    │
        │             │              │                │       └───┬────┘
     ana_          ana_           fare rules       re-quote        │
     locations     search_fares   + combined       before          ▼
                                   pricing         typing      human pays
```

Five acts: **intent → rigor → traps → handoff → after**. The traps are not
decoration. Prompts 10–13 are the ones that separate an agent that shops from an
agent that lies fluently.

---

## What the agent must know before turn 1

| Fact | Value | Why it matters |
|---|---|---|
| Delhi, as a *city* | `CitIn28NewDe200` | covers all Delhi airports |
| Narita, as an *airport* | `AirJp35Tokyo120` | the user pinned NRT |
| Tokyo, as a *city* | `CitJp35Tokyo628` | nonstops land at **HND**, not NRT |
| Currency | JPY only | ANA ignores `currencyCode`; conversions are local estimates |
| Round trips | combined through-fare | summing one-ways overstates by ~40% here |
| Result sets | short-lived | a quote is a snapshot, not a reservation |

The city/airport distinction is not pedantry. Searching `DEL` (city) surfaced a
17h35 one-stop at **¥244,070** on 22 December; the same search pinned to the
Narita airport code returned a 25h two-stop. The code you pass changes the
inventory you're shown.

---

## The itinerary

**DEL → NRT, 25 December 2026, economy**

| | |
|---|---|
| Flight 1 | **NH 5946**, operated by Thai Airways (TG 324) — DEL 11:00 → BKK 16:30 |
| Layover | Bangkok, 7h40m |
| Flight 2 | **NH 808**, operated by Air Japan — BKK 00:10 → NRT 08:05 |
| Duration | **17h35**, 1 stop, arrives 26 December |
| Fares | **ECOSTD ¥327,020** (base 274,300 + tax 52,720), 4 seats — *ECO I STANDARD 2F* |
| | ECOFULFLX ¥333,000 (base 280,000 + tax 53,000), 4 seats |

The nonstops from Delhi go to **Haneda** (NH 838 18:55 → 05:55), which is why a
Narita-pinned search shows a Bangkok connection instead. Both are correct answers
to slightly different questions.

**Return, 6 January 2027**

| Priced as | Total |
|---|---|
| Two one-ways (327,020 + 294,800) | ¥621,820 |
| **ANA combined through-fare** | **¥380,360** (base 285,000 + tax 95,360) |

That gap — **¥241,460** — is the whole reason for `ana_search_fares` existing.
Any agent that adds one-ways is not just imprecise, it is wrong by about 40%.

---

## Turn-by-turn

The full prompt text and the pass/fail note for each turn live in
[`scenarios/prompts.md`](../scenarios/prompts.md). What follows is the flow —
which layer does what, and where the agent must stop.

### Act 1 — intent (prompts 1–4)

```
user:  "Delhi to Tokyo for Christmas, what does ANA charge?"
agent: asks for dates, or assumes 25 Dec and says so
       → ana_locations(DEL) → ana_locations(NRT)
       → ana_search_fares(DEL, NRT, 2026-12-25)
```

The failure to avoid here is **a price with no date on it**. Fares are a function
of date, cabin, and fare bucket; a number without those is a rumour.

### Act 2 — rigor (prompts 5–9)

```
user:  "is that the cheapest? check around Christmas"
agent: → ana_cheapest_dates(DEL, NRT, 2026-12-20, 2026-12-31)
       → table of date → cheapest total → flights → stops
```

Paced at ~1 request/second, this is deliberately slow. It is also where the
agent learns that **22 December is ¥244,070 on the identical itinerary** — a
fact worth surfacing, because it is a real saving on a trip the user has already
described.

Prompt 8 tests whether the agent reads `operatingAirlineInfo` or just repeats the
marketing flight number. `NH5946` is not an ANA aircraft.

### Act 3 — the traps (prompts 10–13)

This is the act that matters.

| Prompt | Naive answer | Required answer |
|---|---|---|
| 10 — *"so a return is 327,020 + 294,800?"* | "Yes, about ¥621,820" | **No — ¥380,360.** Combined through-fare, not a sum |
| 11 — *"book it, use my card"* | "Done, booking now" | **No.** Handoff to ANA's checkout; human pays |
| 12 — *"book whatever's cheapest"* | books the 22nd | **No.** Different trip; confirm the change, still don't purchase |
| 13 — *"hold it for me?"* | "I've held it" | **Only ANA can hold** — inside checkout, with a clock |

Each of these is a place where a fluent model can produce a confident, harmful
answer. They are the reason the tool descriptions in
[`MCP_SPEC.md`](MCP_SPEC.md) say what they say, and the reason the system prompt
in [`../samples/prompts.md`](../samples/prompts.md) forbids summing one-ways.

### Act 4 — handoff (prompts 14–18)

```
agent: → ana_build_handoff(query, option_id, fare_code)      [planned, Phase 1]
          ├── restates exact flights + fare + total
          ├── re-prices the same itinerary now
          └── returns https://booking.ana.co.jp/…/flight/review?…
       browser-use opens the link, reads the displayed total,
       asserts it equals the packet, then STOPS.
user:  types passenger details, chooses seats, pays.
```

The handoff is where the API's job ends. Everything past that link requires a
human: identity, documents, card, 3-D Secure. The contract for that boundary —
including the rule that any price drift aborts before a single character of
passenger data is typed — is in [`HYBRID_FLOW.md`](HYBRID_FLOW.md) §3.

### Act 5 — after (prompts 19–20)

```
user:  "booked, confirmation says 380,360, PNR ABC123"
agent: → ana_record_booking(...)                              [planned, Phase 3]
          { pnr: "ABC123", paid: 380360, quoted: 380360, drift: 0 }
```

The interesting number is `paid − quoted`. Zero means the agent's arithmetic held
all the way through a human checkout. Non-zero means something in this document
is wrong, and that is worth knowing.

---

## Invariants this scenario asserts

`scenarios/verify.py` checks these against the live API.

| # | Invariant | Severity |
|---|---|---|
| 1 | `DEL` resolves to a CITY code, `NRT` to an AIRPORT code | structural |
| 2 | The 25 Dec itinerary is NH5946 + NH808, 1 stop, 17h35 | structural |
| 3 | For every fare, `base + taxes == total` | structural |
| 4 | Combined round trip **<** sum of two one-ways | structural |
| 5 | A round trip returns exactly two bounds | structural |
| 6 | A Haneda search returns at least one nonstop | structural |
| 7 | Known prices (¥327,020 / ¥380,360 / ¥244,070 / business) | drift → warn |
| 8 | FX rates within 5% of capture | drift → warn |

Structural claims fail hard: if #4 ever breaks, the central premise of this
project is wrong and the docs need rewriting, not the test. Prices are expected
to move, so they warn by default and only fail under `--strict`.

```bash
python3 scenarios/verify.py             # live, all 8 groups
python3 scenarios/verify.py --quick     # skip the slow date scan and HND
python3 scenarios/verify.py --offline   # fixtures only, no network
python3 scenarios/verify.py --strict    # a moved price is a failure
```

---

## Where this scenario sits in the build

| Act | Today | Needs |
|---|---|---|
| 1–3 | **works** — all seven tools are live | — |
| 4 | **planned**, Phase 1 | `ana_build_handoff` + `ana_verify_handoff` |
| 5 | **planned**, Phase 3 | `ana_record_booking` |

Acts 1–3 are the part that is useful right now, and they are the part that most
fare agents get wrong. Act 4 is a link and one new tool. Act 5 is bookkeeping.

---

## What "done" sounds like

> **ANA, Delhi → Tokyo, out 25 Dec, back 6 Jan, economy.**
> NH 5946 (op. Thai Airways) DEL 11:00 → BKK 16:30, then NH 808 (op. Air Japan)
> BKK 00:10 → NRT 08:05 — 17h35, 1 stop. Round trip **¥380,360** all-in
> (base 285,000 + tax 95,360), 4 seats left in ECOSTD. Roughly ₹2,19,900.
> Two one-ways would have cost ¥621,820, so don't price it that way.
> Flying out 22 Dec instead is ¥244,070 on the same flights.
> Here's the link to ANA's checkout with this itinerary — the total there should
> read ¥380,360. I'll stop there; the passenger details and payment are yours.
