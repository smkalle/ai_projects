# Ontology: what the data means, as the platform's foundation

The platform already knew where data lives (tables, columns, lineage) and whether to trust it
(owners, glossary terms, tests). The ontology adds what the data *is*: an order line, a product,
an offer, a price in pence. It is one file, and everything else that talks about meaning is now
derived from it:

| Derived from the ontology | Where |
| --- | --- |
| The `Ecommerce` glossary: 19 terms, definitions, related terms | `models.TERMS`, OpenMetadata glossary |
| Each glossary term's concept IRI and schema.org mappings | OpenMetadata `iri`, `conceptMappings` |
| 28 data quality tests (from SHACL shapes and keys), next to 39 hand-written ones | `models.MODELS`, OpenMetadata test cases, trust rule |
| Checks that table and column glossary tags agree with what the rows are | `adp-ontology lint`, `tests/test_ontology.py` |
| Concept nodes in the semantic graph, and the `find_by_concept` agent tool | `adp-graph ask … find_by_concept eco:price` |
| The warehouse as a knowledge graph (RDF), with SPARQL examples | `adp-ontology export`, `adp-ontology sparql` |
| schema.org JSON-LD on the shop's product pages; ontology IRIs in UCP product metadata | `adp-shop` |

```
src/adp/ontology/
├── ecommerce.ttl     OWL classes and properties + SKOS glossary, aligned to schema.org
├── shapes.ttl        SHACL: what valid data looks like
├── vocab.py          load it: hierarchy, glossary, domains/ranges, shapes
├── binding.py        how a table maps to it (R2RML-like, declared next to each model)
├── compile.py        shapes → SQL tests
├── lint.py           bindings vs ontology vs glossary tags vs column types
├── export.py         tables → N-Triples
├── shacl.py          pyshacl, the reference the SQL compiler is tested against
├── cli.py            adp-ontology
└── queries/*.rq      SPARQL examples
```

## 1. The model

Namespace `eco:` = `https://ontology.adp.example/ecommerce#`. `adp-ontology describe` prints it:

```
classes (glossary term, schema.org alignment):
  eco:Customer                [Customer]
  eco:Market                  [Market]            schema:Country
  eco:Offer                   [Offer]             schema:Offer
  eco:Order                   [Order]             schema:Order
    eco:AgentOrder              [Agent Order]
    eco:Cancellation            [Cancellation]
  eco:OrderLine               [Order Line]        schema:OrderItem
    eco:AgentOrderLine
    eco:CancellationLine
    eco:ChargeLine
    eco:SaleLine
    eco:StockWriteOff           [Stock Write-off]
  eco:Product                 [Product]           schema:Product
    eco:FoodProduct             [Food Product]
    eco:SalesProduct            [Sales Product]
  eco:ProductCategory         [Product Category]  schema:CategoryCode
  eco:ShoppingAgent                               (⊑ prov:SoftwareAgent)
```

- **Classes and properties are OWL.** Each property has a domain, a range (an `xsd:` type or a
  class) and, for amounts, a unit (`eco:unit "GBP pence"`). Prices form a hierarchy:
  `eco:listPrice`, `eco:unitPrice`, `eco:unitPriceMinor` and `eco:typicalPrice` are all
  `eco:price`. Identifiers (`stockCode`, `gtin`, `orderId`, `customerId`) are `eco:identifier`
  and sub-properties of their schema.org counterparts (`schema:sku`, `schema:gtin`, ...).
- **Glossary terms are SKOS concepts** in the scheme `eco:Glossary`, with `skos:prefLabel`,
  `skos:definition` and `skos:related`. A term can be a class (Order), a property (List Price,
  Nutri-Score) or a plain concept (Shop Catalog, Net Revenue). The 15 definitions the demo had
  are unchanged; the ontology added Sales Product, Food Product, Offer and Stock Write-off.
- **schema.org alignment** uses `rdfs:subClassOf` / `rdfs:subPropertyOf` where the meaning is
  the same or narrower, and `skos:exactMatch` / `closeMatch` / `broadMatch` for the glossary.

## 2. Bindings: what each table's rows are

A model says what one row is, what identifies it, and which column holds which property:

```python
Model("mart.shop_catalog", ...,
    binding=Binding(
        "eco:Offer", ("sku",),
        props={"title": "eco:name", "list_price_minor": "eco:listPrice", "currency": "eco:priceCurrency"},
        links={"sku": Link("eco:itemOffered", "eco:SalesProduct")},
    ))
```

`types` refines the class row by row (first match wins). `stg.order_lines` is the interesting one:

```python
types=(("line_type = 'product' AND is_cancellation", "eco:CancellationLine"),
       ("line_type = 'product' AND quantity < 0 AND unit_price = 0", "eco:StockWriteOff"),
       ("line_type = 'product'", "eco:SaleLine")),        # everything else: eco:OrderLine (ChargeLine)
```

Nine tables are bound. Four aggregates (`monthly_revenue`, `product_performance`,
`catalog_category_summary`, `agent_sales`) are not one-row-per-thing, so they declare `about`
instead (`about=("eco:NetRevenue", "eco:GrossRevenue", "eco:Market")`). Raw tables are the
datasets as published and may stay unbound; the shop's `raw.shop_order_lines` is bound because
its rows are already agent order lines.

### What writing the binding found

Writing the shapes meant answering "what is a sale line?" precisely, and the real data did not
agree with the obvious answer (quantity > 0):

- **3,393 product lines** are not cancellations but have a negative quantity, a price of 0 and
  no customer. Their descriptions say "damages", "missing", "check", "thrown away". They are
  **stock write-offs**, not sales, so the binding classes them as `eco:StockWriteOff`, which has
  no "quantity > 0" rule. `adp-ontology sparql written_off_products` lists the worst products.
- They are also where most of the **353 nameless stock codes** behind the trust-gate story come
  from: re-typing these lines in `stg.order_lines` would remove 297 of them. The tutorial keeps
  `stg.order_lines` as it is (the failing test is the demo's teaching point), and the exercise in
  [ECOMMERCE_DEMO.md](ECOMMERCE_DEMO.md#4-the-trust-gate-end-to-end) still fixes all 353.
- No non-cancellation product line has a negative quantity and a positive price, no line has
  quantity 0, and every cancellation product line has quantity < 0: the shapes below hold.

## 3. Shapes become tests

`shapes.ttl` says what valid data looks like, per class:

| Shape | Rules |
| --- | --- |
| `SalesProductShape` | stock code and name required |
| `FoodProductShape` | GTIN required, `^[0-9]{8}([0-9]{4,6})?$`; name and category required; Nutri-Score in A-E; NOVA group in 1-4 |
| `OrderShape` | order ID and time required |
| `OrderLineShape` | quantity, time and order required |
| `SaleLineShape` | quantity > 0; unit price required and ≥ 0; product required |
| `CancellationLineShape` | quantity < 0; product required |
| `AgentOrderLineShape` | quantity > 0; unit price in pence required and > 0; product required |
| `CustomerShape` | customer ID required |
| `OfferShape` | name required; list price required and > 0; currency `^[A-Z]{3}$`; product required |

`compile.py` turns each constraint, on each bound table whose rows it applies to, into a SQL test:

- A rule on every row becomes the platform's standard `not_null` or `accepted_values` test, which
  OpenMetadata knows. Anything else, or a rule for some rows only (sale lines, not all order
  lines), becomes a query that returns the violating rows, named `onto_<column>_<rule>[_<class>]`:
  `onto_quantity_above_sale_line`, `onto_list_price_minor_above`, `onto_product_code_pattern`.
- The binding's key adds `unique` (and `not_null` for a one-column key).
- A rule an existing test already checks is not added again: `SalesProductShape`'s "name
  required" *is* `stg.products.description_not_null`, the test that fails on purpose. The
  hand-written `list_price_positive` was removed: `OfferShape` now generates the same check.

```bash
adp-ontology tests stg.order_lines
#   have invoice_ts_not_null                      eco:OrderLineShape eco:orderedAt min_count
#   new  invoice_not_null                         eco:OrderLineShape eco:partOfOrder min_count
#   new  onto_quantity_above_sale_line            eco:SaleLineShape eco:quantity min_exclusive
#   new  onto_quantity_below_cancellation_line    eco:CancellationLineShape eco:quantity max_exclusive
#   ...
```

The generated tests run with the rest (`adp-ecommerce build`), go to OpenMetadata as test cases,
and count in the trust rule. **Real data: 65 of 67 tests pass** (the two `description_not_null`
failures, as before); the shop catalog stays trusted.

### Checked against a SHACL engine

`adp-ontology validate` exports the warehouse, runs **pyshacl** with the same shapes, and puts
its violations next to the SQL tests, per shape and property. On the sample both report exactly
one thing, the planted nameless products. `tests/test_ontology.py` then plants one violation of
each kind of constraint (minCount, `sh:in`, pattern, minExclusive, on four tables) and checks that
SQL and SHACL flag the same six (shape, property) pairs.

The comparison found a real gap on its first run: SHACL reported agent orders without an order ID
or time. They existed only as references from agent order lines, so no table described them and no
SQL test could check them. `core.agent_orders` now makes them entities (bound to
`eco:AgentOrder`), and the two engines agree.

## 4. Lint

`adp-ontology lint` (and `tests/test_ontology.py`) fail when:

- a binding names a class or property the ontology does not define, or binds a datatype property
  as a link (or the reverse);
- a property is used outside its domain, or a link points outside its range;
- a column's DuckDB type cannot hold the property's range (`--types` reads the built warehouse);
- a shape requires a property that no column holds, or uses a constraint the compiler cannot check;
- the glossary tags disagree with the binding: the table must carry the term of its class (or an
  ancestor's), a link column the term of its target, a column holding a glossary property
  (List Price, Nutri-Score) that term. This is why `mart.shop_catalog` is now tagged Offer, and
  `raw.shop_order_lines` Order Line;
- a stg, core or mart model says neither what its rows are nor what it is about.

## 5. The knowledge graph

```bash
adp-ontology export --out kg.nt              # N-Triples; --limit N rows per table, --table to pick
adp-ontology sparql top_products             # export in memory + ontology, then run the query
```

Rows become resources `https://data.adp.example/ecommerce/<Class>/<key>`. The class in the IRI
is the binding's (Order, not Cancellation), so tables about the same thing describe the same
resource: an order line's product *is* the `stg.products` row, the shop's offer is *for* it, and
`stg.customers` and `mart.customer_rfm` add properties to one customer node. Every resource says
which table it came from (`prov:wasDerivedFrom`), and the bindings are in the graph too
(`eco:represents`, `eco:mapsTo`), so SPARQL can ask about data and metadata together.

| Bundled query | Question |
| --- | --- |
| `instances_by_class` | How many of each class, following the hierarchy (a sale line is an order line)? |
| `where_are_prices` | Which tables and columns hold any kind of price, and in which unit? (metadata only) |
| `top_products` | Best sellers from sale lines, named from the product table |
| `offer_vs_typical_price` | Offers furthest from the product's typical price, converting pence to pounds |
| `customers_by_market` | Customers and Champions per market, across two tables |
| `written_off_products` | Products with the most stock written off (none in the sample) |

Sizes: the sample is 52,000 triples (SPARQL in rdflib takes about 2 s). The real data is
**10.8 million triples, 1.9 GB of N-Triples, exported in 36 s**. That is too big for rdflib or
pyshacl in memory: load it into a triple store, for example a Fuseki dataset of its own (not
OpenMetadata's `openmetadata` dataset):

```bash
# not run here: any store with the SPARQL Graph Store Protocol works the same way
curl -X POST -H 'Content-Type: application/n-triples' --data-binary @kg.nt \
  http://localhost:3030/ecommerce/data
```

## 6. In OpenMetadata

Glossary terms now carry the concept they name and its alignments, in the fields OpenMetadata
2.x has for this (checked against the 2.1.1 schemas, `createGlossaryTerm` and
`type/conceptMapping`):

```json
{"glossary": "Ecommerce", "name": "product", "displayName": "Product", "description": "...",
 "iri": "https://ontology.adp.example/ecommerce#Product",
 "conceptMappings": [{"conceptIri": "https://schema.org/Product", "mappingType": "EXACT_MATCH",
                      "source": "ecommerce.ttl"}]}
```

The glossary stays flat; the hierarchy lives in the Turtle file and in the local semantic graph.
OpenMetadata 2.1 can also import the ontology itself, turning `rdfs:subClassOf` and
`skos:broader` into parent terms and `skos:*Match` into concept mappings. That endpoint was read
in the 2.1.1 source but **not run against a server**:

```bash
curl -X PUT "$OPENMETADATA_HOST_PORT/v1/glossaries/name/Ecommerce/importRdf?format=turtle&dryRun=true" \
  -H "Authorization: Bearer $OPENMETADATA_JWT_TOKEN" -H 'Content-Type: text/turtle' \
  --data-binary @src/adp/ontology/ecommerce.ttl
```

## 7. In the semantic graph

`adp-ecommerce graph` adds the ontology to the local graph: a `concept` node per class, property
and glossary concept (named by CURIE, `eco:Order`), and these edges:

| Edge | From → to |
| --- | --- |
| `represents` | table → class of its rows (and of each row type) |
| `maps_to` | column → property it holds |
| `refers_to` | link column → class of the thing it identifies |
| `about` | aggregate table → concept it summarises |
| `broader` | concept → parent (subclass, subproperty) |
| `denotes` | glossary term → concept |

`find_by_concept` follows the hierarchy, which tags cannot:

```bash
adp-graph ask --db data/ecommerce/graph.duckdb find_by_concept eco:price
# mart.shop_catalog.list_price_minor (eco:listPrice), raw.shop_order_lines.unit_price_minor,
# stg.order_lines.unit_price, stg.products.typical_price
adp-graph ask --db data/ecommerce/graph.duckdb find_by_concept eco:Order
# core.orders (represents Order, Cancellation), core.agent_orders (AgentOrder), the order_id and
# invoice columns that point at orders, and mart.agent_sales (about AgentOrder)
```

## 8. In the shop

Each product page (`/products/{sku}`) carries schema.org JSON-LD built from the alignments
(`eco:SalesProduct` is a `schema:Product`, `eco:Offer` a `schema:Offer`, list price in pence
becomes `schema:price` in pounds), with the knowledge graph's IRIs as `@id`. UCP product
`metadata` gains `ontology_class`, `ontology_iri` and `product_iri`, so an agent can look the
product up in the knowledge graph or the catalog.

## 9. What has been verified

| Check | Status |
| --- | --- |
| Ontology and shapes parse (rdflib 7.6); lint clean, column types included | Run, sample and real data |
| Generated tests on the real data: 65 of 67 pass, shop catalog trusted | Run |
| SQL tests and pyshacl 0.40 agree, on the sample and with planted violations | Run (`tests/test_ontology.py`) |
| Real-data export: 10.8M triples, 3,393 stock write-offs | Run |
| SHACL on the full real-data graph | **Not run** (too big for pyshacl in memory) |
| `iri` / `conceptMappings` bodies against the OpenMetadata 2.1.1 schemas | Checked; **not sent to a live server** |
| `importRdf`, `exportOntology` in OpenMetadata; loading the export into Fuseki | **Not run** |

Known limits: an export with `--limit` cuts references, so `validate --limit` reports missing
targets that exist in the full data. Agent orders ship to ISO country codes, which are not linked
to `eco:Market` (the retail data names countries).
