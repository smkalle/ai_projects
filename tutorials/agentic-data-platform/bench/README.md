# Semantic graph: looking for the 2×

> **Read this first.** The "baseline" here is the first version of `adp.semantic_graph`,
> written earlier in the same working session as the optimisation (commit `d73abf0`). Nobody
> else reviewed it. Treat this as a worked example of the method, not as proof that someone
> else's code was slow.

The brief: *a performance engineer believes there is a 2× runtime improvement in this code.
Find it, challenge the design assumptions, prove it with benchmarks, and keep correctness,
reliability and maintainability. Treat 2× as a hypothesis.*

## Result in one paragraph

__SUMMARY__

## What was measured

`bench/bench_semantic_graph.py` uses only the public API and three workloads on a synthetic
catalog (`synthetic_catalog(n, seed=42)`: raw → stg → int → mart → dashboards, with columns,
owners, glossary terms and tests):

| Workload | What it does | Why it matters |
| --- | --- | --- |
| `build` | `catalog_to_rows` + `SemanticGraph.load` | Runs after every catalog sync |
| `agent_session` | 40 tool calls: 10 `describe`, 10 `impact` on raw tables, 10 `lineage_upstream` on marts/dashboards, 5 `find_by_term`, 5 `is_trusted` | What an agent does in one conversation |
| `trust_report` | `is_trusted` for every table and dashboard | The nightly gate from Chapter 8 |

Every workload's answers are hashed (SHA-256 of the sorted JSON). The two versions must
produce identical hashes, or the speedup does not count.

__ENV__

## Results

__RESULTS__

## How the bottleneck was found

### 1. Challenge the assumption: "the database does the graph work"

The first version did everything in SQL. A walk was one recursive CTE. The trust rule for one
asset was three queries for the asset, one recursive walk upstream, and then three more queries
**for every upstream node**. The trust report repeated that for every asset. That is an N+1
query pattern nested inside another N+1.

The question that matters is what one query costs compared with the work it does:

__PROBE_WALKS__

A point lookup costs milliseconds of fixed overhead (parse, plan, execute, materialise),
while the data each lookup touches is a few rows. The graph has about ten edges per node. The
work is tiny and the overhead per query is not, so faster queries are not the answer. Fewer
queries are.

### 2. Hypotheses tested

| # | Hypothesis | Result | Kept? |
| --- | --- | --- | --- |
| H1 | ART indexes on `sg_edge(src)` / `(dst)` make walks fast | __H1__ | No: no real gain, and slower loads |
| H2 | A separate `feeds` table (only lineage edges) makes the CTE cheaper | __H2__ | No: a real but small gain, and a second copy of the data to keep in sync |
| H3 | DuckDB's `USING KEY` recursive CTE removes duplicate work in the walk | __H3__ | __H3K__ |
| H4 | `threads=1` cuts parallel-scheduling overhead on tiny queries | __H4__ | No |
| H5 | Batch the trust rule in SQL: one walk for all assets, one set-based checks query | About 13× on the trust report, correct | Partly: the set-based checks query was kept |
| H6 | Keep DuckDB as the store of record; answer walks and checks from an in-memory adjacency index built with two set-based queries | __H6__ | **Yes** |
| H7 | Build: `pa.Table.from_pylist` over one dict per row is slow | __H7__ | **Yes**: build Arrow tables column-wise |
| H8 | Build: drop the `PRIMARY KEY` on `sg_node.fqn` | __H8__ | No: the key catches duplicate FQNs, which matters more than this cost |

### 3. The change

`store.py` keeps the same public API and the same DuckDB tables. What changed:

- `_Index` holds `down`/`up` adjacency lists and node kinds, built with
  `SELECT src, list(dst) … GROUP BY src`. Walks are a plain BFS with the same rules as
  the CTE: shortest depth, `max_depth`, ordered by `(depth, fqn)`, and the start node is
  included only if a cycle returns to it.
- The governance checks run as **one** set-based query over a list of FQNs
  (`_LOCAL_CHECKS_SQL`) and are cached in the index. `trust()` makes one call for the asset and
  its whole upstream. `trust_report()` prefetches every asset at once.
- `load()` builds Arrow tables column by column, and drops the index when it finishes.
- `refresh()` drops the index after direct SQL writes.

## Correctness

- `tests/reference.py` is a separate implementation using plain dicts and BFS, written to be
  obviously right rather than fast. `test_matches_reference_on_random_catalogs` compares
  every walk, term lookup and the full trust report on three random 400-asset catalogs.
- `tests/test_semantics_edge_cases.py` covers cycles, self-loops,
  diamonds, unknown assets, an empty graph, dangling test references, reloads, and writes made
  with direct SQL.
- **The baseline passes the same suite** (run against `d73abf0`), so the tests describe
  behaviour both versions share. They do not just describe the new code.
- The benchmark hashes match for every workload and size (table above).

__TESTS__

## Trade-offs

__TRADEOFFS__

## Reproduce

```bash
pip install -e '.[dev]'
pytest -q
python bench/bench_semantic_graph.py --sizes 1000,4000,20000 --label after --out bench/results/after.json

# the baseline: same script, older code
git worktree add /tmp/sg-baseline d73abf0
cp bench/*.py /tmp/sg-baseline/tutorials/agentic-data-platform/bench/
cd /tmp/sg-baseline/tutorials/agentic-data-platform
python bench/bench_semantic_graph.py --sizes 1000,4000 --budget 120 --label baseline --out baseline.json
python bench/probe_hypotheses.py walks   # or: trust, build, sample 30
```

Raw results are in `bench/results/`.
