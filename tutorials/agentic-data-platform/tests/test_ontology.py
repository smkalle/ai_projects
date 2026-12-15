"""The domain ontology: parsing, the glossary, bindings and lint, shapes compiled to SQL tests (and
checked against a SHACL engine), the knowledge-graph export and SPARQL, concepts in the semantic
graph, OpenMetadata concept mappings, and schema.org on the shop's product pages.

Offline: the sample data, rdflib, and pyshacl when installed (the `ontology` or `dev` extra).
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import replace

import duckdb
import pytest
from rdflib import Graph, URIRef

from adp.ecommerce import catalog, models, openmetadata_publish, pipeline
from adp.ecommerce.paths import DataDir
from adp.ontology import Binding, Link, load
from adp.ontology import cli as onto_cli
from adp.ontology.compile import checks
from adp.ontology.export import instance_iri, ntriples
from adp.ontology.lint import lint
from adp.semantic_graph import SemanticGraph, tools

quiet = lambda *a: None
# OpenMetadata 2.1.1 type/conceptMapping.json: mappingType enum, and the only properties allowed
OM_MAPPING_TYPES = {"EXACT_MATCH", "CLOSE_MATCH", "BROAD_MATCH", "NARROW_MATCH", "RELATED_MATCH", "SAME_AS"}
OM_MAPPING_KEYS = {"conceptIri", "mappingType", "schemeIri", "source"}


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    d = DataDir(tmp_path_factory.mktemp("onto"))
    pipeline.fetch(d, "sample", log=quiet)
    pipeline.build(d, log=quiet)
    pipeline.graph(d, log=quiet)
    return d


def _con(path):
    return duckdb.connect(str(path), read_only=True)


def _graph(con) -> Graph:
    g = Graph()
    g.parse(data="\n".join(ntriples(con, models.MODELS, load(), catalog.table_fqn)), format="nt")
    return g


# ------------------------------------------------------------------------------ the ontology
def test_ontology_parses_and_is_the_glossary():
    onto = load()
    assert len(onto.classes()) >= 15 and len(onto.properties()) >= 30
    assert {t.label for t in onto.glossary()} == set(models.TERMS)
    for t in onto.glossary():
        assert t.definition, t.label
        assert all(r in models.TERMS for r in t.related)
        assert all(kind in OM_MAPPING_TYPES for kind, _ in t.mappings)
    # the hierarchy the platform relies on
    assert onto.is_a("eco:SaleLine", "eco:OrderLine") and onto.is_a("eco:listPrice", "eco:price")
    assert onto.term_for("eco:SaleLine").label == "Order Line"
    assert onto.schema_type("eco:Offer") == "Offer" and onto.schema_type("eco:FoodProduct") == "Product"
    # every shape constraint is one the compiler understands
    assert all(not s.unsupported for s in onto.shapes())


def test_models_agree_with_the_ontology(data):
    assert lint(models.MODELS, load()) == []
    con = _con(data.warehouse)
    assert onto_cli._column_types(con)  # sanity: the warehouse has columns
    assert lint(models.MODELS, load(), onto_cli._column_types(con)) == []


def test_lint_catches_disagreements():
    m = models.BY_NAME["mart.shop_catalog"]
    bad = [
        replace(m, binding=Binding("eco:Offr", ("sku",))),  # unknown class
        replace(m, binding=replace(m.binding, props={**m.binding.props, "title": "eco:brand"})),  # domain
        replace(m, binding=replace(m.binding, links={"sku": Link("eco:itemOffered", "eco:Market")})),  # range
        replace(m, terms=("Shop Catalog",)),  # rows are Offers, but the table is not tagged Offer
        replace(m, binding=None),  # a mart that says nothing about what it is
    ]
    messages = [[i.message for i in lint([b], load())] for b in bad]
    assert all(messages), messages
    assert "eco:Offr is not in the ontology" in messages[0][0]
    assert "applies to eco:FoodProduct" in messages[1][0]
    assert "outside the range" in messages[2][0]
    assert "'Offer'" in messages[3][0]
    assert "neither" in messages[4][0]


# ------------------------------------------------------------------------------ shapes -> SQL
def test_compiled_tests_reuse_hand_written_ones():
    onto = load()
    for m in models.HAND_WRITTEN:
        if not m.binding:
            continue
        found, problems = checks(m.binding, onto, m.tests)
        assert problems == [], m.name
        names = [t.name for t in models.BY_NAME[m.name].tests]
        assert len(names) == len(set(names)), m.name  # nothing added twice
        assert {c.test for c in found} <= set(names)
    by = {m.name: m for m in models.HAND_WRITTEN}
    found, _ = checks(by["stg.products"].binding, onto, by["stg.products"].tests)
    # SalesProductShape requires a name: that is the existing (and failing) description_not_null
    name = next(c for c in found if c.path == onto.iri("eco:name"))
    assert name.test == "description_not_null" and not name.generated
    shop = {t.name for t in models.BY_NAME["mart.shop_catalog"].tests}
    assert {"onto_list_price_minor_above", "onto_currency_pattern", "sku_not_null"} <= shop
    lines = {t.name for t in models.BY_NAME["stg.order_lines"].tests}
    assert {"onto_quantity_above_sale_line", "onto_quantity_below_cancellation_line"} <= lines


def test_ontology_tests_pass_on_the_sample(data):
    con = _con(data.warehouse)
    failed = {f"{m}.{t}" for m, t in con.execute(
        "SELECT model, test FROM meta.test_results WHERE status = 'Failed'").fetchall()}
    assert failed == {"stg.products.description_not_null", "mart.product_performance.description_not_null"}
    ran = con.execute("SELECT count(*) FROM meta.test_results WHERE test LIKE 'onto_%'").fetchone()[0]
    assert ran >= 10


def _sql_failures(con) -> set[tuple[str, str]]:
    onto, out = load(), set()
    for m in models.MODELS:
        if not m.binding:
            continue
        tests = {t.name: t for t in m.tests}
        for c in checks(m.binding, onto, m.tests)[0]:
            if c.shape != "key" and con.execute(tests[c.test].failing_sql(m.name)).fetchone()[0]:
                out.add((c.shape, c.path))
    return out


def test_sql_tests_and_shacl_agree(data, tmp_path):
    """The compiled SQL and a SHACL engine flag the same (shape, property) pairs: on the sample, and
    on a copy with one planted violation per kind of constraint."""
    pytest.importorskip("pyshacl")
    from adp.ontology.shacl import validate

    con = _con(data.warehouse)
    _, violations = validate(_graph(con))
    sample = {(v.shape, v.path) for v in violations}
    assert sample == _sql_failures(con) == {(load().iri("eco:SalesProductShape"), load().iri("eco:name"))}
    con.close()

    broken = tmp_path / "broken.duckdb"
    shutil.copy(data.warehouse, broken)
    con = duckdb.connect(str(broken))
    con.execute("""UPDATE stg.order_lines SET quantity = 0
                   WHERE rowid = (SELECT min(rowid) FROM stg.order_lines
                                  WHERE line_type = 'product' AND NOT is_cancellation)""")  # minExclusive
    con.execute("UPDATE stg.catalog_products SET nutri_score = 'Z' WHERE rowid = 0")  # sh:in
    con.execute("UPDATE stg.catalog_products SET product_code = 'ABC' WHERE rowid = 1")  # pattern
    con.execute("UPDATE mart.shop_catalog SET list_price_minor = 0 WHERE rowid = 0")  # minExclusive
    con.execute("UPDATE core.orders SET order_ts = NULL WHERE rowid = 0")  # minCount
    _, violations = validate(_graph(con))
    shacl = {(v.shape, v.path) for v in violations}
    sql = _sql_failures(con)
    onto = load()
    expected = {(onto.iri(s), onto.iri(p)) for s, p in [
        ("eco:SalesProductShape", "eco:name"), ("eco:SaleLineShape", "eco:quantity"),
        ("eco:FoodProductShape", "eco:nutriScore"), ("eco:FoodProductShape", "eco:gtin"),
        ("eco:OfferShape", "eco:listPrice"), ("eco:OrderShape", "eco:orderedAt")]}
    assert shacl == sql == expected


# ------------------------------------------------------------------------------ knowledge graph
def test_export_links_tables_through_shared_iris(data):
    con = _con(data.warehouse)
    g = _graph(con)
    onto = load()
    sku = con.execute("SELECT sku FROM mart.shop_catalog ORDER BY sku LIMIT 1").fetchone()[0]
    offer = instance_iri(onto, "eco:Offer", (sku,))
    rows = list(g.query("""
        PREFIX eco: <https://ontology.adp.example/ecommerce#>
        SELECT ?code (COUNT(?line) AS ?lines) WHERE {
          ?offer eco:itemOffered ?p . ?p eco:stockCode ?code . ?line a eco:SaleLine ; eco:ofProduct ?p .
        } GROUP BY ?code""", initBindings={"offer": URIRef(offer)}))
    assert [str(r[0]) for r in rows] == [sku] and int(rows[0][1]) > 0
    # class counts in the graph match the warehouse
    sale_lines = con.execute("""SELECT count(*) FROM stg.order_lines
                                WHERE line_type = 'product' AND NOT is_cancellation
                                  AND NOT (quantity < 0 AND unit_price = 0)""").fetchone()[0]
    n = g.query("PREFIX eco: <https://ontology.adp.example/ecommerce#> "
                "SELECT (COUNT(?x) AS ?n) WHERE { ?x a eco:SaleLine }")
    assert int(next(iter(n))[0]) == sale_lines


def test_bundled_sparql_queries_run(data, capsys):
    for q in sorted(f.name[:-3] for f in onto_cli.QUERIES.iterdir() if f.name.endswith(".rq")):
        onto_cli.sparql(q, str(data.root), None)
        out = capsys.readouterr().out.strip().splitlines()
        assert out, q
        if q != "written_off_products":  # the sample has no stock write-offs
            assert len(out) > 1, q
    onto_cli.sparql("where_are_prices", str(data.root), None)
    out = capsys.readouterr().out
    assert all(c in out for c in ("list_price_minor", "unit_price_minor", "unit_price", "typical_price"))


def test_cli_describe_lint_tests(data, capsys):
    assert onto_cli.main(["describe"]) == 0
    assert "eco:StockWriteOff" in capsys.readouterr().out
    assert onto_cli.main(["describe", "eco:listPrice"]) == 0
    assert "mart.shop_catalog.list_price_minor" in capsys.readouterr().out
    assert onto_cli.main(["--data-dir", str(data.root), "lint", "--types"]) == 0
    assert onto_cli.main(["tests", "mart.shop_catalog"]) == 0
    assert "onto_list_price_minor_above" in capsys.readouterr().out


# ------------------------------------------------------------------------------ catalog + graph
def test_manifest_and_openmetadata_carry_concepts(data):
    m = json.loads(data.manifest.read_text())
    for t in m["glossaryTerms"]:
        assert t["iri"].startswith("https://ontology.adp.example/ecommerce#")
        for cm in t["conceptMappings"]:
            assert set(cm) <= OM_MAPPING_KEYS and cm["mappingType"] in OM_MAPPING_TYPES
            assert re.match(r"https?://", cm["conceptIri"])
    product = next(t for t in m["glossaryTerms"] if t["displayName"] == "Product")
    assert {"conceptIri": "https://schema.org/Product", "mappingType": "EXACT_MATCH",
            "source": "ecommerce.ttl"} in product["conceptMappings"]
    o = m["ontology"]
    assert {b["table"] for b in o["bindings"]} == {catalog.table_fqn(x.name) for x in models.MODELS if x.binding}
    p = openmetadata_publish.publish(m, dry_run=True, log=quiet)
    bodies = [r["body"] for r in p.requests if r["path"] == "/v1/glossaryTerms"]
    assert all(b["iri"] for b in bodies)
    assert any(b.get("conceptMappings") for b in bodies)


def test_find_by_concept_follows_the_hierarchy(data):
    g = SemanticGraph(str(data.root / "graph.duckdb"))
    prices = tools.find_by_concept(g, "eco:price")["items"]
    assert {(i["fqn"].rsplit(".", 1)[-1], i["column"]) for i in prices} == {
        ("shop_catalog", "list_price_minor"), ("shop_order_lines", "unit_price_minor"),
        ("order_lines", "unit_price"), ("products", "typical_price")}
    orders = {(i["fqn"], i["via"]) for i in tools.find_by_concept(g, "eco:Order")["items"]}
    assert (catalog.table_fqn("core.agent_orders"), "represents") in orders  # narrower: AgentOrder
    assert (catalog.table_fqn("stg.order_lines"), "refers_to") in orders
    only = tools.find_by_concept(g, "eco:Order", include_narrower=False)["items"]
    assert catalog.table_fqn("core.agent_orders") not in {i["fqn"] for i in only}
    assert "error" in tools.find_by_concept(g, "eco:Nope")
    # the glossary term denotes its concept
    assert {"fqn": "eco:Offer", "kind": "concept"} in g.neighbors("Ecommerce.offer")["out:denotes"]
    g.con.close()


# ------------------------------------------------------------------------------ shop
def test_product_page_has_schema_org_jsonld(data, tmp_path):
    pytest.importorskip("starlette")
    from starlette.testclient import TestClient

    from adp.shop.app import build

    shop = build(data.root, store_path=tmp_path / "shop.db")
    try:
        p = shop.merchant.catalog.search("", limit=1)[0][0]
        with TestClient(shop.app) as c:
            page = c.get(f"/products/{p.sku}").text
        ld = json.loads(re.search(r"<script type=application/ld\+json>(.*?)</script>", page).group(1))
        assert ld["@type"] == "Product" and ld["sku"] == p.sku
        assert ld["offers"]["@type"] == "Offer" and ld["offers"]["price"] == f"{p.price / 100:.2f}"
        assert ld["offers"]["priceCurrency"] == "GBP"
        assert ld["@id"] == instance_iri(load(), "eco:SalesProduct", (p.sku,))
        meta = shop.merchant.catalog.to_ucp(p)["metadata"]
        assert meta["ontology_class"] == load().iri("eco:Offer")
        assert meta["product_iri"] == ld["@id"]
    finally:
        shop.merchant.store.close()
