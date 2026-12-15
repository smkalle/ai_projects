"""Node and edge kinds of the semantic graph, and how they map to OpenMetadata's RDF ontology.

The local graph uses a small, closed vocabulary so that agent tools can rely on it. Each kind
names the `om:` class or property it mirrors in OpenMetadata's knowledge graph
(https://open-metadata.org/ontology/), so a query written against one can be translated to
SPARQL against the other.
"""

from __future__ import annotations

from enum import StrEnum

OM = "https://open-metadata.org/ontology/"


class NodeKind(StrEnum):
    TABLE = "table"
    COLUMN = "column"
    DASHBOARD = "dashboard"  # HTML reports are registered as dashboards
    PIPELINE = "pipeline"
    GLOSSARY_TERM = "glossary_term"
    METRIC = "metric"
    DOMAIN = "domain"
    OWNER = "owner"  # user or team
    TEST_CASE = "test_case"
    CONCEPT = "concept"  # a class, property or concept of the domain ontology (docs/ONTOLOGY.md)


class EdgeKind(StrEnum):
    # src -> dst, read as "src <kind> dst"
    FEEDS = "feeds"  # lineage: src is an upstream source of dst (om:downstream)
    HAS_COLUMN = "has_column"  # table -> column (om:hasColumn)
    TAGGED = "tagged"  # asset -> glossary term (om:hasGlossaryTerm)
    OWNED_BY = "owned_by"  # asset -> owner (om:hasOwner)
    IN_DOMAIN = "in_domain"  # asset -> domain (om:belongsToDomain)
    TESTED_BY = "tested_by"  # asset -> test case
    RELATED = "related"  # glossary term -> glossary term (om:relatedTo)
    # the domain ontology: what the data means, not only where it is
    REPRESENTS = "represents"  # table -> class: each row is an instance of it
    MAPS_TO = "maps_to"  # column -> property it holds
    REFERS_TO = "refers_to"  # column -> class of the instance its value identifies (a link)
    ABOUT = "about"  # aggregate table -> concept it summarises
    BROADER = "broader"  # concept -> parent (subClassOf, subPropertyOf, skos:broader)
    DENOTES = "denotes"  # glossary term -> concept (the term's iri)


OM_CLASS = {
    NodeKind.TABLE: "om:Table",
    NodeKind.COLUMN: "om:Column",
    NodeKind.DASHBOARD: "om:Dashboard",
    NodeKind.PIPELINE: "om:Pipeline",
    NodeKind.GLOSSARY_TERM: "om:GlossaryTerm",
    NodeKind.METRIC: "om:Metric",
    NodeKind.DOMAIN: "om:Domain",
    NodeKind.TEST_CASE: "om:TestCase",
}

OM_PROPERTY = {
    EdgeKind.FEEDS: "om:downstream",
    EdgeKind.HAS_COLUMN: "om:hasColumn",
    EdgeKind.TAGGED: "om:hasGlossaryTerm",
    EdgeKind.OWNED_BY: "om:hasOwner",
    EdgeKind.IN_DOMAIN: "om:belongsToDomain",
    EdgeKind.RELATED: "om:relatedTo",
}

# Kinds that carry data and therefore take part in lineage and trust.
DATA_ASSETS = (NodeKind.TABLE, NodeKind.DASHBOARD)
