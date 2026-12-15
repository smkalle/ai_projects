"""The products the shop sells: `mart.shop_catalog`, loaded from the warehouse into memory.

The shop reads the table once (read-only, then closes the connection), and again whenever the
pipeline writes a new manifest, so it never holds a lock the pipeline's rebuild would need.
Prices are in minor units (pence), as UCP requires. Search is a plain token match over titles,
ranked by how much each product sold: good enough for 3,000-odd gift-shop products.
"""

from __future__ import annotations

import base64
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import duckdb

from ..ontology import load as load_ontology
from ..ontology.export import instance_iri
from .trust import CATALOG_FQN, CATALOG_MODEL

_SMALL = {"a", "an", "and", "of", "the", "in", "on", "for", "with", "to", "or", "by"}
_TOKEN = re.compile(r"[a-z0-9]+")


def title_case(s: str) -> str:
    """'SET OF 3 CAKE TINS PANTRY DESIGN' -> 'Set of 3 Cake Tins Pantry Design'."""
    words = s.strip().lower().split()
    return " ".join(w if (i and w in _SMALL) else w[:1].upper() + w[1:] for i, w in enumerate(words))


def slug(s: str) -> str:
    return "-".join(_TOKEN.findall(s.lower()))


@dataclass(frozen=True)
class Product:
    sku: str
    title: str
    price: int  # minor units
    currency: str
    units_sold_180d: int
    orders_180d: int

    @property
    def tokens(self) -> frozenset[str]:
        return frozenset(_TOKEN.findall(self.title.lower())) | {self.sku.lower()}


class Catalog:
    def __init__(self, warehouse: Path | str, base_url: str, watch: Path | str | None = None):
        self.warehouse, self.base_url = Path(warehouse), base_url.rstrip("/")
        self.watch = Path(watch) if watch else None
        self._by_sku: dict[str, Product] = {}
        self._ranked: list[Product] = []
        self._loaded_mtime: float | None = None
        self._lock = threading.Lock()
        self.loaded_at: float | None = None
        self.error: str | None = None

    # ------------------------------------------------------------------ loading
    def load(self, retries: int = 5) -> int:
        for attempt in range(retries):
            try:
                con = duckdb.connect(str(self.warehouse), read_only=True)
                try:
                    rows = con.execute(
                        f"SELECT sku, title, list_price_minor, currency, units_sold_180d, orders_180d "
                        f"FROM {CATALOG_MODEL} ORDER BY units_sold_180d DESC, sku").fetchall()
                finally:
                    con.close()
                break
            except duckdb.IOException as e:  # the pipeline is rebuilding: try again shortly
                if attempt == retries - 1:
                    self.error = str(e).splitlines()[0]
                    raise
                time.sleep(0.2 * (attempt + 1))
        products = [Product(str(r[0]), title_case(r[1]), int(r[2]), r[3], int(r[4]), int(r[5])) for r in rows]
        with self._lock:
            self._ranked = products
            self._by_sku = {p.sku.upper(): p for p in products}
            self.loaded_at, self.error = time.time(), None
            self._loaded_mtime = self._mtime()
        return len(products)

    def _mtime(self) -> float | None:
        return self.watch.stat().st_mtime if self.watch and self.watch.exists() else None

    def refresh_if_changed(self) -> bool:
        if self.watch and self._mtime() != self._loaded_mtime:
            try:
                self.load()
                return True
            except duckdb.Error:
                return False
        return False

    # ------------------------------------------------------------------ queries
    def __len__(self) -> int:
        return len(self._ranked)

    def get(self, product_id: str) -> Product | None:
        return self._by_sku.get(str(product_id).strip().upper())

    def search(self, query: str = "", limit: int = 10, cursor: str | None = None,
               price_min: int | None = None, price_max: int | None = None) -> tuple[list[Product], int, str | None]:
        """Products whose titles contain every query word, best sellers first."""
        words = set(_TOKEN.findall((query or "").lower()))
        hits = [p for p in self._ranked
                if words <= p.tokens or (words and all(any(t.startswith(w) for t in p.tokens) for w in words))]
        if price_min is not None:
            hits = [p for p in hits if p.price >= price_min]
        if price_max is not None:
            hits = [p for p in hits if p.price <= price_max]
        start = _decode(cursor)
        page = hits[start:start + limit]
        nxt = _encode(start + limit) if start + limit < len(hits) else None
        return page, len(hits), nxt

    # ------------------------------------------------------------------ UCP shapes
    def to_ucp(self, p: Product, available: bool = True, trusted: bool = True) -> dict:
        price = {"amount": p.price, "currency": p.currency}
        description = {"plain": f"{p.title}. Sold {p.units_sold_180d:,} units on {p.orders_180d:,} orders "
                                f"in the last 180 days of sales."}
        status = "in_stock" if available else "out_of_stock"
        return {
            "id": p.sku,
            "handle": slug(p.title),
            "title": p.title,
            "description": description,
            "url": f"{self.base_url}/products/{p.sku}",
            "price_range": {"min": price, "max": price},
            "variants": [{
                "id": p.sku, "sku": p.sku, "title": p.title, "description": description, "price": price,
                "availability": {"available": available, "status": status},
            }],
            "metadata": {
                # Where this product's data comes from, so an agent can check it in the catalog.
                "data_source": CATALOG_FQN, "data_trusted": trusted, "owner": "commerce-team",
                "units_sold_180d": p.units_sold_180d,
                # What it is in the platform's ontology (docs/ONTOLOGY.md): the offer, and the
                # product it is for, as the IRIs the knowledge graph uses
                "ontology_class": load_ontology().iri("eco:Offer"),
                "ontology_iri": self.iri(p),
                "product_iri": self.product_iri(p),
            },
        }

    @staticmethod
    def iri(p: Product) -> str:
        return instance_iri(load_ontology(), "eco:Offer", (p.sku,))

    @staticmethod
    def product_iri(p: Product) -> str:
        return instance_iri(load_ontology(), "eco:SalesProduct", (p.sku,))

    def to_jsonld(self, p: Product, available: bool = True) -> dict:
        """schema.org markup for the product page, from the ontology's alignments: eco:SalesProduct
        is a schema:Product, eco:Offer a schema:Offer, eco:listPrice (pence) is schema:price (pounds)."""
        onto = load_ontology()
        return {
            "@context": "https://schema.org",
            "@type": onto.schema_type("eco:SalesProduct"),
            "@id": self.product_iri(p),
            "additionalType": onto.iri("eco:SalesProduct"),
            "name": p.title,
            "sku": p.sku,
            "url": f"{self.base_url}/products/{p.sku}",
            "offers": {
                "@type": onto.schema_type("eco:Offer"),
                "@id": self.iri(p),
                "additionalType": onto.iri("eco:Offer"),
                "price": f"{p.price / 100:.2f}",
                "priceCurrency": p.currency,
                "availability": "https://schema.org/" + ("InStock" if available else "OutOfStock"),
                "url": f"{self.base_url}/products/{p.sku}",
            },
        }


def _encode(offset: int) -> str:
    return base64.urlsafe_b64encode(f"o:{offset}".encode()).decode().rstrip("=")


def _decode(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        return max(0, int(raw.removeprefix("o:")))
    except (ValueError, UnicodeDecodeError):
        return 0
