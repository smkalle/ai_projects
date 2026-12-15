"""A small offline stand-in for both open datasets: same raw schemas, same kinds of problems.

Use it for tests, CI and a first run without network access. Everything is generated from a
seed, so the output never changes. The problems it plants are the ones found in the real data
(numbers from the real files, profiled in docs/ECOMMERCE_DEMO.md):

- the two "sheets" overlap by a few days, as Online Retail II's do (22,523 rows there)
- exact duplicate lines inside a sheet (11,812 there)
- lines without a customer (22.8% there), cancellations (invoices starting with "C"),
  and service codes such as POST, M, D and BANK CHARGES mixed in with products
- stock codes that never have a description (355 there)
- catalog products with no name and non-normalised category tags
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from . import online_retail, openfoodfacts

LICENSE = "CC0 (generated)"

_WORDS = ["HEART", "LANTERN", "MUG", "CANDLE", "BUNTING", "TEA SET", "CUSHION", "CLOCK", "BAG",
          "BOWL", "PHOTO FRAME", "DOORMAT", "PARASOL", "COASTER", "JAR"]
_ADJ = ["WHITE", "PINK", "VINTAGE", "RED", "BLUE", "REGENCY", "JUMBO", "GLASS", "WOODEN", "RETRO"]
_COUNTRIES = ["United Kingdom"] * 12 + ["Germany", "France", "EIRE", "Netherlands", "Spain"]
_SERVICE = [("POST", "POSTAGE", 18.0), ("M", "Manual", 2.5), ("D", "Discount", -5.0),
            ("BANK CHARGES", "Bank Charges", 15.0), ("DOT", "DOTCOM POSTAGE", 9.5)]
_CATS = list(openfoodfacts.DEFAULT_CATEGORIES)


def online_retail_table(seed: int = 7, n_invoices: int = 900, n_products: int = 120) -> pa.Table:
    rnd = random.Random(seed)
    products = []
    for i in range(n_products):
        code = f"{20000 + i * 37}" + (rnd.choice(["", "", "", "A", "B"]))
        desc = None if i % 40 == 39 else f"{rnd.choice(_ADJ)} {rnd.choice(_WORDS)}"  # 3 never described
        products.append((code, desc, round(rnd.choice([0.85, 1.25, 1.65, 2.55, 3.75, 4.95, 7.95]), 2)))
    customers = [str(12000 + i) for i in range(160)]
    home = {c: rnd.choice(_COUNTRIES) for c in customers}

    cols = {name: [] for name in online_retail.SCHEMA.names}

    def add(sheet, row, invoice, code, desc, qty, ts, price, customer, country):
        for k, v in zip(cols, (invoice, code, desc, qty, ts, price, customer, country, sheet, row)):
            cols[k].append(v)

    start, switch = datetime(2009, 12, 1, 8), datetime(2010, 12, 1)
    lines = []
    for n in range(n_invoices):
        ts = start + timedelta(minutes=int(n * (2 * 365 * 24 * 60) / n_invoices) + rnd.randrange(30))
        customer = None if rnd.random() < 0.22 else rnd.choice(customers)
        country = home[customer] if customer else "United Kingdom"
        cancel = rnd.random() < 0.03
        invoice = ("C" if cancel else "") + str(489000 + n)
        for _ in range(rnd.randint(1, 8)):
            code, desc, price = rnd.choice(products)
            qty = rnd.choice([1, 2, 3, 4, 6, 12, 24])
            lines.append((invoice, code, desc, -qty if cancel else qty, ts, price, customer, country))
        if not cancel and rnd.random() < 0.15:
            code, desc, price = rnd.choice(_SERVICE)
            lines.append((invoice, code, desc, 1, ts, price, customer, country))
        if rnd.random() < 0.02:  # an exact duplicate line, as in the real file
            lines.append(lines[-1])

    rows = {"Year 2009-2010": 1, "Year 2010-2011": 1}
    for line in lines:
        ts = line[4]
        sheets = []
        if ts < switch + timedelta(days=9):
            sheets.append("Year 2009-2010")
        if ts >= switch:
            sheets.append("Year 2010-2011")  # 1-9 Dec 2010 lands in both sheets
        for sheet in sheets:
            rows[sheet] += 1
            add(sheet, rows[sheet], *line)
    return pa.Table.from_pydict(cols, schema=online_retail.SCHEMA)


def off_table(seed: int = 7, per_category: int = 20) -> pa.Table:
    rnd = random.Random(seed)
    brands = ["Hillcrest", "Oakmoor", "Brightfield", "Lark & Co", "Northvale"]
    rows = []
    for c, cat in enumerate(_CATS):
        for i in range(per_category):
            code = f"50{c:02d}{i:09d}"
            tags = ["en:groceries", f"en:{cat}"]
            if i % 9 == 0:
                tags.append("en:Snacks dulces")  # not normalised, as in the real catalog
            rows.append({
                "code": code,
                "product_name": None if i % 17 == 16 else f"{rnd.choice(brands)} {cat.replace('-', ' ')} {i}",
                "generic_name": None,
                "brands": rnd.choice(brands),
                "categories_tags": tags,
                "nutriscore_grade": rnd.choice(["a", "b", "c", "d", "e", "unknown"]),
                "nova_group": rnd.choice([1, 3, 4, None]),
                "quantity": rnd.choice(["250 g", "500 g", "1 l", "100g"]),
                "countries_tags": ["en:united-kingdom"],
                "labels_tags": rnd.sample(["en:organic", "en:vegan", "en:fair-trade", "en:no-gluten"], 1),
                "image_url": None,
                "ingredients_text": f"Ingredients of {cat.replace('-', ' ')} product {i}.",
                "last_modified": datetime(2025, 1, 1) + timedelta(days=c * 30 + i),
                "search_category": cat,
            })
    return pa.Table.from_pylist(rows, schema=openfoodfacts.SCHEMA)


def fetch(raw: Path, seed: int = 7) -> list[Path]:
    a = raw / online_retail.RAW_FILE
    b = raw / openfoodfacts.RAW_FILE
    pq.write_table(online_retail_table(seed), a)
    pq.write_table(off_table(seed), b)
    return [a, b]
