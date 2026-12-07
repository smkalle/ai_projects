# Security

## Reporting

Open an issue at <https://github.com/smkalle/ai_projects/issues> or, for
anything sensitive, contact the maintainer directly through GitHub
([@smkalle](https://github.com/smkalle)).

## Credentials

ANA's booking frontend is a public client: the bearer token, `key` and `secret`
are shipped inside the JavaScript bundle every visitor downloads from
`booking.ana.co.jp`. They are not user secrets — they cannot read or modify a
customer account and only authorise anonymous fare shopping — but they are not
a public API contract either, and ANA rotates them.

**No credentials are stored in this repository.** Supply them at runtime:

```bash
export ANA_AUTH_TOKEN=...
export ANA_KEY=...
export ANA_SECRET=...
export ANA_LOCALE=en-AU    # optional
```

To refresh them, load `https://booking.ana.co.jp`, open the JS bundle, and grep
for `Authorization`, `key` and `secret`. A rotation breaks fare search until the
environment is updated. Never commit the values: the pre-commit hook rejects
API keys, and `.env` is gitignored.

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
