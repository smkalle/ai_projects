"""The shop's operational state: checkout sessions, orders, idempotency keys and stock.

SQLite (in the standard library) keeps the demo to one file, data/ecommerce/shop.db. In the
platform's architecture this is operational data, so in production it belongs in the data
plane's operational store (Astra DB); the interface here is small on purpose.

Orders are also written as flat order lines, which the warehouse picks up as
`raw.shop_order_lines` (see adp.ecommerce.sources.shop_orders): agent purchases flow back into
the data platform with lineage, like any other source.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
PRAGMA journal_mode = WAL;
CREATE TABLE IF NOT EXISTS checkouts (
    id TEXT PRIMARY KEY, status TEXT NOT NULL, body TEXT NOT NULL, agent_profile TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY, checkout_id TEXT NOT NULL UNIQUE, body TEXT NOT NULL, agent_profile TEXT,
    created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS order_lines (
    order_id TEXT NOT NULL, checkout_id TEXT NOT NULL, line_item_id TEXT NOT NULL, sku TEXT NOT NULL,
    title TEXT, quantity INTEGER NOT NULL, unit_price_minor INTEGER NOT NULL,
    line_total_minor INTEGER NOT NULL, currency TEXT NOT NULL, ordered_at TEXT NOT NULL,
    agent_profile TEXT, ship_country TEXT, fulfillment_minor INTEGER, order_total_minor INTEGER,
    PRIMARY KEY (order_id, line_item_id));
CREATE TABLE IF NOT EXISTS idempotency (
    key TEXT NOT NULL, scope TEXT NOT NULL, request_hash TEXT NOT NULL, status_code INTEGER NOT NULL,
    response TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY (key, scope));
CREATE TABLE IF NOT EXISTS inventory (sku TEXT PRIMARY KEY, on_hand INTEGER NOT NULL);
"""

ORDER_LINE_COLUMNS = ("order_id", "checkout_id", "line_item_id", "sku", "title", "quantity",
                      "unit_price_minor", "line_total_minor", "currency", "ordered_at", "agent_profile",
                      "ship_country", "fulfillment_minor", "order_total_minor")


class Store:
    def __init__(self, path: Path | str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.con.executescript(SCHEMA)
        self.lock = threading.RLock()

    def close(self) -> None:
        self.con.close()

    @contextmanager
    def tx(self):
        """One transaction; the lock also serialises the shop's read-modify-write operations."""
        with self.lock:
            self.con.execute("BEGIN IMMEDIATE")
            try:
                yield self.con
            except BaseException:
                self.con.execute("ROLLBACK")
                raise
            self.con.execute("COMMIT")

    # ------------------------------------------------------------------ checkouts
    def get_checkout(self, cid: str) -> dict | None:
        with self.lock:
            row = self.con.execute("SELECT body FROM checkouts WHERE id = ?", [cid]).fetchone()
        return json.loads(row[0]) if row else None

    def put_checkout(self, c: dict, agent_profile: str | None, now: str, con=None) -> None:
        (con or self.con).execute(
            "INSERT INTO checkouts VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET "
            "status = excluded.status, body = excluded.body, updated_at = excluded.updated_at",
            [c["id"], c["status"], json.dumps(c), agent_profile, now, now, c.get("expires_at", "")])

    def checkout_owner(self, cid: str) -> str | None:
        with self.lock:
            row = self.con.execute("SELECT agent_profile FROM checkouts WHERE id = ?", [cid]).fetchone()
        return row[0] if row else None

    # ------------------------------------------------------------------ orders
    def put_order(self, order: dict, lines: list[dict], agent_profile: str | None, now: str, con) -> None:
        con.execute("INSERT INTO orders VALUES (?, ?, ?, ?, ?)",
                    [order["id"], order["checkout_id"], json.dumps(order), agent_profile, now])
        con.executemany(f"INSERT INTO order_lines VALUES ({', '.join('?' * len(ORDER_LINE_COLUMNS))})",
                        [[ln[c] for c in ORDER_LINE_COLUMNS] for ln in lines])

    def get_order(self, oid: str) -> dict | None:
        with self.lock:
            row = self.con.execute("SELECT body FROM orders WHERE id = ?", [oid]).fetchone()
        return json.loads(row[0]) if row else None

    def order_lines(self) -> list[tuple]:
        with self.lock:
            return self.con.execute(
                f"SELECT {', '.join(ORDER_LINE_COLUMNS)} FROM order_lines ORDER BY ordered_at, order_id, "
                "line_item_id").fetchall()

    # ------------------------------------------------------------------ stock
    def stock(self, sku: str, con=None) -> int | None:
        """Units on hand, or None when the shop does not track stock for this SKU."""
        c = con or self.con
        with self.lock:
            row = c.execute("SELECT on_hand FROM inventory WHERE sku = ?", [sku.upper()]).fetchone()
        return row[0] if row else None

    def set_stock(self, sku: str, on_hand: int | None) -> None:
        with self.tx() as con:
            if on_hand is None:
                con.execute("DELETE FROM inventory WHERE sku = ?", [sku.upper()])
            else:
                con.execute("INSERT INTO inventory VALUES (?, ?) ON CONFLICT (sku) DO UPDATE SET "
                            "on_hand = excluded.on_hand", [sku.upper(), on_hand])

    def take_stock(self, sku: str, qty: int, con) -> bool:
        """Decrement tracked stock; False when there is not enough. Untracked SKUs always succeed."""
        row = con.execute("SELECT on_hand FROM inventory WHERE sku = ?", [sku.upper()]).fetchone()
        if row is None:
            return True
        if row[0] < qty:
            return False
        con.execute("UPDATE inventory SET on_hand = on_hand - ? WHERE sku = ?", [qty, sku.upper()])
        return True

    # ------------------------------------------------------------------ idempotency
    def idempotent(self, key: str, scope: str) -> tuple[str, int, dict] | None:
        with self.lock:
            row = self.con.execute(
                "SELECT request_hash, status_code, response FROM idempotency WHERE key = ? AND scope = ?",
                [key, scope]).fetchone()
        return (row[0], row[1], json.loads(row[2])) if row else None

    def remember(self, key: str, scope: str, request_hash: str, status_code: int, response: dict,
                 now: str, con=None) -> None:
        (con or self.con).execute(
            "INSERT OR IGNORE INTO idempotency VALUES (?, ?, ?, ?, ?, ?)",
            [key, scope, request_hash, status_code, json.dumps(response), now])
