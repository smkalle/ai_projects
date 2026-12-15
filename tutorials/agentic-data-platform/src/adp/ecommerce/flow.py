"""The ecommerce demo as a Prefect flow (orchestration plane).

    pip install -e '.[demo,flows]'
    PREFECT_API_URL=http://localhost:4200/api python -m adp.ecommerce.flow            # one run
    PREFECT_API_URL=http://localhost:4200/api python -m adp.ecommerce.flow --serve    # nightly at 02:00

Each step is a task, so the Prefect UI shows which step failed and its logs. A failing data
quality test does not fail the flow: it blocks the affected reports and products, and the run
summary lists them. The OpenMetadata Prefect connector (Chapter 3) then catalogs this flow as
a pipeline.
"""

from __future__ import annotations

import argparse

from prefect import flow, get_run_logger, task

from . import pipeline
from .paths import DataDir


def _log():
    return get_run_logger().info


@task(retries=2, retry_delay_seconds=60)
def fetch(data_dir: str, source: str) -> None:
    pipeline.fetch(DataDir(data_dir), source, log=_log())


@task
def build(data_dir: str) -> dict:
    return pipeline.build(DataDir(data_dir), log=_log())


@task
def reports(data_dir: str) -> list[dict]:
    return pipeline.render(DataDir(data_dir), log=_log())


@task(retries=2, retry_delay_seconds=30)
def publish(data_dir: str, dry_run: bool) -> dict:
    return pipeline.publish(DataDir(data_dir), dry_run=dry_run, log=_log())


@task(retries=2, retry_delay_seconds=30)
def astra(data_dir: str, dry_run: bool) -> dict:
    return pipeline.load_astra(DataDir(data_dir), dry_run=dry_run, log=_log())


@flow(name="open-ecommerce-platform", log_prints=True)
def open_ecommerce(data_dir: str | None = None, source: str = "all", live: bool = False) -> dict:
    data_dir = data_dir or str(DataDir.default().root)
    fetch(data_dir, source)
    built = build(data_dir)
    runs = reports(data_dir)
    om = publish(data_dir, dry_run=not live)
    products = astra(data_dir, dry_run=not live)
    summary = {"failed_tests": built["failed"],
               "blocked_reports": [r["report"] for r in runs if r["status"] == "blocked"],
               "openmetadata_requests": om["requests"], "astra_documents": products["documents"]}
    get_run_logger().info(f"summary: {summary}")
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--serve", action="store_true", help="serve with a nightly schedule")
    ap.add_argument("--source", default="all", choices=["all", "sample", *pipeline.SOURCES])
    ap.add_argument("--live", action="store_true")
    a = ap.parse_args()
    if a.serve:
        open_ecommerce.serve(name="nightly", cron="0 2 * * *",
                             parameters={"source": a.source, "live": a.live})
    else:
        print(open_ecommerce(source=a.source, live=a.live))
