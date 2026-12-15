"""Cases the random catalogs never produce. These pin down behaviour that any implementation of
the store must keep; they pass on the original recursive-SQL implementation too."""

from adp.semantic_graph import EdgeKind, GraphRows, NodeKind, SemanticGraph, catalog_to_rows, tools
from reference import Reference


def _graph(nodes, edges):
    rows = GraphRows()
    for fqn, kind, *status in nodes:
        rows.node(fqn, kind, status=status[0] if status else None)
    for src, dst, kind in edges:
        rows.edge(src, dst, kind)
    g = SemanticGraph()
    g.load(rows)
    return g, Reference(rows)


T, F = NodeKind.TABLE, EdgeKind.FEEDS


def test_cycle_includes_start_at_cycle_length():
    # a -> b -> c -> a: an incremental pipeline that reads its own output.
    g, ref = _graph([("a", T), ("b", T), ("c", T)], [("a", "b", F), ("b", "c", F), ("c", "a", F)])
    assert g.downstream("a") == [("b", 1), ("c", 2), ("a", 3)] == ref.downstream("a")
    assert g.upstream("a") == ref.upstream("a")
    assert g.downstream("a", max_depth=2) == [("b", 1), ("c", 2)]


def test_self_loop():
    g, ref = _graph([("a", T)], [("a", "a", F)])
    assert g.downstream("a") == [("a", 1)] == ref.downstream("a")


def test_diamond_reports_shortest_depth():
    g, ref = _graph([(x, T) for x in "abcde"],
                    [("a", "b", F), ("b", "c", F), ("c", "d", F), ("a", "d", F), ("d", "e", F)])
    assert g.downstream("a") == [("b", 1), ("d", 1), ("c", 2), ("e", 2)] == ref.downstream("a")


def test_trust_in_a_cycle_lists_itself_upstream():
    g, ref = _graph([("a", T), ("b", T)], [("a", "b", F), ("b", "a", F)])
    assert g.trust("a").to_dict() == ref.trust("a")
    assert g.trust("a").untrusted_upstream == ["a", "b"]


def test_unknown_asset():
    g, ref = _graph([("a", T)], [])
    assert g.downstream("nope") == []
    assert g.trust("nope").to_dict() == ref.trust("nope")


def test_empty_graph():
    g, _ = _graph([], [])
    assert g.trust_report() == []
    assert g.data_assets() == []


def test_test_edge_to_missing_node_is_ignored():
    g, ref = _graph([("a", T), ("t1", NodeKind.TEST_CASE, "Success")],
                    [("a", "t1", EdgeKind.TESTED_BY), ("a", "ghost", EdgeKind.TESTED_BY)])
    assert g.local_checks("a") == ref.local_checks("a")


def test_direct_sql_writes_seen_after_refresh():
    g, _ = _graph([("a", T), ("b", T)], [])
    assert g.downstream("a") == []
    g.con.execute("INSERT INTO sg_edge VALUES ('a', 'b', 'feeds')")
    getattr(g, "refresh", lambda: None)()  # the original store had no cache to drop
    assert g.downstream("a") == [("b", 1)]


def test_reload_drops_old_answers():
    g, _ = _graph([("a", T), ("b", T)], [("a", "b", F)])
    assert g.downstream("a") == [("b", 1)]
    rows = GraphRows()
    rows.node("a", T)
    g.load(rows)
    assert g.downstream("a") == []
    assert g.local_checks("a") == ["no owner", "no glossary term", "no quality tests"]


def test_describe_is_ordered_and_truncates_deterministically():
    # A hub with more neighbours than describe() returns: the kept ones must not depend on
    # how DuckDB happened to store the rows.
    cat = {"tables": [{"id": "h", "fullyQualifiedName": "s.hub", "name": "hub"}]
           + [{"id": f"t{i}", "fullyQualifiedName": f"s.t{i:03d}", "name": f"t{i:03d}"} for i in range(80)],
           "lineage": [{"fromEntity": "h", "toEntity": f"t{i}"} for i in reversed(range(80))]}
    g = SemanticGraph()
    g.load(catalog_to_rows(cat))
    feeds = tools.describe(g, "s.hub")["edges"]["out:feeds"]
    assert feeds["count"] == 80 and feeds["truncated"]
    assert [i["fqn"] for i in feeds["items"]] == [f"s.t{i:03d}" for i in range(50)]
