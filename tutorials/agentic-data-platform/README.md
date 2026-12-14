# Agentic Data Platform: a hands-on tutorial

Build a small, AI-native data platform with three planes kept apart:

| Plane | Tool | Job in this tutorial |
| --- | --- | --- |
| Data | DuckDB, Astra DB | Store, query and materialise data |
| Control | OpenMetadata | Catalog, lineage, glossary, data quality, MCP server for agents |
| Orchestration | Prefect | Repeatable flows: ingest, test, report, register lineage |
| Output | Jinja2 + Plotly | HTML reports, registered back into the catalog |

An agent asks OpenMetadata what the data means and whether it can be trusted, then
acts through a small set of data-plane tools (DuckDB query, Astra query, report
generator). Every report it produces lands in the catalog with lineage back to its sources.

**Status:** planning. The spec is in [`SPEC.md`](SPEC.md), the chapter plan in
[`docs/TUTORIAL_OUTLINE.md`](docs/TUTORIAL_OUTLINE.md), and the open decisions that
block writing code are in [`docs/CLARIFICATIONS.md`](docs/CLARIFICATIONS.md).

## Planned layout

```
agentic-data-platform/
├── SPEC.md                    source specification
├── docs/
│   ├── TUTORIAL_OUTLINE.md    chapters, goals, checkpoints
│   ├── CLARIFICATIONS.md      open decisions + spec review findings
│   └── chapters/              one markdown file per chapter (to come)
├── infra/
│   └── docker-compose.yml     OpenMetadata + Prefect server, pinned versions
├── data/
│   └── seed/                  sample dataset (CSV/Parquet)
├── platform/
│   ├── tools/                 duckdb_query, astra_query, render_report
│   ├── lineage/               OpenMetadata client: register tables, reports, edges
│   ├── flows/                 Prefect flows: ingest, quality, report
│   └── agent/                 MCP server exposing data-plane tools + agent loop
├── reports/                   generated HTML (git-ignored except examples)
└── tests/                     offline tests, no cloud keys needed
```

## Prerequisites (provisional)

- Docker with about 8 GB of RAM free (OpenMetadata runs MySQL/Postgres + OpenSearch)
- Python 3.11+
- A free Astra DB account and application token, unless the tutorial uses a local Cassandra instead
- An LLM API key for the agent chapter
