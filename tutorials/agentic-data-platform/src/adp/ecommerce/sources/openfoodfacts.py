"""Open Food Facts: an open, crowd-sourced product catalog.

Licence: database under the Open Database License (ODbL 1.0); product images under CC BY-SA.
If you publish a database derived from it, it must also be under the ODbL, with attribution to
Open Food Facts. See https://world.openfoodfacts.org/terms-of-use

The demo pulls a few hundred products per category through the public search API, filtered to
products sold in one country. The API allows about 10 searches a minute, so requests are spaced
out, and every page is cached on disk so reruns make no requests. Open Food Facts asks clients
to send a User-Agent that names the app and a contact: set OFF_USER_AGENT to do that.
"""

from __future__ import annotations

import json
import os
import time
import warnings
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pyarrow as pa
import pyarrow.parquet as pq

API = "https://world.openfoodfacts.org/api/v2/search"
LICENSE = "ODbL 1.0"
CITATION = "Open Food Facts contributors, https://world.openfoodfacts.org (ODbL 1.0)"
RAW_FILE = "off_products.parquet"
DEFAULT_CATEGORIES = ("breakfast-cereals", "chocolates", "biscuits", "teas", "coffees",
                      "pastas", "olive-oils", "cheeses")
FIELDS = ("code,product_name,generic_name,brands,categories_tags,nutriscore_grade,nova_group,"
          "quantity,countries_tags,labels_tags,image_front_small_url,ingredients_text,"
          "last_modified_t")
SECONDS_BETWEEN_SEARCHES = 6.5

SCHEMA = pa.schema([
    ("code", pa.string()), ("product_name", pa.string()), ("generic_name", pa.string()),
    ("brands", pa.string()), ("categories_tags", pa.list_(pa.string())),
    ("nutriscore_grade", pa.string()), ("nova_group", pa.int8()), ("quantity", pa.string()),
    ("countries_tags", pa.list_(pa.string())), ("labels_tags", pa.list_(pa.string())),
    ("image_url", pa.string()), ("ingredients_text", pa.string()),
    ("last_modified", pa.timestamp("s")), ("search_category", pa.string()),
])


def _user_agent() -> str:
    return os.environ.get("OFF_USER_AGENT", "adp-ecommerce-demo/0.1 (tutorial)")


def _get_with_retry(client: httpx.Client, params: dict, attempts: int = 5) -> httpx.Response:
    """The public API answers 429/503 when busy: back off and try again."""
    for attempt in range(attempts):
        try:
            r = client.get(API, params=params)
        except httpx.TransportError:
            if attempt == attempts - 1:
                raise
        else:
            busy = r.status_code in (429, 502, 503, 504)
            if not busy and r.is_success:
                try:
                    r.json()  # a busy server sometimes answers 200 with an HTML page
                    return r
                except ValueError:
                    busy = True
            if not busy or attempt == attempts - 1:
                r.raise_for_status()
                raise RuntimeError(f"Open Food Facts returned non-JSON for {params}")
        time.sleep(min(60, SECONDS_BETWEEN_SEARCHES * 2 ** attempt))
    raise AssertionError("unreachable")


def search_pages(cache: Path, categories=DEFAULT_CATEGORIES, country: str = "united-kingdom",
                 pages: int = 1, page_size: int = 100, client: httpx.Client | None = None):
    """Yield (category, page JSON), from the cache when present."""
    cache.mkdir(parents=True, exist_ok=True)
    client = client or httpx.Client(headers={"User-Agent": _user_agent()}, timeout=60)
    last = 0.0
    for category in categories:
        for page in range(1, pages + 1):
            path = cache / f"{country}_{category}_{page_size}_{page}.json"
            if not path.exists():
                wait = SECONDS_BETWEEN_SEARCHES - (time.monotonic() - last)
                if last and wait > 0:
                    time.sleep(wait)
                params = {"categories_tags_en": category, "countries_tags_en": country,
                          "fields": FIELDS, "page": page, "page_size": page_size,
                          "sort_by": "unique_scans_n"}
                r = _get_with_retry(client, params)
                last = time.monotonic()
                path.write_text(r.text)
            body = json.loads(path.read_text())
            if page == 1 and not body.get("count"):
                warnings.warn(f"Open Food Facts: no products for category {category!r} in {country!r}",
                              stacklevel=2)
            yield category, body


def to_table(pages) -> pa.Table:
    rows, seen = [], set()
    for category, body in pages:
        for p in body.get("products", []):
            code = p.get("code")
            if not code or code in seen:  # a product can match several categories
                continue
            seen.add(code)
            nova = p.get("nova_group")
            ts = p.get("last_modified_t")
            rows.append({
                "code": code,
                "product_name": (p.get("product_name") or "").strip() or None,
                "generic_name": (p.get("generic_name") or "").strip() or None,
                "brands": (p.get("brands") or "").strip() or None,
                "categories_tags": p.get("categories_tags") or [],
                "nutriscore_grade": p.get("nutriscore_grade"),
                "nova_group": int(nova) if nova not in (None, "") else None,
                "quantity": p.get("quantity") or None,
                "countries_tags": p.get("countries_tags") or [],
                "labels_tags": p.get("labels_tags") or [],
                "image_url": p.get("image_front_small_url"),
                "ingredients_text": (p.get("ingredients_text") or "").strip() or None,
                "last_modified": datetime.fromtimestamp(ts, UTC).replace(tzinfo=None) if ts else None,
                "search_category": category,
            })
    return pa.Table.from_pylist(rows, schema=SCHEMA)


def fetch(cache: Path, raw: Path, categories=DEFAULT_CATEGORIES, country: str = "united-kingdom",
          pages: int = 1) -> Path:
    out = raw / RAW_FILE
    table = to_table(search_pages(cache / "openfoodfacts", categories, country, pages))
    pq.write_table(table, out, compression="zstd")
    return out
