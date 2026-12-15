"""Benchmark the semantic graph on realistic workloads, and fingerprint every answer.

Uses only the public API (catalog_to_rows, SemanticGraph, tools), so the same script runs
against any commit:

    python bench/bench_semantic_graph.py --sizes 1000,4000 --label after --out bench/results/after.json

Workloads, per catalog size:
  build          catalog_to_rows + SemanticGraph.load        (catalog generation is excluded)
  agent_session  40 mixed tool calls an agent makes while answering questions:
                 10 describe, 10 impact (raw tables), 10 lineage_upstream (marts and
                 dashboards), 5 find_by_term, 5 is_trusted (marts and dashboards)
  trust_report   SemanticGraph.trust_report() over every table and dashboard (nightly flow)

Each workload is timed `--repeat` times on a fresh graph; the median is reported. A workload
that exceeds `--budget` seconds once is timed only once (marked `single_run`); its answers are
still fingerprinted.
The fingerprint is a SHA-256 of every answer, so two runs agree only if every result matches.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import random
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import duckdb  # noqa: E402

from adp.semantic_graph import SemanticGraph, catalog_to_rows, synthetic_catalog, tools  # noqa: E402


def fingerprint(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


def plan_session(graph: SemanticGraph, seed: int) -> list[tuple[str, str]]:
    rng = random.Random(seed)
    assets = graph.data_assets()
    raw = [a for a in assets if ".raw." in a]
    late = [a for a in assets if ".mart." in a or a.startswith("reports.")]
    terms = sorted(r[0] for r in graph.con.execute(
        "SELECT fqn FROM sg_node WHERE kind = 'glossary_term'").fetchall())
    calls = ([("describe", a) for a in rng.sample(assets, 10)]
             + [("impact", a) for a in rng.sample(raw, 10)]
             + [("lineage_upstream", a) for a in rng.sample(late, 10)]
             + [("find_by_term", t) for t in rng.sample(terms, 5)]
             + [("is_trusted", a) for a in rng.sample(late, 5)])
    rng.shuffle(calls)
    return calls


def run_size(n: int, repeat: int, budget: float, skip: set[str]) -> dict:
    catalog = synthetic_catalog(n, seed=42)
    out: dict = {"n_assets": n}

    def timed(name, fn, setup):
        if name in skip:
            return
        times, result = [], None
        for i in range(repeat):
            state = setup()
            t0 = time.perf_counter()
            result = fn(state)
            dt = time.perf_counter() - t0
            times.append(dt)
            if dt > budget:
                out[name] = {"median_s": round(dt, 4), "min_s": round(dt, 4), "runs": 1,
                             "single_run": True}
                print(f"  {name:14s} {dt:9.3f}s  (over {budget}s budget: timed once)", flush=True)
                return result
        out[name] = {"median_s": round(statistics.median(times), 4),
                     "min_s": round(min(times), 4), "runs": repeat}
        print(f"  {name:14s} {statistics.median(times):9.3f}s  (min {min(times):.3f}s, {repeat} runs)",
              flush=True)
        return result

    def fresh_graph():
        g = SemanticGraph()
        g.load(catalog_to_rows(catalog))
        return g

    # build
    def do_build(_):
        g = SemanticGraph()
        g.load(catalog_to_rows(catalog))
        return g
    g = timed("build", do_build, lambda: None) or fresh_graph()
    out["graph"] = g.stats()

    # agent session
    session = plan_session(g, seed=n)

    def do_session(graph):
        answers, lat = [], []
        for tool, arg in session:
            t0 = time.perf_counter()
            answers.append(tools.TOOLS[tool](graph, arg))
            lat.append(time.perf_counter() - t0)
        do_session.lat = lat
        return answers
    answers = timed("agent_session", do_session, fresh_graph)
    if answers is not None:
        lat = sorted(do_session.lat)
        out["agent_session"]["p50_ms"] = round(lat[len(lat) // 2] * 1e3, 2)
        out["agent_session"]["p95_ms"] = round(lat[int(len(lat) * 0.95)] * 1e3, 2)
        out["agent_session"]["fingerprint"] = fingerprint(answers)

    # nightly trust report
    report = timed("trust_report", lambda graph: [r.to_dict() for r in graph.trust_report()], fresh_graph)
    if report is not None:
        out["trust_report"]["fingerprint"] = fingerprint(report)
        out["trust_report"]["untrusted"] = sum(not r["trusted"] for r in report)
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--sizes", default="1000,4000")
    p.add_argument("--repeat", type=int, default=3)
    p.add_argument("--budget", type=float, default=300.0, help="seconds per workload run")
    p.add_argument("--skip", default="", help="comma-separated workloads to skip")
    p.add_argument("--label", default="run")
    p.add_argument("--out")
    args = p.parse_args()

    result = {"label": args.label, "python": platform.python_version(), "duckdb": duckdb.__version__,
              "machine": f"{platform.machine()} {platform.processor() or ''}".strip(), "sizes": []}
    skip = set(filter(None, args.skip.split(",")))
    for n in map(int, args.sizes.split(",")):
        print(f"n_assets={n}", flush=True)
        result["sizes"].append(run_size(n, args.repeat, args.budget, skip))
        if args.out:  # write after every size, so a long run keeps what it has measured
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
