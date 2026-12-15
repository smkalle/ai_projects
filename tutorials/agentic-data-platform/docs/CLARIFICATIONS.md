# Clarifications and spec review

Checked against the current OpenMetadata and DuckDB docs (December 2026).

## A. Spec review: what holds and what needs adjusting

| # | Spec claim | Finding | Tutorial plan |
| --- | --- | --- | --- |
| 1 | OpenMetadata has a native Prefect connector | **Holds.** Pipeline connector, marked BETA: flows → Pipelines, tasks from the latest run, run history → Pipeline Status. Cloud or self-hosted via REST. | Use it in Ch 3. |
| 2 | "optional community `prefect-openmetadata` patterns" | The `prefect-openmetadata` package is no longer maintained. | Don't depend on it. Call the OpenMetadata Python SDK from Prefect tasks instead. |
| 3 | Cassandra / Astra connector, BETA | **Holds.** | Use it in Ch 3; note BETA. |
| 4 | DuckDB connector in OpenMetadata ("custom or community") | No first-party DuckDB connector found. | Register DuckDB assets and lineage through the SDK (Ch 5). A custom connector is out of scope unless you want it. |
| 5 | DuckDB community Cassandra extension | **Holds.** `INSTALL cassandra FROM community`, `cassandra_scan()`, lists Astra support. Community extensions are not audited by DuckDB Labs. | Show it, and show the Data API → Arrow path as the dependable default. |
| 6 | OpenMetadata MCP server | **Holds.** Built into the server in recent releases, enabled by default, uses the caller's roles and policies, has read-only mode and per-tool disabling. | Ch 9. Use read-only mode for the agent by default. |
| 7 | "DuckDB server / DuckDB Scales for multi-node" | I could not confirm a product by this name. DuckDB is in-process; multi-user options are MotherDuck or community servers. | Treat as out of scope, embedded DuckDB only, unless you have a specific product in mind. |
| 8 | Lineage "prefer OpenLineage events from Prefect" | Prefect does not emit OpenLineage on its own; OpenMetadata ingests OpenLineage through a separate connector. | Default to direct SDK lineage calls; mention OpenLineage as an extension. |
| 9 | "Register the report as an asset" | OpenMetadata has no "HTML report" entity type. | Proposed: model each report as a Dashboard under a custom dashboard service, with lineage from tables. Needs your OK (Q6). |
| 10 | Spec §6 trust rule (owner + tests + glossary) | Not a built-in OpenMetadata state. | Implement as a small `is_trusted(fqn)` check used by flows and agent tools. |
| 11 | (Added) Semantic graph | OpenMetadata 2.1 has a native RDF knowledge graph (Beta): Apache Jena Fuseki, the `om:` ontology, SPARQL at `/api/v1/rdf/sparql` (admin only), filled by an indexing app. | Optional overlay (`up.sh --semantic-graph`), plus a local DuckDB graph for agent tools that works without it. See `docs/SEMANTIC_GRAPH.md`. Needs your OK (Q12). |

## B. Questions for you

**Q1. Audience and depth.** Who is the reader: data engineers new to agents, AI engineers new to data governance, or both? This sets how much we explain OpenMetadata vs MCP basics.

**Q2. Format.** One long markdown tutorial with a companion code folder (like other tutorials here), a chapter-per-file book, notebooks, or a published HTML page as well?

**Q3. Running example and dataset.** *(Proposed: open ecommerce data. UCI Online Retail II for orders, Open Food Facts for the catalog. Built in `docs/ECOMMERCE_DEMO.md`; confirm or replace.)* Pick a domain the whole tutorial uses. Options: e-commerce orders + product reviews (reviews give Astra vectors a real job), IoT sensor readings, or support tickets. Or do you have your own data?

**Q4. Astra DB: real cloud or local?** Real Astra needs a free account and token per reader. A local Cassandra container keeps everything offline but loses vector/hybrid search and the Data API. Or offer both, with Astra as primary?

**Q5. Vector / hybrid search scope.** Is the RAG / conversational-memory use case in scope, or is Astra only the operational store here?

**Q6. Report representation.** OK to model HTML reports as OpenMetadata Dashboards (see A9)? And where are they stored: local folder served by a tiny HTTP server, Git, or object storage (S3/MinIO)?

**Q7. Agent framework and LLM.** Which runtime drives the agent: Claude Agent SDK, Claude Desktop/Claude Code as the MCP client, LangGraph, or plain tool-use loop? Default proposal: plain Anthropic SDK tool-use loop plus Claude Code as an interactive client.

**Q8. Versions and hosting.** Self-hosted OpenMetadata via Docker Compose (needs ~8 GB RAM) rather than Collate managed? Prefect self-hosted server or Prefect Cloud free tier?

**Q9. Write access for agents.** The spec says the agent may "optionally write new metadata or quality results". Should the tutorial agent write (e.g. add a description, open a test case), or stay read-only with writes done by flows?

**Q10. Phase 5 depth.** Full hardening (RBAC policies, runbooks, game day) or a short closing chapter?

**Q11. Out-of-scope items.** Confirm we skip: DuckDB multi-node (A7), custom OpenMetadata DuckDB connector (A4), Dagster (appendix only), Iceberg/DuckLake (appendix only).

**Q12. Semantic graph scope.** Should agents use OpenMetadata's RDF graph (Beta, admin-only SPARQL), the local DuckDB graph (built), or both? And is the trust rule right: owner + glossary term + passing tests, for the asset and everything upstream of it?

## Sources
- [OpenMetadata Prefect connector](https://docs.open-metadata.org/latest/connectors/pipeline/prefect)
- [prefect-openmetadata (unmaintained)](https://github.com/PrefectHQ/prefect-openmetadata)
- [OpenMetadata MCP reference](https://docs.open-metadata.org/latest/how-to-guides/mcp/reference)
- [DuckDB cassandra community extension](https://duckdb.org/community_extensions/extensions/cassandra)
