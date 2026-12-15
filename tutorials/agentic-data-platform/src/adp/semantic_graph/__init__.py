"""Semantic graph of the catalog: assets, columns, lineage, glossary terms, owners, domains and
quality tests as one graph that agents can traverse."""

from .fixtures import synthetic_catalog, tiny_catalog
from .ingest import GraphRows, catalog_to_rows
from .ontology import EdgeKind, NodeKind
from .store import SemanticGraph, TrustReport, build

__all__ = ["SemanticGraph", "TrustReport", "GraphRows", "EdgeKind", "NodeKind", "build",
           "catalog_to_rows", "synthetic_catalog", "tiny_catalog"]
