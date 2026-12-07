# ANA Booking API — reverse-engineered specification

> **Status:** unofficial. This describes ANA's public booking frontend and the API
> that frontend calls. The paths, credentials and payload shapes were recovered
> from the client JavaScript bundle served by `booking.ana.co.jp`. ANA may change
> or rotate any of it without notice. There is no support contract.

## 1. Hosts

| Host | Role | Reachable? |
|---|---|---|
| `booking.ana.co.jp` | Official React SPA (OpenJaw "Digital Experience") | yes |
| `api.oms.ana.co.jp` | Backend serving that SPA | yes |
| `aswbe.ana.co.jp` | Legacy booking app (`/webapps/reservation/…`) | **blocked by ANA's WAF** for many networks; do not rely on it |

Base path: `https://api.oms.ana.co.jp/t/ana.co.jp`

| Context | Version | Purpose |
|---|---|---|
| `/tRetailAPI` | 2.72.0 | Fare shopping, combined pricing, bookings |
| `/LocationAPI` | 2.14.0 | Place ⇄ IATA ⇄ ANA `LOCATION_ID` resolution |

## 2. Authentication

ANA's SPA is a public client, so its credentials ship inside the JS bundle every
visitor downloads. They are not user secrets, but they are not a public API
contract either: ANA rotates them, and they are deliberately **not** stored in
this repository. Export them before running anything that talks to ANA:

```bash
export ANA_AUTH_TOKEN="..."   # JS bundle: search for "Authorization"
export ANA_KEY="..."          # JS bundle: request header "key"
export ANA_SECRET="..."       # JS bundle: request header "secret"
export ANA_LOCALE="en-AU"     # optional, defaults to en-AU
```

Requests are then sent as:

```http
Authorization: Bearer $ANA_AUTH_TOKEN
Accept-Language: en-AU
Content-Type: application/json
key: $ANA_KEY
secret: $ANA_SECRET
```

- `Accept-Language` is **required**. `en-US` returns `Unsupported Locale`; `en-AU`
  and other supported locales work.
- The `key` / `secret` headers are accepted but not always required.
- No cookie or CSRF token is needed for shopping endpoints.
- Refreshing the credentials: load `booking.ana.co.jp`, open the JS bundle, and
  grep for `Authorization`, `key` and `secret`. Never commit the values — they
  are read from the environment only.

## 3. Location API

### `GET /LocationAPI/locations`

Resolve free text or a code to ANA identifiers. Every fare search needs the
internal `code`, not the IATA code.

| Param | Example | Notes |
|---|---|---|
| `searchString` | `Delhi`, `NRT`, `Tokyo` | required |
| `limit` | `10` | |
| `searchableOnly` | `true` | |
| `productTypes` | `FLIGHT` | |

Response:

```json
{
  "locations": [
    {
      "name": "New Delhi",
      "iataCode": "DEL",
      "code": "CitIn28NewDe200",
      "type": "CITY",
      "city": { "name": "New Delhi" }
    },
    {
      "name": "Delhi (DEL)",
      "iataCode": "DEL",
      "code": "AirIn28Delhi732",
      "type": "AIRPORT",
      "city": { "name": "New Delhi" }
    }
  ],
  "totalResults": 2
}
```

`type` is one of `CITY`, `AIRPORT`, `NEIGHBOURHOOD`.

**Important:** a 3-letter `searchString` does *not* prioritise exact IATA matches
(`DEL` returns Del Rio, Ciudad Del Este, …). Request a large `limit` (≈30) and
filter for `iataCode == query` yourself. Address-like names resolve cleanly.

Prefer a `CITY` code for "all airports in the city" (e.g. `CitJp35Tokyo628`
covers Haneda **and** Narita) and an `AIRPORT` code to pin one airport
(`AirJp35Tokyo120` = Narita).

## 4. Fare shopping — by bound

The active flow. `REACT_APP_FLIGHT_SELLING_FLOW` is `byBound`; the `all` flow is
disabled server-side.

### 4.1 Create a result set

`POST /tRetailAPI/flightFareShopping/perBound/resultSets`

```json
{
  "cabinClass": "ECONOMY",
  "currencyCode": "AUD",
  "bounds": [
    {
      "departureDate": "2026-12-25",
      "origin":      { "locationByCode": { "code": "CitIn28NewDe200", "context": "LOCATION_ID" } },
      "destination": { "locationByCode": { "code": "AirJp35Tokyo120", "context": "LOCATION_ID" } }
    }
  ],
  "passengerCounts": [
    { "passengerType": "ADT", "count": 1 },
    { "passengerType": "CHD", "count": 0 },
    { "passengerType": "INF", "count": 0 },
    { "passengerType": "BNN", "count": 0 }
  ]
}
```

- `cabinClass`: `ECONOMY` | `PREMIUM_ECONOMY` | `BUSINESS` | `FIRST` | `ANY`
- `passengerType`: `ADT` (adult), `CHD` (child), `INF` (infant), `BNN` (infant
  in seat), `YTH` (youth)
- Round trip = **two `bounds` in the same request**, outbound first. Do not send
  two separate searches if you want a through-fare.
- `currencyCode` is effectively ignored — see §7.

Response `201 Created`:

```json
{
  "id": "31ab45de-addf-…",
  "totalResults": 1,
  "leadPassengerType": "ADT",
  "boundSummaries": [
    { "id": 1, "origin": { "iataCode": "DEL" }, "destination": { "iataCode": "NRT" },
      "departureDate": "2026-12-25", "totalBoundFlightOptionResults": 1 }
  ],
  "filters": { "departureTimePerBoundRange": [ … ], "connectionsPerBound": [ … ] },
  "hasMorePaymentOptions": false,
  "sorts": [ … ]
}
```

The `id` is short-lived. Do not persist it.

### 4.2 Fetch the result set

`GET /tRetailAPI/flightFareShopping/perBound/resultSets/{id}`

Returns (≈10 KB for one itinerary):

```json
{
  "fareGroups": [
    { "id": "440001", "name": "ECO I STANDARD 2F", "code": "ECOSTD", "recommended": false },
    { "id": "440002", "name": "ECO I FULLFLEX 2F", "code": "ECOFULFLX", "recommended": true }
  ],
  "flightSegments": [
    {
      "id": "430001",
      "departure": { "iataCode": "DEL", "terminal": "3", "dateTime": "2026-12-25T11:00:00" },
      "arrival":   { "iataCode": "BKK", "dateTime": "2026-12-25T16:30:00" },
      "duration": "04:00",
      "equipmentType": "32Q",
      "marketingAirlineInfo": { "airlineCode": "NH", "flightNumber": "5946" },
      "operatingAirlineInfo": { "airlineCode": "TG", "flightNumber": "324" }
    }
  ],
  "boundFlightOptions": [
    {
      "id": "1.420001",
      "boundId": 1,
      "duration": "17:35",
      "dateChange": 1,
      "departure": { "iataCode": "DEL", "dateTime": "2026-12-25T11:00:00" },
      "arrival":   { "iataCode": "NRT", "dateTime": "2026-12-26T08:05:00" },
      "boundSegmentIds": [
        { "id": "430001", "connection": { "iataCode": "BKK", "duration": "07:40" } },
        { "id": "430002" }
      ],
      "marketingAirlines": [ { "airlineCode": "NH" } ],
      "operatingAirlines": [ { "airlineCode": "TG" }, { "airlineCode": "NQ" } ]
    }
  ],
  "boundFlightPriceOptions": [
    {
      "boundFlightOptionId": "1.420001",
      "fareGroupSummary": {
        "lowestPrice": [ { "id": "1.420001.440001.1", "type": "CASH",
                           "total": { "cash": { "amount": 327020, "currencyCode": "JPY" } } } ]
      },
      "fareGroupOptions": [
        {
          "id": "1.420001.440001",
          "fareGroupCode": "ECOSTD",
          "combinable": true,
          "paymentOptions": [
            {
              "priceOptions": [
                {
                  "id": "1.420001.440001.1.421000",
                  "priceSummary": {
                    "prepay": {
                      "base": { "cash": { "amount": 274300, "currencyCode": "JPY" } },
                      "taxesFeesChargesTotal": { "cash": { "amount": 52720, "currencyCode": "JPY" } },
                      "total": { "cash": { "amount": 327020, "currencyCode": "JPY" } }
                    },
                    "total": { "cash": { "amount": 327020, "currencyCode": "JPY" } }
                  },
                  "fareInfos": [ { "flightSegmentId": "430001", "passengerType": "ADT",
                                   "rbd": "B", "cabinClass": "Y", "seatsLeft": 4 } ]
                }
              ]
            }
          ]
        }
      ]
    }
  ]
}
```

Key relationships:

- `boundFlightOptions[].id` ↔ `boundFlightPriceOptions[].boundFlightOptionId`
- `boundSegmentIds[].id` ↔ `flightSegments[].id`
- `fareGroupOptions[].id` = `{boundFlightOptionId}.{fareGroupId}`
- `priceOptions[].id` = `{fareGroupOptionId}.{sequence}.{priceOptionId}`
- `fareGroupOptions[].fareGroupCode` ↔ `fareGroups[].code`
- Price lives at `priceSummary.total.cash`, split into
  `prepay.base.cash` + `prepay.taxesFeesChargesTotal.cash`.

### 4.3 Criteria echo

`GET /tRetailAPI/flightFareShopping/perBound/resultSets/{id}/criteria` → the
parsed request (`passengerCounts`, `currencyCode`, `cabinClass`, `bounds`).

## 5. Round-trip combined pricing

A one-way search returns per-leg fares. A round-trip search returns a `resultSet`
whose `boundFlightPriceOptions` are per bound, but the **authoritative round-trip
price** comes from combined selections.

`POST /tRetailAPI/flightFareShopping/perBound/resultSets/{id}/combinedSelections/paymentOptions`

```json
{
  "selectedOptionIds":  ["1.420001", "2.420002"],
  "fareGroupOptionIds": ["1.420001.440001", "2.420002.440001"]
}
```

- `selectedOptionIds`: one `boundFlightOptionId` per bound, in bound order.
- `fareGroupOptionIds`: the matching `fareGroupOptions[].id`, same order.
- Response `201` carries a new `id`.

`GET …/combinedSelections/paymentOptions/{id}` returns:

```json
{
  "combinedFlightPriceOptions": [
    {
      "perBoundFlightOptions": [ { "boundId": 1, "boundFlightOptionId": "1.420001" },
                                 { "boundId": 2, "boundFlightOptionId": "2.420002" } ],
      "combinedPriceOptions": [
        {
          "id": "411000",
          "total":  { "cash": { "amount": 380360, "currencyCode": "JPY" } },
          "prepay": {
            "base": { "cash": { "amount": 285000, "currencyCode": "JPY" } },
            "taxesFeesChargesTotal": { "cash": { "amount": 95360, "currencyCode": "JPY" } }
          },
          "fareInfos": [ { "flightSegmentId": "430001", "rbd": "B", "seatsLeft": 4 } ],
          "priceBreakdowns": [ { "passengerType": "ADT", "quantity": 1, "price": { … } } ]
        }
      ]
    }
  ]
}
```

**Behaviour worth knowing:** the endpoint returns *every* combinable fare
construction for the chosen itinerary pair — typically 5–9 `combinedPriceOptions`
spanning different fare-code mixes — regardless of which `fareGroupOptionIds` you
submitted. Individual options are **not labelled with a fare code**, so report the
ladder of totals and the minimum; do not invent a code→total mapping.

**Why it matters:** two one-ways DEL→NRT and NRT→DEL priced ¥327,020 + ¥294,800
(¥621,820) while the combined round trip for the same flights was **¥380,360**.
Always quote the combined figure for a return.

## 6. Other endpoints

| Method | Path | Purpose | Observed |
|---|---|---|---|
| POST | `/tRetailAPI/flightFareShopping/all/resultSets` | alternate flow | `400` (flow disabled) |
| GET | `/tRetailAPI/bookings/{bookingId}/products/{productId}` | retrieve product | `400` without a real booking |
| GET | `…/products/{productId}/flight/fareRules` | fare rules | `400` without a real booking |
| GET | `…/products/{productId}/flight/specialRequests` | SSRs | `400` |
| POST | `…/products/{productId}/flight/ticketing/openTicket` | issue ticket | — |
| GET | `…/products/{productId}/flight/crossSell/availability` | cross-sell | — |
| GET | `/tRetailAPI/bookings/{id}/flight/seats/resultSets/{resultSetId}` | seat map | — |
| — | `event/resultSets…` | hotel/ticket products | — |

`400` on a route means "exists, needs a valid body/ids", `405` means "wrong
method", not "missing".

## 7. Currency

Every response quoted **JPY**, whatever `currencyCode` was requested. `AUD` and
`USD` requests still returned JPY; `INR` returned no results at all. Convert
client-side and label the result as approximate.

## 8. Rate limiting

The edge returns **HTTP 403** under bursts (not 429). Space calls by ~1 s, retry
403/429/5xx with exponential backoff, and keep parallel calls to 1.

**A default `Python-urllib/x.y` User-Agent is rejected with 403 outright**, even
on the first request. Send any explicit User-Agent (`curl`'s default, a browser
string, or a custom product token) and the same call succeeds. This is a WAF
rule, not rate limiting — do not confuse the two when debugging.

`hasMorePaymentOptions` and `sorts` are independent of throttling.

## 9. Error envelope

```json
{ "apiErrors": [ { "errorCode": "OJ-04-0036",
                   "userMessage": "Result set ID does not exist or has expired",
                   "field": "resultSetId" } ] }
```

| Code | Meaning |
|---|---|
| `OJ-01-0060` | malformed request |
| `OJ-01-0078` | missing/empty required field (e.g. `selectedOptionIds`) |
| `OJ-01-0961` | bad id format (`fareGroupOptionIds`) |
| `OJ-04-0036` | result set expired or unknown |

## 10. Verification recipe

```bash
TOK=$ANA_AUTH_TOKEN
B=https://api.oms.ana.co.jp/t/ana.co.jp

# 1. resolve a place
curl -s "$B/LocationAPI/locations?searchString=Delhi&limit=10&searchableOnly=true&productTypes=FLIGHT" \
  -H "Authorization: Bearer $TOK" -H "Accept-Language: en-AU" | jq '.locations[] | {name, iataCode, code, type}'

# 2. create a result set
curl -s -X POST "$B/tRetailAPI/flightFareShopping/perBound/resultSets" \
  -H "Authorization: Bearer $TOK" -H "Accept-Language: en-AU" -H "Content-Type: application/json" \
  -d '{"cabinClass":"ECONOMY","currencyCode":"AUD",
       "bounds":[{"departureDate":"2026-12-25",
         "origin":{"locationByCode":{"code":"CitIn28NewDe200","context":"LOCATION_ID"}},
         "destination":{"locationByCode":{"code":"AirJp35Tokyo120","context":"LOCATION_ID"}}}],
       "passengerCounts":[{"passengerType":"ADT","count":1}]}'

# 3. fetch it
curl -s "$B/tRetailAPI/flightFareShopping/perBound/resultSets/<id>" \
  -H "Authorization: Bearer $TOK" -H "Accept-Language: en-AU" \
  | jq '.boundFlightPriceOptions[0].fareGroupOptions[].fareGroupCode'
```

Or just run `python3 cli/ana.py selftest`, which asserts the invariants in this
document against the live API.
