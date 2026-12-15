"""Agent-facing tools over the semantic graph. Each returns plain JSON-able dicts, so they can be
registered as MCP tools (Chapter 10) without adapters."""

from __future__ import annotations

from .store import SemanticGraph

MAX_LIST = 200  # keep tool responses small enough for a model's context


def _cap(items: list, limit: int = MAX_LIST) -> dict:
    return {"items": items[:limit], "truncated": len(items) > limit, "count": len(items)}


def describe(graph: SemanticGraph, fqn: str) -> dict:
    """What is this asset, and what is it connected to?"""
    node = graph.node(fqn)
    if node is None:
        return {"error": f"unknown asset {fqn}"}
    return {"asset": node, "edges": {k: _cap(v, 50) for k, v in graph.neighbors(fqn).items()}}


def impact(graph: SemanticGraph, fqn: str, max_depth: int = 25) -> dict:
    """What breaks downstream if this table or column changes?"""
    result = graph.impact(fqn, max_depth)
    result["by_kind"] = {k: _cap(v) for k, v in result["by_kind"].items()}
    return result


def lineage_upstream(graph: SemanticGraph, fqn: str, max_depth: int = 25) -> dict:
    """Where does this asset's data come from?"""
    return _cap([{"fqn": f, "depth": d} for f, d in graph.upstream(fqn, max_depth)])


def find_by_term(graph: SemanticGraph, term_fqn: str, include_related: bool = True) -> dict:
    """Which assets carry this business term (or a related one)?"""
    return _cap(graph.assets_for_term(term_fqn, include_related))


def find_by_concept(graph: SemanticGraph, concept: str, include_narrower: bool = True) -> dict:
    """Which tables hold this ontology concept (e.g. eco:Order, eco:listPrice), or a narrower one?
    Unlike find_by_term, this knows that sale lines are order lines and that list price is a price."""
    if graph.node(concept) is None:
        return {"error": f"unknown concept {concept}; concepts are named like eco:Order"}
    return _cap(graph.assets_for_concept(concept, include_narrower))


def is_trusted(graph: SemanticGraph, fqn: str) -> dict:
    """Should the agent use this asset? Applies the platform's trust rule, upstream included."""
    return graph.trust(fqn).to_dict()


TOOLS = {f.__name__: f for f in (describe, impact, lineage_upstream, find_by_term, find_by_concept, is_trusted)}
