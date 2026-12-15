"""Build the warehouse in DuckDB and run its data quality tests.

`build()` materialises every model as a table, in dependency order, then runs every test and
records the results in `meta.model_runs` and `meta.test_results`. Tests do not stop the
build: a failing test marks the model untrusted (see the semantic graph's trust rule) and the
report flow decides what to do about it.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from .models import SCHEMAS, Model, Test, ordered


@dataclass
class TestResult:
    model: str
    test: str
    kind: str
    columns: str
    failing: int
    status: str  # Success | Failed | Aborted
    message: str
    ran_at: datetime


@dataclass
class ModelRun:
    model: str
    rows: int
    seconds: float


META = """
CREATE SCHEMA IF NOT EXISTS meta;
CREATE OR REPLACE TABLE meta.model_runs (model VARCHAR, rows BIGINT, seconds DOUBLE, built_at TIMESTAMP);
CREATE OR REPLACE TABLE meta.test_results (model VARCHAR, test VARCHAR, kind VARCHAR, columns VARCHAR,
    failing BIGINT, status VARCHAR, message VARCHAR, ran_at TIMESTAMP);
"""


def connect(path: Path | str, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(path), read_only=read_only)


def run_test(con: duckdb.DuckDBPyConnection, model: Model, test: Test) -> TestResult:
    now = datetime.now(UTC).replace(tzinfo=None)
    try:
        failing = int(con.execute(test.failing_sql(model.name)).fetchone()[0])
    except duckdb.Error as e:
        return TestResult(model.name, test.name, test.kind, ",".join(test.columns), -1, "Aborted",
                          str(e).splitlines()[0], now)
    if test.kind == "row_count_between":
        n = con.execute(f"SELECT count(*) FROM {model.name}").fetchone()[0]
        msg = f"{n} rows"
    else:
        msg = f"{failing} failing {'groups' if test.kind == 'unique' else 'rows'}"
    return TestResult(model.name, test.name, test.kind, ",".join(test.columns), failing,
                      "Success" if failing == 0 else "Failed", msg, now)


def build(con: duckdb.DuckDBPyConnection, raw_dir: Path, models: list[Model] | None = None,
          log=print) -> tuple[list[ModelRun], list[TestResult]]:
    models = models or ordered()
    con.execute(META)
    for schema in SCHEMAS:
        con.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
    runs: list[ModelRun] = []
    for m in models:
        sql = m.sql.replace("{raw_dir}", raw_dir.as_posix().replace("'", "''"))
        t0 = time.perf_counter()
        con.execute(f"CREATE OR REPLACE TABLE {m.name} AS {sql}")
        rows = con.execute(f"SELECT count(*) FROM {m.name}").fetchone()[0]
        run = ModelRun(m.name, rows, round(time.perf_counter() - t0, 3))
        runs.append(run)
        con.execute("INSERT INTO meta.model_runs VALUES (?, ?, ?, now())", [m.name, rows, run.seconds])
        log(f"  built {m.name:32s} {rows:>10,} rows  {run.seconds:6.2f}s")
    results = run_tests(con, models, log)
    return runs, results


def run_tests(con: duckdb.DuckDBPyConnection, models: list[Model] | None = None,
              log=print) -> list[TestResult]:
    models = models or ordered()
    con.execute("DELETE FROM meta.test_results")
    results = []
    for m in models:
        for t in m.tests:
            r = run_test(con, m, t)
            results.append(r)
            con.execute("INSERT INTO meta.test_results VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        list(asdict(r).values()))
            if r.status != "Success":
                log(f"  {r.status.upper():7s} {m.name}.{t.name}: {r.message}")
    passed = sum(r.status == "Success" for r in results)
    log(f"  tests: {passed}/{len(results)} passed")
    return results


def latest_results(con: duckdb.DuckDBPyConnection) -> list[TestResult]:
    rows = con.execute("SELECT * FROM meta.test_results ORDER BY model, test").fetchall()
    return [TestResult(*r) for r in rows]
