# Tutorial outline

Each chapter ends with a **checkpoint**: something the reader can run or see that proves
the chapter worked. Chapters map to the spec's implementation phases (§7).

## Part 0: Orientation

### Ch 0. Why three planes
- Data plane vs control plane vs orchestration, using the spec's architecture diagram.
- Why agents need context before execution: "reason first, then act" (spec §6).
- The running example: the dataset and the business question the tutorial answers (see Clarifications Q3).
- **Checkpoint:** reader can explain which plane owns each of the five core flows (spec §4).

**Running example:** open ecommerce data, real orders from UCI Online Retail II (CC BY 4.0) and
an open product catalog from Open Food Facts (ODbL). See `docs/ECOMMERCE_DEMO.md`; the chapters
below use it.

## Part 1: Foundation (Phase 1)

### Ch 1. Stand up the control and orchestration planes
- Follow [`SETUP.md`](SETUP.md): Terraform for Astra, `infra/local/up.sh` (or the AWS stack) for OpenMetadata + Prefect.
- Bot token for OpenMetadata, `PREFECT_API_URL` for Prefect.
- **Checkpoint:** OpenMetadata UI on :8585, Prefect UI on :4200, a health-check script passes.

### Ch 2. Operational data in Astra DB
- Create a keyspace/collection, load seed data via the Data API (or CQL).
- Optional: one vector-enabled collection for the RAG / memory use case.
- **Checkpoint:** a Python script reads rows back from Astra.

### Ch 3. Catalog Astra and Prefect in OpenMetadata
- Cassandra connector (BETA) against Astra using the secure connect bundle.
- Prefect pipeline connector (BETA): flows become Pipelines, runs become Pipeline Status.
- **Checkpoint:** Astra tables and Prefect flows visible in the OpenMetadata catalog.

## Part 2: Analytics and reports (Phase 2)

### Ch 4. DuckDB as the analytical engine
- Embedded DuckDB; read seed Parquet/CSV.
- Pull Astra data into DuckDB: community `cassandra` extension (`cassandra_scan`) vs Data API → Arrow. Trade-offs.
- Materialise report-ready tables in a `.duckdb` file.
- **Checkpoint:** an analytical SQL query that joins file data with Astra data.

### Ch 5. Register DuckDB in OpenMetadata
- No first-party DuckDB connector: register the database, schemas and tables through the OpenMetadata Python SDK from a Prefect task.
- Table lineage Astra → DuckDB; column lineage for derived columns.
- **Checkpoint:** lineage graph shows Astra table → DuckDB table.

### Ch 6. HTML report flow
- Prefect flow: query DuckDB → render Jinja2 + Plotly → write HTML → register report as an asset with lineage to its source tables.
- **Checkpoint:** a report opens in the browser and appears in the lineage graph downstream of its tables.

## Part 3: Meaning and trust (Phase 3)

### Ch 7. Glossary, domains, ownership
- Domain, data product, glossary terms and metric definitions for the running example; link to columns.
- Owners and tiers on every asset the agent may use.
- **Checkpoint:** each "production" asset has owner + glossary link.

### Ch 8. Data quality as a gate
- OpenMetadata test suites (row count, not-null, freshness, custom SQL); Prefect schedules them.
- A "trusted" rule from spec §6: owner + passing tests + glossary link.
- Break the data on purpose; watch the incident appear.
- **Checkpoint:** a failing test flips an asset to untrusted and the report flow refuses to run on it.

### Ch 8b. The semantic graph
- Metadata as a graph: assets, columns, terms, owners, domains, tests; `feeds` lineage at table and column level.
- OpenMetadata's RDF knowledge graph: turn on Fuseki, run the indexing app, ask SPARQL (`om:downstream+`, `om:hasGlossaryTerm`).
- The local graph (`adp.semantic_graph`): build from the REST API into DuckDB; impact, upstream lineage, term search and the trust rule *including upstream*.
- Side quest: measure before you optimise. The `bench/` write-up shows an N+1 query design, the fix, and the ideas that did not pay off.
- **Checkpoint:** `adp-graph ask is_trusted <mart table>` names the failing upstream test from Ch 8.

## Part 4: Agents (Phase 4)

### Ch 9. The OpenMetadata MCP server
- Built-in MCP (enabled by default in recent releases); auth with a bot/user token; read-only mode.
- Ask it: what does this table mean, is it fresh, what breaks if this column changes.
- **Checkpoint:** an MCP client lists tools and answers a lineage question.

### Ch 10. Data-plane tools as MCP
- FastMCP server exposing `duckdb_query` (read-only, row-limited), `astra_find`, `render_report`, `trigger_flow`.
- Register the semantic-graph tools (`describe`, `impact`, `lineage_upstream`, `find_by_term`, `is_trusted`) next to them.
- Guardrails: SQL allow-list, timeouts, trusted-asset check before execution.
- **Checkpoint:** the tools work from an MCP client.

### Ch 11. The agent loop
- Agent connects to both MCP servers: discovers → checks trust → queries → writes a report → report registered with lineage.
- "Choose your own adventure": three example questions with different paths through the tools.
- **Checkpoint:** a natural-language question produces a cataloged HTML report.

## Part 5: Production hardening (Phase 5)

### Ch 12. Observability, access control, runbooks
- Prefect run history + OpenMetadata quality dashboards as one view.
- Roles and policies in OpenMetadata; Astra token scopes; Prefect permissions.
- Runbook: stale data, failed test, broken lineage, agent misuse.
- **Checkpoint:** a reader-run game day: break something, find it from the catalog.

### Appendix
- A. Swapping Prefect for Dagster.
- B. Iceberg / DuckLake under DuckDB.
- C. Troubleshooting.
