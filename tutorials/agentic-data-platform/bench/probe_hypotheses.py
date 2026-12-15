"""Micro-benchmarks behind bench/README.md: each hypothesis, measured in isolation.

    python bench/probe_hypotheses.py walks      # 4,000 assets: CTE vs indexes vs feeds table vs BFS
    python bench/probe_hypotheses.py trust      # per-call trust(): cold and warm
    python bench/probe_hypotheses.py build      # 20,000 assets: where load() spends its time
    python bench/probe_hypotheses.py sample N   # time trust() on a sample of N assets (estimates)

Run it from a checkout; it imports the `adp` package next to it, so running the same script in a
checkout of an older commit measures that version. Prints JSON.
"""

from __future__ import annotations

import json
import random
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import duckdb  # noqa: E402
import pyarrow as pa  # noqa: E402

from adp.semantic_graph import SemanticGraph, catalog_to_rows, synthetic_catalog  # noqa: E402

# The recursive CTE the first version used for every walk, verbatim.
CTE = """
    WITH RECURSIVE walk(fqn, depth) AS (
        SELECT src, 1 FROM {edges} WHERE dst = ? {kind}
        UNION
        SELECT e.src, w.depth + 1
        FROM walk w JOIN {edges} e ON e.dst = w.fqn {ekind}
        WHERE w.depth < ?
    )
    SELECT fqn, min(depth) AS depth FROM walk GROUP BY fqn ORDER BY depth, fqn
"""


def ms(fn, reps):
    out = []
    for _ in range(reps):
        t0 = time.perf_counter()
        fn()
        out.append((time.perf_counter() - t0) * 1e3)
    return round(statistics.median(out), 3)


def graph(n):
    g = SemanticGraph()
    g.load(catalog_to_rows(synthetic_catalog(n, seed=42)))
    return g


def targets(g, k, seed=0):
    deep = [f for f in g.data_assets() if f.startswith(("mart.", "reports."))]
    return random.Random(seed).sample(deep, min(k, len(deep)))


def walks():
    g = graph(4000)
    con, ts = g.con, targets(g, 40)
    feeds = CTE.format(edges="sg_edge", kind="AND kind = 'feeds'", ekind="AND e.kind = 'feeds'")
    only = CTE.format(edges="feeds", kind="", ekind="")

    def per(sql):
        return ms(lambda: [con.execute(sql, [t, 25]).fetchall() for t in ts], 3) / len(ts)

    res = {"select_1_ms": ms(lambda: con.execute("SELECT 1").fetchall(), 200),
           "point_lookup_ms": ms(lambda: con.execute(
               "SELECT count(*) FROM sg_edge WHERE dst = ? AND kind = 'feeds'", [ts[0]]).fetchall(), 200),
           "cte_walk_ms": per(feeds)}
    truth = [con.execute(feeds, [t, 25]).fetchall() for t in ts]
    # H3: USING KEY keeps one row per key instead of the full (fqn, depth) set.
    keyed = """
        WITH RECURSIVE walk(fqn, depth) USING KEY (fqn) AS (
            SELECT src, 1 FROM sg_edge WHERE dst = ? AND kind = 'feeds'
            UNION
            SELECT e.src, w.depth + 1 FROM walk w JOIN sg_edge e ON e.dst = w.fqn AND e.kind = 'feeds'
            WHERE w.depth < ?
        )
        SELECT fqn, depth FROM walk ORDER BY depth, fqn
    """
    try:
        res["cte_using_key_ms"] = per(keyed)
        got = [con.execute(keyed, [t, 25]).fetchall() for t in ts]
        res["cte_using_key_correct_walks"] = f"{sum(a == b for a, b in zip(got, truth))}/{len(ts)}"
    except duckdb.Error as e:
        res["cte_using_key_error"] = str(e).splitlines()[0]
    # H4: one thread, in case scheduling overhead dominates tiny queries.
    con.execute("SET threads = 1")
    res["cte_walk_threads_1_ms"] = per(feeds)
    con.execute("RESET threads")
    con.execute("CREATE INDEX i_src ON sg_edge(src); CREATE INDEX i_dst ON sg_edge(dst)")
    res["cte_walk_with_art_indexes_ms"] = per(feeds)
    con.execute("DROP INDEX i_src; DROP INDEX i_dst")
    con.execute("CREATE TABLE feeds AS SELECT src, dst FROM sg_edge WHERE kind = 'feeds'")
    res["cte_walk_feeds_table_ms"] = per(only)
    if hasattr(g, "refresh"):
        g.refresh()
        t0 = time.perf_counter()
        g.index  # noqa: B018  (builds the adjacency)
        res["index_build_ms"] = round((time.perf_counter() - t0) * 1e3, 1)
        t0 = time.perf_counter()
        g.index.checks(g.data_assets())
        res["all_checks_one_query_ms"] = round((time.perf_counter() - t0) * 1e3, 1)
        res["bfs_walk_ms"] = ms(lambda: [g.upstream(t) for t in ts], 20) / len(ts)
        assert [g.upstream(t) for t in ts] == truth
    return {k: round(v, 4) if isinstance(v, float) else v for k, v in res.items()}


def trust():
    ts = targets(graph(4000), 30, seed=1)
    cold = []
    for t in ts[:5]:
        g = graph(4000)
        t0 = time.perf_counter()
        g.trust(t)
        cold.append((time.perf_counter() - t0) * 1e3)
    g = graph(4000)
    g.trust(ts[0])
    return {"trust_first_call_ms": round(statistics.median(cold), 2),
            "trust_warm_ms": round(ms(lambda: [g.trust(t) for t in ts], 3) / len(ts), 3)}


def sample(k):
    out = {}
    for n in (4000, 20000):
        g = graph(n)
        assets = g.data_assets()
        picks = random.Random(7).sample(assets, k)
        t0 = time.perf_counter()
        for f in picks:
            g.trust(f)
        per = (time.perf_counter() - t0) / k
        out[n] = {"assets": len(assets), "sampled": k, "trust_mean_ms": round(per * 1e3, 2),
                  "estimated_trust_report_s": round(per * len(assets), 1)}
    return out


def build():
    cat = synthetic_catalog(20000, seed=42)
    t0 = time.perf_counter()
    rows = catalog_to_rows(cat)
    res = {"catalog_to_rows_s": time.perf_counter() - t0,
           "nodes": len(rows.nodes), "edges": len(rows.edges)}
    names = ["fqn", "kind", "name", "description", "status"]
    t0 = time.perf_counter()
    pa.Table.from_pylist([dict(zip(names, r)) for r in rows.nodes])
    res["arrow_from_row_dicts_s"] = time.perf_counter() - t0
    t0 = time.perf_counter()
    nodes = pa.Table.from_arrays([pa.array(c, pa.string()) for c in zip(*rows.nodes)], names=names)
    res["arrow_from_columns_s"] = time.perf_counter() - t0
    for pk in (True, False):
        con = duckdb.connect()
        con.execute(f"CREATE TABLE n (fqn VARCHAR {'PRIMARY KEY' if pk else ''}, kind VARCHAR, "
                    "name VARCHAR, description VARCHAR, status VARCHAR)")
        t0 = time.perf_counter()
        con.execute("INSERT INTO n SELECT * FROM nodes")
        res[f"node_insert_{'with' if pk else 'without'}_pk_s"] = time.perf_counter() - t0
    t0 = time.perf_counter()
    SemanticGraph().load(rows)
    res["load_total_s"] = time.perf_counter() - t0
    return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in res.items()}


if __name__ == "__main__":
    what = sys.argv[1]
    result = {"walks": walks, "trust": trust, "build": build}.get(what)
    print(json.dumps(result() if result else sample(int(sys.argv[2])), indent=2))
