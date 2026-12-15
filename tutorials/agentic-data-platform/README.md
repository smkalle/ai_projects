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

**Status:** infrastructure ready, chapters in planning.

| Document | What it is |
| --- | --- |
| [`docs/SETUP.md`](docs/SETUP.md) | **Start here.** Terraform + Docker setup for all three planes |
| [`docs/ECOMMERCE_DEMO.md`](docs/ECOMMERCE_DEMO.md) | **Demo:** open ecommerce data (UCI Online Retail II + Open Food Facts) through every plane |
| [`docs/MERCHANT_SHOP.md`](docs/MERCHANT_SHOP.md) | **Agentic shop:** a UCP merchant over MCP + REST, selling only trusted warehouse data |
| [`docs/ONTOLOGY.md`](docs/ONTOLOGY.md) | **Ontology:** OWL + SKOS + SHACL domain model; glossary, tests, knowledge graph and schema.org derived from it |
| [`docs/SEMANTIC_GRAPH.md`](docs/SEMANTIC_GRAPH.md) | Semantic graph: OpenMetadata's RDF graph and the local DuckDB graph for agents |
| [`bench/README.md`](bench/README.md) | Semantic graph performance investigation, with benchmarks |
| [`docs/presentation.md`](docs/presentation.md) | Talk track for the slide deck |
| [`SPEC.md`](SPEC.md) | Source specification |
| [`docs/TUTORIAL_OUTLINE.md`](docs/TUTORIAL_OUTLINE.md) | Chapters, goals, checkpoints |
| [`docs/CLARIFICATIONS.md`](docs/CLARIFICATIONS.md) | Spec review findings and open questions |

## Quick start

```bash
export ASTRA_API_TOKEN='AstraCS:...'            # Database Administrator token
terraform -chdir=infra/terraform/stacks/astra init
terraform -chdir=infra/terraform/stacks/astra apply
infra/scripts/tf-to-env.sh                      # writes .env
infra/local/up.sh                               # OpenMetadata :8585, Prefect :4200
```

Prefer a cloud VM for OpenMetadata + Prefect? See path B in the setup guide.

Then seed it with open ecommerce data (or run this alone first, no services needed):

```bash
infra/scripts/seed-ecommerce.sh --sample       # offline, seconds
infra/scripts/seed-ecommerce.sh --serve        # real open data → reports on http://localhost:8000
infra/scripts/seed-ecommerce.sh --shop         # …then a UCP shop that AI agents buy from over MCP
```

## Layout

```
agentic-data-platform/
├── SPEC.md                    source specification
├── docs/
│   ├── TUTORIAL_OUTLINE.md    chapters, goals, checkpoints
│   ├── CLARIFICATIONS.md      open decisions + spec review findings
│   └── chapters/              one markdown file per chapter (to come)
├── infra/                     (built, see docs/SETUP.md)
│   ├── versions.env           pinned versions
│   ├── local/                 Docker: OpenMetadata + Prefect (+ Fuseki for the RDF graph)
│   ├── scripts/               healthcheck, tf-to-env, SSM tunnel, seed-ecommerce
│   └── terraform/             modules/{astra,platform-host-aws}, stacks/{astra,aws-host}
├── data/
│   └── ecommerce/             demo data, warehouse, reports (git-ignored; see docs/ECOMMERCE_DEMO.md)
├── src/adp/                   Python package (named adp: `platform` is a stdlib module)
│   ├── ontology/              built: ecommerce ontology (OWL/SKOS/SHACL), bindings, shapes → SQL tests, RDF export
│   ├── semantic_graph/        built: graph store, OpenMetadata + SPARQL clients, agent tools, CLI
│   ├── ecommerce/             built: open data sources, warehouse models + tests, reports, OM/Astra loaders, flow
│   ├── shop/                  built: UCP merchant shop (MCP + REST), trust gate, scripted shopping agent
│   ├── tools/                 (to come) duckdb_query, astra_query, render_report
│   ├── lineage/               (to come) register tables, reports, edges in OpenMetadata
│   ├── flows/                 (to come) Prefect flows: ingest, quality, report
│   └── agent/                 (to come) MCP server for data-plane tools + agent loop
├── bench/                     benchmarks and the performance write-up
├── reports/                   generated HTML (git-ignored except examples)
└── tests/                     offline tests, no cloud keys needed (`pytest -q`)
```

## Prerequisites

- Terraform 1.6+, Docker with 8 GB of RAM (or an AWS account for the VM path), Python 3.11+
- A free Astra DB account
- An LLM API key for the agent chapters

Full details in [`docs/SETUP.md`](docs/SETUP.md).
