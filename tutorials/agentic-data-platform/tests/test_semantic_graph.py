import random

import pytest

from adp.semantic_graph import SemanticGraph, catalog_to_rows, synthetic_catalog, tiny_catalog
from adp.semantic_graph import tools
from reference import Reference


@pytest.fixture(scope="module")
def graph():
    g = SemanticGraph()
    g.load(catalog_to_rows(tiny_catalog()))
    return g


# ---------------------------------------------------------------- hand-checked answers
def test_downstream_of_raw_orders(graph):
    assert graph.downstream("raw.orders") == [
        ("stg.orders", 1), ("mart.revenue", 2), ("reports.revenue", 3)]


def test_upstream_takes_shortest_depth(graph):
    # raw.refunds feeds mart.revenue directly, so it sits at depth 2 from the report, not 3.
    assert graph.upstream("reports.revenue") == [
        ("mart.revenue", 1), ("raw.refunds", 2), ("stg.orders", 2), ("raw.fx", 3), ("raw.orders", 3)]


def test_max_depth(graph):
    assert graph.downstream("raw.orders", max_depth=1) == [("stg.orders", 1)]


def test_column_lineage(graph):
    assert graph.downstream("raw.orders.amount") == [
        ("stg.orders.amount", 1), ("mart.revenue.amount", 2)]


def test_impact_groups_by_kind(graph):
    result = graph.impact("stg.orders")
    assert result["total"] == 2
    assert set(result["by_kind"]) == {"table", "dashboard"}


def test_assets_for_term_includes_column_tags_and_related(graph):
    direct = {a["fqn"] for a in graph.assets_for_term("Business.Revenue", include_related=False)}
    # raw.refunds is tagged through its `amount` column.
    assert direct == {"mart.revenue", "reports.revenue", "raw.refunds"}
    related = {a["fqn"] for a in graph.assets_for_term("Business.Revenue")}
    assert related == direct | {"raw.orders", "stg.orders"}


def test_classification_tags_are_not_glossary_terms(graph):
    assert ("mart.revenue", "PII.None", "tagged") not in {
        (s, d, k) for s, d, k in graph.con.execute("SELECT * FROM sg_edge").fetchall()}


def test_trust(graph):
    assert graph.trust("raw.orders").trusted
    fx = graph.trust("raw.fx")
    assert not fx.trusted and fx.reasons == ["no owner"]
    refunds = graph.trust("raw.refunds")
    assert refunds.reasons == ["1 of 1 tests not passing"]
    report = graph.trust("reports.revenue")
    assert not report.trusted and report.reasons == []
    assert report.untrusted_upstream == ["raw.fx", "raw.refunds"]


def test_trust_report_covers_every_asset(graph):
    reports = {r.fqn: r.trusted for r in graph.trust_report()}
    assert reports == {"raw.orders": True, "raw.fx": False, "raw.refunds": False,
                       "stg.orders": False, "mart.revenue": False, "reports.revenue": False}


def test_reload_replaces_graph(graph):
    g = SemanticGraph()
    g.load(catalog_to_rows(tiny_catalog()))
    g.load(catalog_to_rows(tiny_catalog()))
    assert g.stats() == graph.stats()


def test_tools_are_json_shaped(graph):
    assert tools.is_trusted(graph, "raw.orders")["trusted"] is True
    assert tools.describe(graph, "nope")["error"]
    assert tools.find_by_term(graph, "Business.Order")["count"] >= 2
    assert tools.lineage_upstream(graph, "stg.orders")["count"] == 2


# ---------------------------------------------------------------- against the reference
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_matches_reference_on_random_catalogs(seed):
    rows = catalog_to_rows(synthetic_catalog(400, seed=seed))
    g = SemanticGraph()
    g.load(rows)
    ref = Reference(rows)
    rng = random.Random(seed)
    assets = ref.data_assets()
    assert g.data_assets() == assets
    for fqn in rng.sample(assets, 40):
        assert g.downstream(fqn) == ref.downstream(fqn)
        assert g.upstream(fqn) == ref.upstream(fqn)
        assert g.upstream(fqn, max_depth=2) == ref.upstream(fqn, max_depth=2)
    for term in rng.sample([f for f, k in ref.kind.items() if k == "glossary_term"], 10):
        assert g.assets_for_term(term) == ref.assets_for_term(term)
    assert [r.to_dict() for r in g.trust_report()] == [ref.trust(f) for f in assets]
