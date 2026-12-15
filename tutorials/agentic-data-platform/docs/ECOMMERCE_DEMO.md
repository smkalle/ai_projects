# Open ecommerce data platform: the demo

This demo seeds the platform with **real, openly licensed ecommerce data** and runs it through
every plane: a DuckDB warehouse with data quality tests, a semantic graph with a trust gate,
HTML reports, the OpenMetadata catalog, Astra DB product search, and a Prefect flow.

```bash
infra/scripts/seed-ecommerce.sh --sample   # offline, generated data, seconds
infra/scripts/seed-ecommerce.sh --serve    # real open data, then open http://localhost:8000
infra/scripts/seed-ecommerce.sh --live     # also publish to OpenMetadata and load Astra DB
```

## 1. The data

| Dataset | What it is | Licence | Size used |
| --- | --- | --- | --- |
| [UCI Online Retail II](https://doi.org/10.24432/C5CG6D) | Every order line of a UK online gift retailer, Dec 2009 to Dec 2011 | CC BY 4.0 | 1,067,371 lines, 53,628 invoices, 5,942 customers, 43 countries (45 MB download) |
| [Open Food Facts](https://world.openfoodfacts.org) | Crowd-sourced product catalog: brands, categories, Nutri-Score, NOVA, ingredients | ODbL 1.0 (images CC BY-SA) | ~800 UK products in 8 categories via the search API |

They are two separate domains (**Sales** and **Catalog**), as in a real company where order
data and the product catalog come from different systems. They are not joined.

**Licences, in practice.** Nothing is committed: the data lives in `data/ecommerce/`
(git-ignored). If you publish something built from it, credit UCI (*Chen, D. (2012). Online
Retail II. UCI Machine Learning Repository*) for the sales data. A database derived from Open
Food Facts must itself be shared under the ODbL. The reports print both attributions.

**No network?** `--sample` generates a small stand-in with the same schemas and the same kinds
of problems (`src/adp/ecommerce/sources/sample.py`). The tests use it.

## 2. What runs

```
fetch ─► raw ─► stg ─► core ─► mart ─► reports (HTML, trust-gated)
           │      │       │       │        │
           └──────┴─ tests per model ──────┴─► catalog.json ─► semantic graph ─► OpenMetadata
                                                                     │
                                         trusted products only ─► Astra DB ($vectorize search)
```

| Layer | Models | Owner |
| --- | --- | --- |
| raw | `online_retail_lines`, `off_products` (as published); `shop_order_lines` (agent orders from the [shop](MERCHANT_SHOP.md)) | data-platform, commerce-team |
| stg | `order_lines`, `products`, `customers`, `catalog_products` | sales-analytics, catalog-team |
| core | `orders`; `agent_orders` | sales-analytics, commerce-team |
| mart | `monthly_revenue`, `product_performance`, `customer_rfm`, `catalog_category_summary`; `shop_catalog`, `agent_sales` | sales-analytics, catalog-team, commerce-team |
| reports | `sales_overview`, `product_performance`, `catalog_overview` | sales-analytics, catalog-team |

Every model in `src/adp/ecommerce/models.py` declares its description, owner, domain,
glossary terms (19 in the `Ecommerce` glossary), column docs, tests, and column lineage for the
columns that matter. Table lineage is read from the SQL, so it cannot drift from what runs.

The glossary comes from the [ontology](ONTOLOGY.md), and so do 28 of the 67 tests: each model
says what its rows are (`binding`), and the ontology's SHACL shapes become SQL tests on it.

## 3. What the real data taught us

Profiling the real file turned up these problems. Each is handled in a named, tested place:

| Finding (real numbers) | Where it is handled |
| --- | --- |
| The two workbook sheets overlap on 1-9 Dec 2010: **22,523 rows appear twice** | `stg.order_lines` keeps those days from the second sheet only |
| **11,812 further identical lines** on the same invoices | merged into one line (quantities summed), so revenue is unchanged (`tests/test_ecommerce.py` checks this) |
| **243,007 lines (22.8%) have no customer** (guest checkout) | kept for revenue, excluded from customer models |
| **19,041 cancellation lines** on 8,292 invoices starting with `C` | `is_cancellation`, and net vs gross revenue |
| Service codes mixed with products: `POST`, `DOT`, `M`, `D`, `BANK CHARGES`, `AMAZONFEE`, gift vouchers, test items | `line_type`; revenue models use `product` lines only |
| **353 stock codes never have a description** | **not fixed: the `description_not_null` test fails on purpose** (see §4) |
| 15 Open Food Facts products with no name; 186 category tags not in taxonomy form (`en:Botanas`) | named products only; malformed tags dropped and counted |

Result on the real data: **65 of 67 tests pass**, net revenue £19.0M over two years
(UK £16.2M), 45,336 orders, 5,881 customers in RFM segments.

## 4. The trust gate, end to end

The platform's trust rule (Chapter 8): an asset is trusted when it has an owner, a glossary
term and passing tests, **and everything upstream of it does too**.

- `stg.products` fails `description_not_null` (353 rows). So `mart.product_performance` is
  untrusted, its own copy of the test fails too, and the **Product performance report is
  blocked**. Its page lists the failing table instead of numbers.
- Sales overview and Catalog overview read only trusted tables, so they are rendered.
- Astra DB gets catalog products, but not the Online Retail stock items: they come from the
  untrusted `stg.products`.

Ask the graph why:

```bash
adp-graph ask --db data/ecommerce/graph.duckdb is_trusted adp_reports.product_performance
# trusted: false, untrusted_upstream: [mart.product_performance, stg.products]
adp-graph ask --db data/ecommerce/graph.duckdb impact adp_duckdb.ecommerce.raw.online_retail_lines.description
# column lineage: stg.order_lines.description → stg.products.description → mart.product_performance.description
adp-graph ask --db data/ecommerce/graph.duckdb find_by_term Ecommerce.net-revenue
```

**Exercise: fix it.** All 353 codes appear only on zero-price lines with no description. They
look like stock adjustments, not sales. In `stg.order_lines`, add
`WHEN description IS NULL AND unit_price = 0 THEN 'adjustment'` just before `ELSE 'product'`,
then run `adp-ecommerce build` and `adp-ecommerce report`. Checked against the real data:
**67 of 67 tests pass**, and net revenue stays exactly £18,981,261.50, so the report renders.
(The [ontology](ONTOLOGY.md#what-writing-the-binding-found) explains where most of these lines
come from: stock write-offs.)

## 5. Each step on its own

```bash
pip install -e '.[demo]'                      # duckdb, pyarrow, httpx, python-calamine, astrapy
adp-ecommerce fetch                           # or --source online-retail | openfoodfacts | sample
adp-ecommerce build                           # models + 67 tests → data/ecommerce/warehouse.duckdb
adp-ecommerce report                          # graph + gated reports (--allow-untrusted to override)
adp-ecommerce publish-openmetadata --dry-run  # writes openmetadata-requests.json
adp-ecommerce load-astra --dry-run            # writes astra-products.jsonl
```

Open Food Facts asks API clients to identify themselves: set
`OFF_USER_AGENT="your-app/1.0 (you@example.com)"`. Its search API allows about 10 requests a
minute. The fetch spaces requests out, retries when the server is busy, and caches every page.

### OpenMetadata

`publish-openmetadata` (needs `OPENMETADATA_HOST_PORT`, default `http://localhost:8585/api`, and
`OPENMETADATA_JWT_TOKEN`) creates or updates, with idempotent PUTs:

- teams and domains
- the `Ecommerce` glossary with related terms
- a `CustomDatabase` service `adp_duckdb` with 11 tables (typed columns, owners, domain, glossary tags)
- a `CustomDashboard` service with the 3 reports
- table and column lineage
- 31 test cases with their latest results

The bodies were checked against the OpenMetadata **2.1.1** JSON schemas and test definitions,
but **not yet sent to a live server**. Run `--dry-run` first and look at the file.

With the RDF knowledge graph on (`docs/SEMANTIC_GRAPH.md`), run the indexing app after
publishing, and the same questions work in SPARQL.

### Astra DB

`load-astra` writes trusted products to a `products` collection with server-side embeddings
(`$vectorize`; provider and model from `ASTRA_VECTORIZE_PROVIDER` / `ASTRA_VECTORIZE_MODEL`,
default NVIDIA). Then:

```bash
adp-ecommerce search "something warm to drink in the evening" --source open_food_facts
```

**Not yet run against a live Astra database.** In particular, check that your region offers
the default vectorize provider.

### Prefect

```bash
pip install -e '.[demo,flows]'
PREFECT_API_URL=http://localhost:4200/api python -m adp.ecommerce.flow --source sample   # one run
PREFECT_API_URL=http://localhost:4200/api python -m adp.ecommerce.flow --serve           # nightly 02:00
```

A failing data quality test does not fail the flow: it blocks the affected reports and
products, and the run summary lists them.

## 6. What has been verified

| Check | Status |
| --- | --- |
| Download, checksum and parse of Online Retail II; Open Food Facts search with retries | Run against the real services |
| Warehouse build, 67 tests, reports, semantic graph on the real data | Run (12 s after the first download) |
| Offline test suite (`pytest -q`: sample data, manifest consistency, trust gate, dry runs) | Passing |
| Prefect flow (Prefect 3.9.8, temporary local server) | Run with `--source sample` |
| OpenMetadata publish | Request bodies checked against the 2.1.1 schemas; **not sent to a live server** |
| Astra DB load and search | Documents built and checked; **not run against Astra** |
