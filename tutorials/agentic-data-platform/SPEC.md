# Technical Specification: Agentic Data Platform

> Source specification for this tutorial, kept as supplied. Where the tutorial
> departs from it, the reason is in [`docs/CLARIFICATIONS.md`](docs/CLARIFICATIONS.md).

(Data Plane + Control Plane + Orchestration)

## 1. Overview
A lean, AI-native data platform that separates:
- **Data plane**: systems that store, query, and materialise data (DuckDB + Astra DB + HTML reports)
- **Control plane**: governed metadata, lineage, semantics, ontology, and data quality (OpenMetadata)
- **Orchestration plane**: repeatable flows that connect the two and expose capabilities to agents (Prefect)

The design prioritises agent-driven "choose your own adventure" analysis while keeping humans in the loop for ownership, quality, and business meaning.

## 2. High-Level Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                        AI Agents / Users                     │
│         (via MCP tools + defined data-plane tools)           │
└───────────────────────────┬─────────────────────────────────┘
                            │
┌───────────────────────────▼─────────────────────────────────┐
│                    Control Plane                             │
│                      OpenMetadata                            │
│  • Catalog & Discovery                                      │
│  • Lineage (table + column)                                 │
│  • Data Quality & Observability                             │
│  • Glossary / Ontology / Domains / Metrics                  │
│  • Ownership, Contracts, Policies                           │
│  • MCP Server for agents                                    │
└───────────────────────────┬─────────────────────────────────┘
                            │ metadata, quality, lineage
┌───────────────────────────▼─────────────────────────────────┐
│                 Orchestration Plane                          │
│                         Prefect                              │
│  • Ingestion, transformation, quality runs                   │
│  • Report generation flows                                   │
│  • Metadata sync & lineage emission                          │
│  • Agent-triggered or scheduled runs                         │
└───────────────┬───────────────────────────┬─────────────────┘
                │                           │
┌───────────────▼──────────┐   ┌────────────▼─────────────────┐
│      Data Plane          │   │       Data Plane             │
│       Astra DB           │   │        DuckDB                │
│  • Operational / NoSQL   │   │  • Analytical SQL            │
│  • Vector + hybrid search│   │  • In-process or server      │
│  • Multi-region          │   │  • File / attached sources   │
│  • CQL + Data API        │   │  • Cassandra extension       │
└──────────────────────────┘   └──────────────────────────────┘
                │
┌───────────────▼─────────────────────────────────────────────┐
│                    Output Layer                              │
│              Automated HTML Reports                          │
│   (Jinja2 / Plotly / agent-generated, stored + linked)       │
└─────────────────────────────────────────────────────────────┘
```

## 3. Component Specifications

### 3.1 Control Plane: OpenMetadata
- Role: Single source of truth for metadata, semantics, lineage, and quality.
- Key capabilities used:
  - Catalog of tables, views, pipelines, reports, ML models
  - Column-level lineage and impact analysis
  - Data quality tests, profiling, freshness, incidents
  - Business glossary, classifications, domains, hierarchical metrics, data products
  - Ownership, tags, data contracts
  - MCP server so agents can query context ("what does this table mean?", "is it fresh?", "what breaks if I change this column?")
- Connectors to configure:
  - Cassandra / DataStax Astra DB (supported, currently BETA)
  - Prefect (native connector for flows, tasks, run history)
  - DuckDB (custom or community connector; or metadata via Prefect flows / OpenLineage)
- Deployment: Self-hosted (Docker Compose or Kubernetes) or Collate managed.

### 3.2 Data Plane

**Astra DB (DataStax / IBM watsonx.data)**
- Role: Operational and vector store.
- Use cases: High-write operational data, conversational memory, RAG document store, hybrid search.
- Interfaces: CQL, Data API (JSON/collections), drivers.
- Features leveraged: Serverless, multi-region, tunable consistency, vector search, hybrid search.

**DuckDB**
- Role: Analytical engine for exploratory and production analytics.
- Modes: Embedded (in agent/runtime), or DuckDB server / DuckDB Scales for multi-node.
- Use cases: Complex SQL analytics, joins across files or attached sources, fast ad-hoc queries by agents, materialisation of report datasets.
- Integration options:
  - Community Cassandra extension for direct queries against Astra
  - Query Parquet/Iceberg/CSV on object storage
  - Python/JS bindings for report generation and agent tools

**HTML Report Layer**
- Role: Primary consumption surface for bespoke analysis.
- Implementation: Prefect flows (or agent runs) that:
  1. Execute DuckDB queries
  2. Render results with Jinja2 + Plotly/Altair/etc.
  3. Store HTML artefacts (object storage or Git)
  4. Register the report as an asset in OpenMetadata with lineage back to source tables

### 3.3 Orchestration Plane: Prefect
- Role: Makes the platform a "repeatable system/flow".
- Responsibilities:
  - Scheduled and event-driven ingestion / transformation
  - Running OpenMetadata quality tests and profilers
  - Emitting lineage (via OpenLineage or direct OpenMetadata API)
  - Generating and publishing HTML reports
  - Exposing flows as tools to agents (or via FastMCP)
- Integration with OpenMetadata: Native Prefect connector + optional community `prefect-openmetadata` patterns for driving ingestion workflows.

## 4. Core Data Flows
1. **Ingestion & Metadata Capture**: Source → Astra DB / object storage → Prefect flow → OpenMetadata (schema, ownership, tags) + lineage.
2. **Analytical Work**: Agent or user → OpenMetadata (context) → DuckDB query (direct or via Cassandra extension) → results.
3. **Quality & Trust**: Prefect schedules OpenMetadata test suites → results written back → visible on assets and lineage graph.
4. **Report Generation**: Agent or flow → DuckDB analysis → HTML report → stored → registered in OpenMetadata with full lineage.
5. **Agent Loop**: Agent calls OpenMetadata MCP for context/quality/lineage → chooses tools (DuckDB, Astra, report generator) → executes → optionally writes new metadata or quality results.

## 5. Integration & Extensibility Points
- **Agent interface**: OpenMetadata MCP + custom tools for DuckDB execution, Astra queries, and report generation.
- **Lineage**: Prefer OpenLineage events from Prefect + DuckDB query parsing where possible; fall back to OpenMetadata API.
- **Semantics**: Maintain glossary and metrics in OpenMetadata; expose via MCP so agents use consistent business definitions.
- **Future extensions**: Object storage + open table formats (Iceberg/DuckLake) under DuckDB; additional BI tools if HTML reports are insufficient; Dagster as alternative orchestrator.

## 6. Non-Functional Requirements
- **Governance**: All production assets must have owners, quality tests, and glossary links in OpenMetadata before agents can treat them as trusted.
- **Observability**: Prefect run history + OpenMetadata quality/lineage provide end-to-end visibility.
- **Security**: Role-based access in OpenMetadata; Astra application tokens; Prefect deployment permissions.
- **Cost & Operations**: Astra serverless + DuckDB in-process to minimise always-on infrastructure; OpenMetadata and Prefect can start on modest hardware.
- **AI readiness**: Context (OpenMetadata) and execution (DuckDB/Astra) are cleanly separated so agents can reason first, then act.

## 7. Implementation Phases (suggested)
1. Stand up OpenMetadata + Prefect; connect Astra DB metadata.
2. Add DuckDB analytical layer and basic HTML report flows with lineage.
3. Define glossary, domains, and quality tests for critical assets.
4. Expose MCP + data-plane tools to agents; iterate on agent-driven analysis patterns.
5. Harden observability, access control, and operational runbooks.
