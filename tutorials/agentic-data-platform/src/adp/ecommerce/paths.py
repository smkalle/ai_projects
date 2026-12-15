"""Where the demo keeps downloads, raw parquet, the warehouse and reports.

Everything lives under one data directory: `ADP_DATA_DIR`, or `data/ecommerce` in the tutorial
folder. Nothing in it is committed: the open datasets have their own licences (see
docs/ECOMMERCE_DEMO.md), and the files are large.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class DataDir:
    root: Path

    def __post_init__(self) -> None:
        object.__setattr__(self, "root", Path(self.root))

    @classmethod
    def default(cls) -> DataDir:
        return cls(Path(os.environ.get("ADP_DATA_DIR", PROJECT_ROOT / "data" / "ecommerce")))

    @property
    def cache(self) -> Path:
        return self.root / "cache"

    @property
    def raw(self) -> Path:
        return self.root / "raw"

    @property
    def warehouse(self) -> Path:
        return self.root / "warehouse.duckdb"

    @property
    def reports(self) -> Path:
        return self.root / "reports"

    @property
    def manifest(self) -> Path:
        return self.root / "catalog.json"

    @property
    def shop_db(self) -> Path:
        """The merchant shop's operational database (checkouts, orders, stock)."""
        return self.root / "shop.db"

    def ensure(self) -> DataDir:
        for p in (self.cache, self.raw, self.reports):
            p.mkdir(parents=True, exist_ok=True)
        return self
