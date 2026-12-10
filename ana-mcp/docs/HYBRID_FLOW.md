# Hybrid flow: MCP shops, browser commits

A plan for combining the `ana` MCP server (API) with a `browser-use` client
(real Chrome) so an agent can take a fare query all the way to a completed
booking — without ever touching the user's card.

Status: **phase 1 shipped, phase 2 deliberately not built.** Phases 1 and 3 are
live tools in [`MCP_SPEC.md`](MCP_SPEC.md) §4.6–4.8. Phase 0 was answered by
static analysis instead of a live capture session — see §5.0 — and its answer
removed the deep link the plan assumed. Phase 2 (server-side cart creation) is
paused: creating holds unattended is abusive, and the create-booking call is
still unmapped.

---

## 1. The architectural call

The two halves are not interchangeable, and pretending otherwise is how these
projects fail.

| | API (`api.oms.ana.co.jp`) | Browser (`booking.ana.co.jp`) |
|---|---|---|
| Search, pricing, fare rules, availability | Excellent — fast, structured, deterministic | Slow, brittle, screenshot-shaped |
| Fare ladder / combined round-trip pricing | Accurate, already solved | Only as good as the DOM |
| Login, passenger PII, documents | Not available | Only place it exists |
| Seat / baggage add-ons | Partly (seat resultSets exist) | Visual, needs a human eye |
| Payment, 3-D Secure, captcha | Out of scope | Only place it can happen |
| Anti-bot posture | Tolerated for read-only shopping | Designed to be used by a browser |

So the split is:

> **The API spends ANA's time. The human spends their money.**

Concretely: MCP owns *shopping* (find it, price it, prove the price). Browser owns
*commitment* (who is flying, what they're paying with, the final click).

## 2. What the SPA already gives us

Extracted from the served bundles, the frontend is route-based with a server-side
cart keyed by `bookingId`:

```
SEARCH HOMEPAGE      /                      {product} RESULTS PAGE   /flight/results
{product} DETAILS    /flight/details/...    {product} REVIEW PAGE    /flight/review
SHOPPING CART PAGE   /cart/:bookingId       CUSTOMERS DETAILS PAGE   /cart/:bookingId/...
PAYMENT PAGE         ...                    CONFIRMATION PAGE        ...
SEAT MAP             /cart/:bookingId/seat/*
MODIFY BOOKING       /modify/:bookingId/flight/*
CANCEL BOOKING       /cancel/:bookingId/flight/*
```

And in-cart API endpoints already exist:

```
POST/GET  bookings/{bookingId}/products/{type}
          bookings/{bookingId}/products/seat
          bookings/{bookingId}/flight/seats/resultSets[/{id}]
          bookings/{bookingId}/products/{type}/flight/fareRules
          bookings/{bookingId}/products/{type}/flight/specialRequests
          bookings/{bookingId}/products/{type}/flight/ticketing/openTicket
          bookings/{bookingId}/products/{type}/flight/crossSell/availability
```

Two things this tells us:

1. **A cart is a URL.** `/cart/<bookingId>` is addressable, so a handoff can be a
   link, not a screen-scraping ritual.
2. **Cart operations are a REST surface**, so the parts that don't need a human
   (create cart, attach a product) are plausibly automatable — *if* we can learn
   the create-booking call.

What we do **not** have yet: the request that creates a `bookingId`. It lives in
lazy-loaded chunks (`19360`, `88510`, `62828`, `10282`, …) that the results page
doesn't pull. That is the one real unknown, and it gates Phase 2.

## 3. The handoff contract

The failure mode of every hybrid agent is *silent divergence*: the agent quotes
¥236,980, the browser tab shows ¥261,000, nobody notices. So the handoff is an
explicit, re-verified object — not a string of text passed between tools.

```json
{
  "handoff_id": "h_20261206_7f3a",
  "created": "2026-12-06T15:40:00Z",
  "expires": "2026-12-06T15:55:00Z",
  "itinerary": [
    { "bound": 1, "flights": ["NH5946", "NH808"], "from": "DEL", "to": "NRT",
      "depart": "2026-12-25T11:00:00", "arrive": "2026-12-26T08:05:00",
      "stops": 1, "duration": "17:35" },
    { "bound": 2, "flights": ["NH837"], "from": "NRT", "to": "DEL", "...": "..." }
  ],
  "fare": { "code": "ECOSTD", "name": "ECO I STANDARD 2F",
            "total": { "amount": 380360, "currency": "JPY" },
            "base": 285000, "taxes": 95360, "seats_left": 4 },
  "handoff_url": "https://booking.ana.co.jp/…/flight/review?…",
  "origin_query": { "origin": "DEL", "destination": "NRT",
                    "departure_date": "2026-12-25", "return_date": "2027-01-06",
                    "cabin": "ECONOMY", "adults": 1 }
}
```

Rules:

- **Expiry is short** (15 min) because ANA's `resultSetId` is, and fares move.
- **Price is re-verified on open.** If drift > 0 or `seats_left` hit 0, abort,
  re-quote, and show the new number *before* any passenger data is typed.
- **The packet never contains PII.** Name, passport, DOB, card — all stay in the
  browser, typed by the human.
- **One packet per decision.** No cart is created until the human says so.

## 4. Stage map

| # | Stage | Owner | Mechanism | Note |
|---|---|---|---|---|
| 1 | Parse the request | agent | natural language | "a week in Tokyo from 25 Dec" |
| 2 | Resolve places | MCP | `ana_locations` | prefer CITY over AIRPORT |
| 3 | Shop fares | MCP | `ana_search_fares` | combined through-fare for returns |
| 4 | Explain the fare | MCP | `fareRules` endpoint | baggage, change, refund |
| 5 | Build handoff | MCP | `ana_build_handoff` *(new)* | packet + URL + re-quote |
| 6 | Open in browser | browser-use | `new_tab(handoff_url)` | user's own Chrome profile |
| 7 | Confirm on screen | browser-use | AX tree read | compares displayed total to packet |
| 8 | Create/enter cart | browser-use → maybe MCP | Phase 0 decides | see §5 |
| 9 | Passenger details | **human** | typed in browser | PII never transits MCP |
| 10 | Seat / bags | human, agent assists | `/cart/:id/seat/*` | optional |
| 11 | Payment | **human** | browser + 3DS | no automation, ever |
| 12 | Confirmation | browser-use | read page | PNR, ticket numbers, amount paid |
| 13 | Record | MCP | `ana_record_booking` *(new)* | reconcile quoted vs paid |
| 14 | Later: change/cancel | MCP + browser | `/modify`, `/cancel` routes | out of scope for v1 |

## 5. Phases

### Phase 0 — learn the checkout (the gate) — answered statically

The gate was four questions. Three of them were answerable from the bundles ANA
serves to every visitor, so no capture session was needed for them:

| Question | Answer | Evidence |
|---|---|---|
| 3. Are search criteria in the results URL? | **No.** | `URLSearchParams` occurs only inside the HTTP client; `location.search` never; the results reducer initialises `criteria: {}` |
| 2. Is a cart deep-linkable? | **Yes** — `/cart/:bookingId` is a route | route table in `products.*.js` |
| 4. Does a cart need session state? | **Almost certainly** — but unproven | cart operations are `bookings/{id}/…` REST calls the SPA makes with its own session |
| 1. What creates a `bookingId`? | **Unknown.** | the create call lives in lazily-loaded chunks (`19360`, `88510`, `62828`, …) the results page never requests |

The decisive one is #3: **there is no criteria deep link.** A handoff cannot be a
URL that opens "these flights, this fare". That killed the original Phase 1
design and replaced it with a replay script, which is what shipped.

#1 stays open. It needs either a CDP capture session or fetching the lazy chunks;
neither changes anything downstream until someone wants Phase 2.

**Decision rule applied:** with #3 dirty, the hybrid is "API shops and prices,
browser owns everything from search submission onward".

### Phase 1 — handoff packet + replay script — **shipped**

- `ana_build_handoff` freezes the quote: flights, fare, base/taxes, seats,
  fingerprint, 15-minute expiry, and a declarative replay script whose last step
  is `stop` before passenger details.
- `ana_verify_handoff` re-prices the exact itinerary and returns
  `ok | price_changed | seats_gone | itinerary_gone` with the drift.
- The script asserts the total on screen against the packet before anything is
  typed, and matches bounds by flight numbers and departure time rather than row
  position.

What this gives up: a one-click link. What it keeps: the guarantee that the
number the agent quoted is the number the browser shows.

### Phase 2 — cart pre-fill — **deliberately not built**

Creating a cart is creating a hold on inventory. Doing that unattended, on a
schedule or in a loop, is indistinguishable from abuse and is a good way to get
an account locked. It also needs the create-booking call (#1), which is still
unmapped. Parked until a human is in the loop for every cart.

### Phase 3 — confirmation and reconciliation — **shipped**

`ana_record_booking` takes the PNR and the amount actually paid, and reports
`reconciled` or `discrepancy` with the drift. Pure arithmetic: no network, no
storage, no passenger data. The interesting number is `paid − quoted`.

### Phase 2 — cart pre-fill (only if Phase 0 says go)

- `ana_create_cart(handoff_id)` → `{bookingId, cart_url, hold_expires}`.
- Browser opens the cart; human reviews, adds passengers, pays.
- Hard guardrails: one cart per handoff, explicit "this holds inventory" warning,
  automatic expiry notice, and no loop that creates carts to probe availability.

If Phase 0 says no, skip — don't build a browser macro that clicks "add to cart"
on a schedule; that's indistinguishable from a bot and is how accounts get locked.

### Phase 3 — confirmation and reconciliation

- After payment, browser-use reads the confirmation page; MCP returns
  `{pnr, ticket_numbers, amount_paid, currency, vs_quoted}`.
- The interesting number is `amount_paid - quoted_total`: if it's non-zero, the
  agent's own arithmetic was wrong somewhere, and that's a bug worth surfacing.

## 6. New tool surface

Existing tools stay exactly as they are (backwards compatible).

| Tool | Input | Output | Phase |
|---|---|---|---|
| `ana_build_handoff` | query + chosen option + fare code | handoff packet, URL, re-quote | 1 |
| `ana_verify_handoff` | handoff packet | drift, seats left, availability | 1 |
| `ana_create_cart` | handoff id | bookingId, cart URL, expiry | 2 |
| `ana_record_booking` | confirmation read | PNR, tickets, paid vs quoted | 3 |

`ana_checkout_brief` (human checklist: passport validity ≥ 6 months, visa,
baggage allowance, seat map link) is a nice-to-have and can be a prompt, not a
tool.

## 7. Failure modes

| Failure | Symptom | Mitigation |
|---|---|---|
| Price drift | browser total ≠ packet | `ana_verify_handoff` before typing; abort on any drift |
| Seat bucket sold out mid-flow | `seats_left` 0 | re-shop, offer next fare up, say what changed |
| Result set expired | `OJ-04-0036` | re-run search; never retry a dead id |
| Session/cookie loss | cart 401/redirect to search | hand back to human; do not silently re-login |
| WAF 403 | HTML error body | already handled: explicit UA, 1 rps, backoff |
| Captcha / bot check | human-verification page | stop, hand to human — never attempt to solve |
| 3-D Secure | bank challenge | human only |
| Time zone | "25 Dec" off by a day | all dates are local to the airport; state this |
| Duplicate booking | two carts, one payment | one handoff id, one cart, reconcile in Phase 3 |

## 8. Non-goals

- Automating payment, storing card data, or bypassing 3-D Secure.
- Solving captchas or defeating bot protection.
- Booking without a human pressing the final button.
- Bulk scraping, resale of fare data, or availability probing at scale.
- Storing passports, names, or account credentials in the MCP server or in notes.

## 9. Effort

| Phase | Effort | Risk |
|---|---|---|
| 0 — capture checkout | ~1 session | low (read-only, abandoned before details) |
| 1 — handoff + verify | ~1 day | low (no new endpoints) |
| 2 — cart pre-fill | 2–3 days | medium (session binding, unknown payloads) |
| 3 — confirmation | ~1 day | low |

Phase 1 is worth doing regardless of what Phase 0 finds.

## 10. What "done" looks like

> "ANA Delhi→Tokyo, out 24 Jan, back 31 Jan, economy, cheapest" →
> agent returns the itinerary with flight numbers, 17h35, 1 stop, **¥236,980
> all-in**, 4 seats left, and a handoff that drives ANA's own checkout to the
> same number — then stops and hands over to the human.

Everything past that link is the human's, by design.
