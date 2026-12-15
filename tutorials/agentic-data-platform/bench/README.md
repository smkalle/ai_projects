# Semantic graph: looking for the 2×

> **Read this first.** The "baseline" here is the first version of `adp.semantic_graph`,
> written earlier in the same working session as the optimisation (commit `d73abf0`). Nobody
> else reviewed it. Treat this as a worked example of the method, not as proof that someone
> else's code was slow.

The brief: *a performance engineer believes there is a 2× runtime improvement in this code.
Find it, challenge the design assumptions, prove it with benchmarks, and keep correctness,
reliability and maintainability. Treat 2× as a hypothesis.*

## Result in one paragraph

There was a 2×, and it was not where a quick look suggests. The time did not go into slow
queries. It went into **how many** queries the design made: the trust rule ran 3 queries per
asset plus a recursive CTE, then 3 more queries for every upstream node, for every asset. That
is an N+1 pattern inside another N+1, and each query costs about 2 ms of fixed overhead to
touch about ten rows. Moving walks and trust checks onto an in-memory index built with two
set-based queries makes the nightly **trust report 1,360–1,570× faster** (70 s → 0.05 s at
1,000 assets, 454 s → 0.29 s at 4,000), **agent sessions 2.8–7.9× faster**, and **graph builds
1.7× faster**. Every answer is byte-identical to the original's. One-shot CLI calls are the
exception: a single `lineage_upstream` call got 130 ms *slower* because it pays for building
the index (see Trade-offs). Tuning the queries instead (indexes, `USING KEY`, a lineage-only
table, one thread) gives at most 1.3×.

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

Machine: 4 vCPU Intel Xeon @ 2.10 GHz, 15 GB RAM, Linux. Python 3.13, DuckDB 2.0.1, pyarrow 26.
Numbers are medians: 3 runs for the baseline, 5 for the new version. A baseline run over 120 s
was timed once.

## Results

| Assets (nodes / edges) | Workload | Baseline `d73abf0` | New | Speedup | Same answers |
| --- | --- | ---: | ---: | ---: | :---: |
| 1,000 (14k / 29k) | build | 0.178 s | 0.103 s | 1.7× | ✓ |
| | agent session (40 calls) | 1.317 s | 0.166 s | 7.9× | ✓ |
| | trust report | 69.8 s | 0.051 s | ~1,360× | ✓ (861 untrusted) |
| 4,000 (55k / 111k) | build | 0.557 s | 0.330 s | 1.7× | ✓ |
| | agent session | 2.060 s | 0.334 s | 6.2× | ✓ |
| | trust report | 454 s ¹ | 0.288 s | ~1,570× | ✓ (3,427 untrusted) |
| 20,000 (280k / 568k) | build | 2.614 s | 1.573 s | 1.7× | ✓ |
| | agent session | 2.685 s | 0.957 s | 2.8× | ✓ |
| | trust report | ~2,700 s ² | 1.867 s | ~1,450× | not run ² |

¹ One run, and other work was running on the machine at the time. Timing 30 sampled assets on
an idle machine gives 89 ms each, about 357 s for the whole report.
² Not run end to end: it would take about 45 minutes. The estimate is 136 ms per asset (mean
of 30 sampled assets, `probe_hypotheses.py sample 30`) × 20,000 assets.

Agent-session latency per call (p50 / p95):

| Assets | Baseline | New |
| --- | --- | --- |
| 1,000 | 6.6 ms / 404 ms | 5.0 ms / 8.4 ms |
| 4,000 | 12.4 ms / 346 ms | 6.5 ms / 17.3 ms |
| 20,000 | 29.1 ms / 445 ms | 7.7 ms / 32.1 ms |

The baseline's p95 is the `is_trusted` calls (about 0.4 s each). In the new version the first
call in a session builds the index, and that time is counted.

**The fingerprint check caught a real bug.** On the first full run the agent-session hashes
did not match. The cause was `neighbors()`: it had no `ORDER BY` in either version, so
`describe` listed neighbours in whatever order DuckDB stored them, and the two load paths store
them differently. Past the 50-item cap, *which* neighbours an agent saw was arbitrary. The
answers matched as sets. Both versions now sort (`ORDER BY kind, fqn`), and the agent-session
rows above are from a rerun of both with that fix
(`test_describe_is_ordered_and_truncates_deterministically`).

## How the bottleneck was found

### 1. Challenge the assumption: "the database does the graph work"

The first version did everything in SQL. A walk was one recursive CTE. The trust rule for one
asset was three queries for the asset, one recursive walk upstream, and then three more queries
**for every upstream node**. The trust report repeated that for every asset. That is an N+1
query pattern nested inside another N+1.

The question that matters is what one query costs compared with the work it does:

| Operation (4,000 assets, `probe_hypotheses.py walks`) | Time |
| --- | ---: |
| `SELECT 1` round trip | 0.24 ms |
| Point lookup: edges into one node | 2.16 ms |
| Recursive CTE upstream walk (baseline) | 11.4 ms |
| BFS on the in-memory index (new) | 0.02 ms |
| Build the index once (two `GROUP BY` queries) | 166 ms |
| Governance checks for **all** 4,000 assets in one query | 48 ms |
| `trust()` on a mart or dashboard: baseline | 474 ms |
| `trust()`: new, first call (includes building the index) | 148 ms |
| `trust()`: new, after that | 0.05 ms |

A point lookup costs milliseconds of fixed overhead (parse, plan, execute, materialise),
while the data each lookup touches is a few rows. The graph has about ten edges per node. The
work is tiny and the overhead per query is not, so faster queries are not the answer. Fewer
queries are.

### 2. Hypotheses tested

| # | Hypothesis | Result | Kept? |
| --- | --- | --- | --- |
| H1 | ART indexes on `sg_edge(src)` / `(dst)` make walks fast | 11.45 ms vs 11.41 ms per walk: no change | No: no real gain, and slower loads |
| H2 | A separate `feeds` table (only lineage edges) makes the CTE cheaper | 8.78 ms vs 11.41 ms: 1.3× | No: a real but small gain, and a second copy of the data to keep in sync |
| H3 | DuckDB's `USING KEY` recursive CTE removes duplicate work in the walk | 11.75 ms: no faster, and **1 of 40 walks returned wrong depths** (it keeps one row per key, which is not always the shortest path) | No: incorrect |
| H4 | `threads=1` cuts parallel-scheduling overhead on tiny queries | 8.63 ms vs 11.41 ms: 1.3×. Real, but it slows every other query on the connection, and 1.3× is far short of the structural fix | No |
| H5 | Batch the trust rule in SQL: one walk for all assets, one set-based checks query | About 13× on the trust report with the same answers, in an exploratory script while other work was running (not kept, not re-run on an idle machine) | Partly: the set-based checks query was kept |
| H6 | Keep DuckDB as the store of record; answer walks and checks from an in-memory adjacency index built with two set-based queries | BFS 0.02 ms per walk after a one-time 166 ms build; trust report ~1,400×, agent sessions 2.8–7.9× | **Yes** |
| H7 | Build: `pa.Table.from_pylist` over one dict per row is slow | At 20,000 assets: 0.31 s from row dicts vs 0.12 s from columns. `load()` total 1.75 s → 0.94 s | **Yes**: build Arrow tables column-wise |
| H8 | Build: drop the `PRIMARY KEY` on `sg_node.fqn` | Node insert 0.41 s with the key vs 0.03 s without: 40% of what `load()` has left | No: the key catches duplicate FQNs, which matters more than this cost |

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

```
$ pytest -q
........................                                                 [100%]
24 passed
```

## Trade-offs

- **One-shot calls can be slower.** A fresh process that asks one question pays for building
  the index. Measured with `adp-graph ask` on a 4,000-asset file (7 runs each, process start
  included; importing duckdb and pyarrow alone takes 154 ms):

  | Command | Baseline | New |
  | --- | ---: | ---: |
  | `ask is_trusted <dashboard>` | 1,103 ms | 401 ms |
  | `ask lineage_upstream <dashboard>` | 234 ms | 364 ms |

  The second row is a regression. It is accepted because the platform's callers (the MCP
  server, Prefect flows, the nightly report) are long-lived and ask many questions. A CLI
  that only ever answers one walk could fall back to the CTE, which is still in git history.
- **Memory.** The index holds a kind for every node, the `feeds` adjacency both ways, and one
  list of reasons per checked asset. At 20,000 assets (280k nodes, 238k lineage edges) that
  is **about 130 MB** of Python objects (tracemalloc, index plus a full trust report). That is
  acceptable for one agent server, but it grows linearly. A catalog with millions of lineage
  edges would want the CTE back for walks, or a graph extension (DuckPGQ).
- **Staleness.** The index is a snapshot. `load()` refreshes it. Code that writes to `sg_node`
  or `sg_edge` with its own SQL must call `refresh()`, and a test covers that. Two processes
  sharing one DuckDB file do not see each other's writes until they refresh.
- **Two code paths for one rule.** The trust rule is now Python over an index plus one SQL
  query, not one SQL query per step. The independent reference implementation in
  `tests/reference.py` is what keeps the two honest.
- **Not adopted:** `threads=1` (1.3×, but it slows bulk loads and analytics on the same
  connection) and dropping the primary key (faster loads, but duplicate FQNs would then go
  unnoticed).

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
