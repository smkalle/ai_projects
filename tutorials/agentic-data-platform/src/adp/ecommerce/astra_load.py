"""Load the product catalog into Astra DB for semantic search (the operational plane).

Both sources go into one collection, `products`: Online Retail II stock items
(`_id` "uci:<stock code>") and Open Food Facts products (`_id` "off:<barcode>"). Each document
carries a `$vectorize` text, so Astra computes the embedding server-side with the collection's
vectorize provider. No embedding API key is needed in this code.

Only *trusted* source tables are loaded: the same trust gate the reports use.

Environment (written by infra/scripts/tf-to-env.sh): ASTRA_DB_API_ENDPOINT,
ASTRA_DB_APPLICATION_TOKEN, ASTRA_DB_KEYSPACE. The vectorize provider and model default to
Astra's built-in NVIDIA embedding; check which providers your database's region offers
(Astra portal → your database → Integrations) and override with ASTRA_VECTORIZE_PROVIDER and
ASTRA_VECTORIZE_MODEL. Not run against a live Astra database in this tutorial's CI: use
--dry-run to see the documents.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import duckdb

COLLECTION = "products"


def documents(con: duckdb.DuckDBPyConnection, include: set[str]) -> list[dict]:
    docs: list[dict] = []
    if "stg.products" in include:
        for code, desc, price, first, last in con.execute(
                "SELECT stock_code, description, typical_price, first_sold, last_sold FROM stg.products "
                "WHERE description IS NOT NULL ORDER BY stock_code").fetchall():
            docs.append({"_id": f"uci:{code}", "source": "online_retail_ii", "sku": code, "name": desc.title(),
                         "price_gbp": price, "first_sold": str(first), "last_sold": str(last),
                         "$vectorize": desc.lower()})
    if "stg.catalog_products" in include:
        for code, name, brand, cat, nutri, nova, organic, ingredients in con.execute(
                "SELECT product_code, name, brand, category, nutri_score, nova_group, is_organic, ingredients "
                "FROM stg.catalog_products ORDER BY product_code").fetchall():
            text = ". ".join(x for x in (name, brand, cat.replace("-", " "), (ingredients or "")[:500]) if x)
            docs.append({"_id": f"off:{code}", "source": "open_food_facts", "barcode": code, "name": name,
                         "brand": brand, "category": cat, "nutri_score": nutri, "nova_group": nova,
                         "is_organic": organic, "$vectorize": text})
    return docs


def collection(create: bool = True):
    from astrapy import DataAPIClient
    from astrapy.info import CollectionDefinition

    db = DataAPIClient().get_database(os.environ["ASTRA_DB_API_ENDPOINT"],
                                      token=os.environ["ASTRA_DB_APPLICATION_TOKEN"],
                                      keyspace=os.environ.get("ASTRA_DB_KEYSPACE"))
    if COLLECTION in db.list_collection_names() or not create:
        return db.get_collection(COLLECTION)
    definition = (CollectionDefinition.builder()
                  .with_vector_service(os.environ.get("ASTRA_VECTORIZE_PROVIDER", "nvidia"),
                                      os.environ.get("ASTRA_VECTORIZE_MODEL", "nvidia/nv-embedqa-e5-v5"))
                  .build())
    return db.create_collection(COLLECTION, definition=definition)


def load(docs: list[dict], dry_run: bool = False, dump_to: Path | None = None, log=print) -> int:
    if dump_to:
        with dump_to.open("w") as f:
            for d in docs:
                f.write(json.dumps(d, default=str) + "\n")
    if dry_run:
        log(f"  dry run: {len(docs)} documents" + (f" written to {dump_to}" if dump_to else ""))
        return len(docs)
    coll = collection()
    for source in sorted({d["source"] for d in docs}):
        coll.delete_many({"source": source})  # reload a source as a whole: idempotent
    coll.insert_many(docs, chunk_size=20, concurrency=4)
    log(f"  loaded {len(docs)} documents into {COLLECTION}")
    return len(docs)


def search(query: str, limit: int = 5, source: str | None = None) -> list[dict]:
    """Semantic product search: the tool an agent uses to find products by meaning."""
    coll = collection(create=False)
    cursor = coll.find({"source": source} if source else {}, sort={"$vectorize": query}, limit=limit,
                       projection={"$vectorize": False}, include_similarity=True)
    return list(cursor)
