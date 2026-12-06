# Prompt cookbook

Prompts that map cleanly onto the four ANA tools, plus a system prompt that keeps
an agent from quoting fares wrongly.

## System prompt

```
You have access to ANA's own fare engine via the `ana` MCP tools.

Rules:
- Always quote the all-in total, and state that it is in JPY.
- For a return journey, use ana_search_fares with return_date and quote
  combined_lowest. Never add two one-way fares to price a round trip — ANA's
  combined through-fare is usually far cheaper.
- If the user wants another currency, call ana_fx (or pass convert_to) and mark
  the figure as approximate.
- Fares change and seat buckets are limited; say so when you report seats_left.
- If a call fails with HTTP 403, ANA is throttling. Wait and retry once; do not
  hammer it.
- combined_options on a round trip is an unlabelled price ladder. Report the
  ladder, never invent a fare code for a total.
```

## One-way

- `How much is ANA from Delhi to Tokyo Narita on 25 December 2026?`
- `ANA Delhi to Tokyo, business class, 25 Dec — cheapest available.`
- `Price ANA DEL→NRT on 22, 23 and 24 Dec and tell me which is cheapest.`
- `What's the shortest ANA option from Delhi to Tokyo on 25 Dec?`

## Round trip

- `ANA Delhi to Tokyo return, out 25 Dec 2026, back 6 Jan 2027.`
- `I want a week in Tokyo leaving 25 Dec — what does the return cost?`
- `Compare returning exactly a week later versus staying a bit longer.`

## Date scanning

- `Which days around Christmas are cheapest for ANA Delhi to Tokyo?`
- `Scan 20–31 Dec 2026 DEL→NRT and give me a table.`
- `Show me every date in January where ANA DEL→NRT is under 300,000 JPY.`

## Cabins and comparison

- `What does ANA business class cost DEL→NRT on 25 Dec?`
- `Premium economy vs economy for that same flight.`
- `Compare ANA economy and business for 25 Dec, and tell me the premium.`

## Entity resolution

- `Does ANA fly to Narita or Haneda from Delhi? Price both.`
- `Resolve "New Delhi" to ANA's code, then search 25 Dec to Tokyo.`

## Currency

- `Quote the whole thing in INR as well.`
- `What's that in USD? Remember ANA prices in JPY.`

## Things to expect from the tools

| Ask | Tool | Notes |
|---|---|---|
| Price a flight | `ana_search_fares` | One call, ~2 HTTP requests |
| Price a return | `ana_search_fares` + `return_date` | Adds 2 calls for the combined fare |
| Find cheap dates | `ana_cheapest_dates` | 2 calls per date; slow by design |
| "Is that Narita?" | `ana_locations` | Check `type`: CITY vs AIRPORT |
| "And in rupees?" | `ana_fx` | Approximate, from an FX API |
