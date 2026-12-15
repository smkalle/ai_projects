"""UCI Online Retail II: two years of real orders from a UK online gift retailer.

Licence: CC BY 4.0. Cite: Chen, D. (2012). Online Retail II [Dataset]. UCI Machine Learning
Repository. https://doi.org/10.24432/C5CG6D

The file is one Excel workbook with two sheets (2009-12-01 .. 2010-12-09 and
2010-12-01 .. 2011-12-09). The sheets overlap by nine days. Raw keeps both sheets as they are,
with the sheet name and row number. Removing the overlap is the job of the staging model, so the
fix stays visible in lineage.
"""

from __future__ import annotations

import hashlib
import shutil
import zipfile
from datetime import datetime
from pathlib import Path

import httpx
import pyarrow as pa
import pyarrow.parquet as pq

URL = "https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip"
SHA256 = "572e36277c2390fbfde10664750731e0a86f55e33470d91919085f0408e67bfb"
LICENSE = "CC BY 4.0"
CITATION = ("Chen, D. (2012). Online Retail II [Dataset]. UCI Machine Learning Repository. "
            "https://doi.org/10.24432/C5CG6D")
RAW_FILE = "online_retail_lines.parquet"

SCHEMA = pa.schema([
    ("invoice", pa.string()), ("stock_code", pa.string()), ("description", pa.string()),
    ("quantity", pa.int32()), ("invoice_ts", pa.timestamp("s")), ("price", pa.float64()),
    ("customer_id", pa.string()), ("country", pa.string()),
    ("source_sheet", pa.string()), ("source_row", pa.int32()),
])


def download(cache: Path, url: str = URL, sha256: str | None = SHA256) -> Path:
    """Download the zip once, check its checksum, and return the path to the xlsx inside."""
    zip_path = cache / "online_retail_ii.zip"
    if not zip_path.exists():
        tmp = zip_path.with_suffix(".part")
        with httpx.stream("GET", url, follow_redirects=True, timeout=300) as r:
            r.raise_for_status()
            with tmp.open("wb") as f:
                for chunk in r.iter_bytes(1 << 20):
                    f.write(chunk)
        tmp.rename(zip_path)
    if sha256:
        digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
        if digest != sha256:
            raise RuntimeError(f"{zip_path}: sha256 {digest}, expected {sha256}. The upstream file "
                               "changed; check it, then pass --no-verify to accept it.")
    xlsx = cache / "online_retail_II.xlsx"
    if not xlsx.exists():
        with zipfile.ZipFile(zip_path) as z, z.open("online_retail_II.xlsx") as src, \
                xlsx.open("wb") as dst:
            shutil.copyfileobj(src, dst)
    return xlsx


def _code(v) -> str | None:
    """Excel stores numeric-looking codes as floats: 85048.0 -> '85048'."""
    if v is None or v == "":
        return None
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _num(v) -> float | None:
    return None if v is None or v == "" else float(v)


def parse(xlsx: Path) -> pa.Table:
    """Read both sheets into one Arrow table (needs `python-calamine`)."""
    try:
        from python_calamine import CalamineWorkbook
    except ImportError as e:  # pragma: no cover - depends on the extra being installed
        raise SystemExit("Reading the Excel file needs python-calamine: pip install -e '.[demo]'") from e

    cols: dict[str, list] = {name: [] for name in SCHEMA.names}
    wb = CalamineWorkbook.from_path(str(xlsx))
    for sheet in wb.sheet_names:
        rows = wb.get_sheet_by_name(sheet).to_python()
        header = [str(h) for h in rows[0]]
        expected = ["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price",
                    "Customer ID", "Country"]
        if header[:8] != expected:
            raise ValueError(f"sheet {sheet!r}: unexpected header {header}")
        for i, r in enumerate(rows[1:], start=2):
            invoice, stock, desc, qty, ts, price, customer, country = r[:8]
            if isinstance(ts, str):
                ts = datetime.fromisoformat(ts)
            cols["invoice"].append(_code(invoice))
            cols["stock_code"].append(_code(stock))
            cols["description"].append(desc.strip() if isinstance(desc, str) and desc.strip() else None)
            cols["quantity"].append(None if qty in (None, "") else int(qty))
            cols["invoice_ts"].append(ts)
            cols["price"].append(_num(price))
            cols["customer_id"].append(_code(customer))
            cols["country"].append(country or None)
            cols["source_sheet"].append(sheet)
            cols["source_row"].append(i)
    return pa.Table.from_pydict(cols, schema=SCHEMA)


def fetch(cache: Path, raw: Path, verify: bool = True) -> Path:
    out = raw / RAW_FILE
    xlsx = download(cache, sha256=SHA256 if verify else None)
    if out.exists() and out.stat().st_mtime > xlsx.stat().st_mtime:
        return out  # already parsed; delete the parquet file to force a re-parse
    table = parse(xlsx)
    pq.write_table(table, out, compression="zstd")
    return out
