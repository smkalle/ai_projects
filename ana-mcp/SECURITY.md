# Security

## Reporting

Open an issue at <https://github.com/smkalle/ai_projects/issues> or, for
anything sensitive, contact the maintainer directly through GitHub
([@smkalle](https://github.com/smkalle)).

## Credentials in this repo

`docs/ANA_API.md` and `mcp/server.py` contain a bearer token, `key` and `secret`
used by ANA's booking frontend.

**These are not secrets.** They are shipped inside the JavaScript bundle every
visitor downloads from `booking.ana.co.jp`, which makes them public client
credentials — the equivalent of a publishable API key. They cannot be used to
read or modify a customer account; they only authorise anonymous fare shopping.

They are included so the project works with zero configuration. If you would
rather not rely on them, override every value:

```bash
export ANA_AUTH_TOKEN=...
export ANA_KEY=...
export ANA_SECRET=...
export ANA_LOCALE=en-AU
```

To refresh them, load `https://booking.ana.co.jp`, open the JS bundle, and grep
for `Authorization`, `key` and `secret`. ANA may rotate them at any time; a
rotation breaks fare search until they are updated.

## What this project stores

Nothing about you. The only on-disk state is a cache of public data:

| Path | Contents |
|---|---|
| `~/.local/share/ana-mcp/cache/locations.json` | place → ANA location code |
| `~/.local/share/ana-mcp/cache/fx.json` | JPY exchange rates, 6 h TTL |

No bookings, passengers, payment data or ANA account credentials are handled —
the tool only reads published fare inventory. It cannot book, cancel or pay.

## Handling fares responsibly

This is an unofficial client. Keep request rates low (the default pacing is
~1 request/second) and do not use it for scraping at scale, resale of data, or
automated booking. Respect ANA's terms of service and any applicable law.
Fares and availability are ANA's; always confirm on ana.co.jp before purchase.
