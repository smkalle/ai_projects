# Semantic graph

The platform's metadata is a graph. Tables feed tables, columns carry glossary terms,
assets have owners and domains, and test cases guard assets. Agents ask graph questions:

- *What breaks if `raw.orders.amount` changes?* (a downstream walk)
- *Which tables mean "Revenue"?* (term → assets, through related terms)
- *Can I trust `mart.revenue`?* (owner + glossary term + passing tests, for the asset **and
  everything upstream of it**)

The tutorial supports two ways to answer them. Use either one or both.

| | OpenMetadata knowledge graph (RDF) | Local semantic graph (`adp.semantic_graph`) |
| --- | --- | --- |
| What | OpenMetadata 2.1's built-in RDF graph in Apache Jena Fuseki, queried with SPARQL | A DuckDB file built from OpenMetadata's REST API, plus six agent tools |
| Status | Beta in OpenMetadata | Tutorial code, tested offline |
| Needs | Fuseki container, about 2 GB more RAM, admin token for SPARQL | Python only; works offline on a synthetic catalog |
| Best for | Ad-hoc SPARQL, ontology reasoning, OpenMetadata's own graph UI | Fast, deterministic agent tools and the trust rule (Ch 8, Ch 10) |

## 1. OpenMetadata's knowledge graph (RDF + SPARQL)

### Turn it on

```bash
infra/local/up.sh --semantic-graph
```

This adds `infra/local/docker-compose.semantic-graph.yml` to OpenMetadata's compose file:

- It starts a Fuseki container (`openmetadata/fuseki`, pinned in `infra/versions.env`), bound
  to `127.0.0.1:3030` only.
- It sets `RDF_ENABLED=true` and `RDF_ENDPOINT=http://fuseki:3030/openmetadata` on the
  OpenMetadata server and its migration job.

`infra/local/down.sh` stops Fuseki too.

On AWS, set `enable_semantic_graph = true` in `terraform.tfvars` and apply. The VM gets the
same overlay. A `t3.xlarge` (16 GB) has room for it.

### Fill the graph

The graph starts empty. In the OpenMetadata UI, go to **Settings → Applications**, install
**RDF Knowledge Graph Indexing**, and run it. Run it again after big catalog changes, or
give it a schedule.

Check that it worked:

```bash
curl -s -H "Authorization: Bearer $OPENMETADATA_JWT_TOKEN" \
  http://localhost:8585/api/v1/rdf/status
```

### Ask it

SPARQL is served at `/api/v1/rdf/sparql` and needs an admin token. Every downstream asset of
`raw.orders`:

```sparql
PREFIX om: <https://open-metadata.org/ontology/>
SELECT DISTINCT ?fqn WHERE {
  ?src om:fullyQualifiedName "svc.db.raw.orders" .
  ?src om:downstream+ ?dst .
  ?dst om:fullyQualifiedName ?fqn .
}
```

From Python:

```python
from adp.semantic_graph.openmetadata import OpenMetadata, SparqlClient
sparql = SparqlClient(OpenMetadata())     # reads OPENMETADATA_HOST_PORT, OPENMETADATA_JWT_TOKEN
sparql.downstream("svc.db.raw.orders")
sparql.assets_for_term("Glossary.Revenue")
```

> **Not yet checked against a live server:** the exact JSON body that the SPARQL POST
> endpoint accepts. `SparqlClient` sends `{"query", "format", "inference"}`. If your server
> rejects it, use GET with the same query parameters.

## 2. Local semantic graph (`adp.semantic_graph`)

### Model

Two DuckDB tables. The ontology maps each node kind and edge kind to OpenMetadata's `om:`
terms (`ontology.py`), so the same question has the same meaning in SPARQL and in SQL.

```
sg_node(fqn PRIMARY KEY, kind, name, description, status)
sg_edge(src, dst, kind)
```

| Edge | From → to | OpenMetadata source |
| --- | --- | --- |
| `feeds` | upstream → downstream (table or column) | lineage API, including column lineage |
| `has_column` | table → column | table entity |
| `tagged` | asset or column → glossary term | tags with `source: Glossary` |
| `owned_by`, `in_domain` | asset → owner / domain | `owners`, `domains` |
| `tested_by` | asset → test case | test case `entityLink` (column tests attach to their table) |
| `related` | term → term | glossary `relatedTerms` |
| `represents`, `maps_to`, `refers_to`, `about`, `broader`, `denotes` | table / column / term → ontology concept | the manifest's `ontology` section ([ONTOLOGY.md](ONTOLOGY.md#7-in-the-semantic-graph)) |

### Use it

```bash
pip install -e '.[dev]'

# offline, synthetic catalog (raw → stg → int → mart → dashboards)
adp-graph build --synthetic 2000 --db graph.duckdb

# or from your OpenMetadata
export OPENMETADATA_HOST_PORT=http://localhost:8585/api OPENMETADATA_JWT_TOKEN=...
adp-graph build --openmetadata --db graph.duckdb

adp-graph ask --db graph.duckdb impact raw.orders
adp-graph ask --db graph.duckdb is_trusted mart.revenue
adp-graph trust-report --db graph.duckdb --untrusted-only
```

The six agent tools in `tools.py` return plain JSON, so Chapter 10 can register them as
MCP tools without adapters:

| Tool | Question |
| --- | --- |
| `describe(fqn)` | What is this, who owns it, which terms and tests does it have? |
| `impact(fqn)` | What is downstream, grouped by kind? |
| `lineage_upstream(fqn)` | Where does the data come from? |
| `find_by_term(term)` | Which assets carry this term, or a related term? |
| `find_by_concept(concept)` | Which tables hold this ontology concept (`eco:price`), or a narrower one? |
| `is_trusted(fqn)` | Does it pass the trust rule, and which upstream assets fail it? |

Lists are capped at 200 items with a `truncated` flag, so one call can't flood an agent's
context.

### The trust rule

An asset is **trusted** when it has an owner, at least one glossary term (on the asset or on
one of its columns), at least one quality test, and every test's latest result is `Success`. It is also
**untrusted** when any asset upstream of it fails those checks. `is_trusted` returns the asset's
own reasons and the list of failing upstream assets.

### Keeping it correct

- `tests/test_semantic_graph.py` covers a small hand-checked catalog (`tiny_catalog()`). It
  also compares every answer on random 400-asset catalogs with `tests/reference.py`, a
  separate dict-and-BFS implementation written only to be obviously right.
- `tests/test_semantics_edge_cases.py` covers cycles, self-loops, diamonds (shortest depth
  wins), unknown assets, an empty graph, dangling test references, reloads, and direct SQL
  writes followed by `refresh()`.

```bash
pytest -q
```

### Performance

The store keeps DuckDB as the store of record but answers walks and the trust rule from an
in-memory adjacency index. On a 4,000-asset catalog that makes an agent session and the
full trust report orders of magnitude faster than the first version. How this was found, the
ideas that were rejected, and the measured numbers are in
[`bench/README.md`](../bench/README.md).

If you write to `sg_node` / `sg_edge` with your own SQL, call `graph.refresh()` afterwards.
`SemanticGraph.load()` does this for you.
