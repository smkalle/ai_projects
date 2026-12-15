"""Offline tests for the open ecommerce demo: sample data end to end, no network, no servers."""

from __future__ import annotations

import json

import duckdb
import pytest

from adp.ecommerce import astra_load, catalog, models, openmetadata_publish, pipeline, warehouse
from adp.ecommerce.paths import DataDir
from adp.ecommerce.sources import online_retail, openfoodfacts, sample
from adp.semantic_graph import SemanticGraph


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    d = DataDir(tmp_path_factory.mktemp("ecom"))
    quiet = lambda *a: None  # noqa: E731
    pipeline.fetch(d, "sample", log=quiet)
    built = pipeline.build(d, log=quiet)
    runs = pipeline.render(d, log=quiet)
    return d, built, runs


def test_models_are_ordered_and_reference_known_tables():
    order = [m.name for m in models.ordered()]
    for m in models.MODELS:
        for dep in m.depends_on:
            assert order.index(dep) < order.index(m.name), (dep, m.name)
        for col, ups in m.column_lineage.items():
            assert col in m.columns, f"{m.name}.{col} has lineage but no docs"
            for u in ups:
                assert u.rsplit(".", 1)[0] in m.depends_on, f"{m.name}.{col} <- {u} is not an input"
    for r in models.REPORTS:
        assert all(t in models.BY_NAME for t in r.reads)


def test_every_asset_can_be_trusted_in_principle():
    # The trust rule needs an owner, a term and a test: a model missing one is untrusted forever.
    for m in models.MODELS:
        assert m.owner in models.TEAMS and m.domain in models.DOMAINS
        assert m.terms and m.tests, m.name
        assert all(t in models.TERMS for t in m.terms)
        assert all(t in models.TERMS for _, terms in m.columns.values() for t in terms)


@pytest.mark.parametrize("test,rows,failing", [
    (models.not_null("a"), [(1,), (None,)], 1),
    (models.unique("a"), [(1,), (1,), (2,)], 1),
    (models.accepted("a", "1", "2"), [(1,), (3,), (None,)], 1),
    (models.row_count(1), [], 1),
    (models.row_count(1, 2), [(1,), (2,)], 0),
    (models.custom("neg", "SELECT * FROM {table} WHERE a < 0", ""), [(-1,), (1,)], 1),
])
def test_test_kinds(test, rows, failing):
    con = duckdb.connect()
    con.execute("CREATE TABLE t (a INTEGER)")
    if rows:
        con.executemany("INSERT INTO t VALUES (?)", rows)
    assert con.execute(test.failing_sql("t")).fetchone()[0] == failing


def test_sample_build_finds_the_planted_problems(demo):
    d, built, _ = demo
    assert built["models"] == len(models.MODELS)
    # The sample plants stock codes without any description, as the real file has (353 there).
    assert sorted(built["failed"]) == ["mart.product_performance.description_not_null",
                                       "stg.products.description_not_null"]
    con = warehouse.connect(d.warehouse, read_only=True)
    raw = con.execute("SELECT count(*) FROM raw.online_retail_lines").fetchone()[0]
    overlap = con.execute("SELECT count(*) FROM raw.online_retail_lines WHERE source_sheet = 'Year 2009-2010' "
                          "AND invoice_ts >= TIMESTAMP '2010-12-01'").fetchone()[0]
    merged = con.execute("SELECT sum(source_lines) FROM stg.order_lines").fetchone()[0]
    assert overlap > 0 and merged == raw - overlap  # overlap dropped, every other line accounted for
    rev_raw = con.execute("SELECT round(sum(quantity * price), 2) FROM raw.online_retail_lines "
                          "WHERE NOT (source_sheet = 'Year 2009-2010' AND invoice_ts >= TIMESTAMP '2010-12-01')"
                          ).fetchone()[0]
    rev_stg = con.execute("SELECT round(sum(line_amount), 2) FROM stg.order_lines").fetchone()[0]
    assert abs(rev_raw - rev_stg) < 0.05  # merging duplicate lines keeps revenue


def test_manifest_is_consistent(demo):
    d, _, _ = demo
    m = json.loads(d.manifest.read_text())
    ids = {t["id"] for t in m["tables"]} | {x["id"] for x in m["dashboards"]}
    cols = {c["fullyQualifiedName"] for t in m["tables"] for c in t["columns"]}
    for e in m["lineage"]:
        assert e["fromEntity"] in ids and e["toEntity"] in ids
        for cl in e["lineageDetails"]["columnsLineage"]:
            assert cl["toColumn"] in cols and set(cl["fromColumns"]) <= cols and cl["fromColumns"]
    terms = {t["fullyQualifiedName"] for t in m["glossaryTerms"]}
    for t in m["tables"]:
        assert {x["tagFQN"] for x in t["tags"]} <= terms
        assert all(c["dataType"] != "UNKNOWN" for c in t["columns"]), t["name"]
    assert len(m["testCases"]) == sum(len(x.tests) for x in models.MODELS) + len(models.REPORTS)


def test_trust_gate(demo):
    d, _, runs = demo
    status = {r["report"]: r["status"] for r in runs}
    assert status == {"sales_overview": "rendered", "product_performance": "blocked",
                      "catalog_overview": "rendered"}
    page = (d.reports / "product_performance.html").read_text()
    assert "Blocked" in page and "stg.products" in page
    assert (d.reports / "index.html").exists()
    g = SemanticGraph(str(d.root / "graph.duckdb"))
    untrusted = {r.fqn for r in g.trust_report() if not r.trusted}
    assert untrusted == {catalog.table_fqn("stg.products"), catalog.table_fqn("mart.product_performance"),
                         catalog.dashboard_fqn("product_performance")}
    impact = g.impact(catalog.table_fqn("raw.online_retail_lines") + ".description")
    assert catalog.table_fqn("mart.product_performance") + ".description" in \
        [x["fqn"] for x in impact["by_kind"]["column"]]
    g.con.close()


def test_openmetadata_dry_run(demo):
    d, _, _ = demo
    m = json.loads(d.manifest.read_text())
    p = openmetadata_publish.publish(m, dry_run=True, log=lambda *a: None)
    paths = [r["path"] for r in p.requests]
    table_tests = sum(len(x.tests) for x in models.MODELS)
    assert paths.count("/v1/tables") == len(models.MODELS)
    assert paths.count("/v1/dataQuality/testCases") == table_tests
    assert sum(x.startswith("/v1/dataQuality/testCases/testCaseResults/") for x in paths) == table_tests
    assert paths.index("/v1/teams") < paths.index("/v1/tables") < paths.index("/v1/lineage")
    for r in p.requests:
        if r["path"] == "/v1/lineage":
            assert r["body"]["edge"]["fromEntity"]["id"] and r["body"]["edge"]["toEntity"]["id"]


def test_astra_documents_respect_trust(demo, tmp_path):
    d, _, _ = demo
    out = pipeline.load_astra(d, dry_run=True, log=lambda *a: None)
    assert out["tables"] == ["stg.catalog_products"]  # stg.products is untrusted in the sample
    con = warehouse.connect(d.warehouse, read_only=True)
    docs = astra_load.documents(con, {"stg.products", "stg.catalog_products"})
    assert len({x["_id"] for x in docs}) == len(docs)
    assert all(x["$vectorize"] for x in docs)


def test_source_helpers():
    assert online_retail._code(85048.0) == "85048"
    assert online_retail._code("85123A") == "85123A"
    assert online_retail._code("") is None
    page = {"count": 3, "products": [
        {"code": "1", "product_name": " Oat flakes ", "categories_tags": ["en:cereals"], "nova_group": "1",
         "last_modified_t": 1700000000},
        {"code": "1", "product_name": "duplicate from another category"},
        {"code": "2", "product_name": "", "brands": ""},
    ]}
    t = openfoodfacts.to_table([("breakfast-cereals", page)]).to_pylist()
    assert [r["code"] for r in t] == ["1", "2"]
    assert t[0]["product_name"] == "Oat flakes" and t[0]["nova_group"] == 1
    assert t[1]["product_name"] is None and t[1]["brands"] is None


def test_sample_is_deterministic():
    assert sample.online_retail_table(7).equals(sample.online_retail_table(7))
    assert sample.off_table(7).equals(sample.off_table(7))
