"""The ontology, loaded: classes, properties, the glossary, alignments and shapes.

Everything the platform needs from ecommerce.ttl and shapes.ttl goes through `Ontology`, so the
Turtle files stay the single source of truth. Names are accepted as full IRIs or as CURIEs with
the prefixes below (`eco:Product`, `schema:Offer`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from rdflib import RDF, RDFS, SKOS, Graph, Literal, Namespace, URIRef
from rdflib.collection import Collection
from rdflib.namespace import OWL, SH, XSD

HERE = Path(__file__).parent
ONTOLOGY_FILE = HERE / "ecommerce.ttl"
SHAPES_FILE = HERE / "shapes.ttl"

ECO = Namespace("https://ontology.adp.example/ecommerce#")
SCHEMA = Namespace("https://schema.org/")
DATA = "https://data.adp.example/ecommerce/"  # instance IRIs: DATA + <Class>/<key>
CATALOG = "https://data.adp.example/catalog/"  # table and column IRIs: CATALOG + <fqn>
PREFIXES = {"eco": str(ECO), "schema": str(SCHEMA), "skos": str(SKOS), "rdfs": str(RDFS), "owl": str(OWL),
            "xsd": str(XSD), "prov": "http://www.w3.org/ns/prov#", "sh": str(SH)}

MATCHES = {SKOS.exactMatch: "EXACT_MATCH", SKOS.closeMatch: "CLOSE_MATCH", SKOS.broadMatch: "BROAD_MATCH",
           SKOS.narrowMatch: "NARROW_MATCH", SKOS.relatedMatch: "RELATED_MATCH", OWL.sameAs: "SAME_AS"}


@dataclass(frozen=True)
class Constraint:
    """One compiled-able constraint of a property shape."""

    kind: str  # min_count | in | pattern | min_inclusive | min_exclusive | max_inclusive | max_exclusive
    value: object = None


@dataclass(frozen=True)
class PropertyShape:
    shape: str  # the node shape's IRI
    target: str  # target class IRI
    path: str  # property IRI
    constraints: tuple[Constraint, ...]
    message: str | None = None
    unsupported: tuple[str, ...] = ()  # SHACL parameters the compiler does not handle


@dataclass(frozen=True)
class Term:
    """A glossary term: a resource with a skos:prefLabel in eco:Glossary."""

    iri: str
    label: str
    definition: str
    related: tuple[str, ...] = ()  # labels of related glossary terms
    mappings: tuple[tuple[str, str], ...] = ()  # (OpenMetadata mapping type, external IRI)
    kind: str = "concept"  # class | property | concept


@dataclass
class Ontology:
    graph: Graph
    shapes_graph: Graph
    _ancestors: dict[str, frozenset[str]] = field(default_factory=dict)
    _memo: dict[str, object] = field(default_factory=dict)

    # ------------------------------------------------------------------ names
    def iri(self, name: str) -> str:
        if "://" in name:
            return name
        prefix, _, local = name.partition(":")
        if prefix not in PREFIXES:
            raise KeyError(f"unknown prefix in {name!r}")
        return PREFIXES[prefix] + local

    def curie(self, iri: str) -> str:
        for prefix, ns in PREFIXES.items():
            if iri.startswith(ns):
                return f"{prefix}:{iri[len(ns):]}"
        return iri

    def label(self, iri: str) -> str:
        u = URIRef(self.iri(iri))
        for p in (SKOS.prefLabel, RDFS.label):
            v = self.graph.value(u, p)
            if v is not None:
                return str(v)
        return self.curie(str(u)).split(":", 1)[-1]

    # ------------------------------------------------------------------ classes and properties
    def is_class(self, name: str) -> bool:
        return (URIRef(self.iri(name)), RDF.type, OWL.Class) in self.graph

    def is_property(self, name: str) -> bool:
        u = URIRef(self.iri(name))
        return any((u, RDF.type, t) in self.graph for t in (OWL.DatatypeProperty, OWL.ObjectProperty))

    def is_object_property(self, name: str) -> bool:
        return (URIRef(self.iri(name)), RDF.type, OWL.ObjectProperty) in self.graph

    def classes(self) -> list[str]:
        return sorted(str(s) for s in self.graph.subjects(RDF.type, OWL.Class) if str(s).startswith(str(ECO)))

    def properties(self) -> list[str]:
        out = {str(s) for t in (OWL.DatatypeProperty, OWL.ObjectProperty) for s in self.graph.subjects(RDF.type, t)}
        return sorted(p for p in out if p.startswith(str(ECO)))

    def _closure(self, iri: str, pred) -> frozenset[str]:
        key = f"{pred}|{iri}"
        if key not in self._ancestors:
            seen, todo = {iri}, [iri]
            while todo:
                for o in self.graph.objects(URIRef(todo.pop()), pred):
                    if str(o) not in seen:
                        seen.add(str(o))
                        todo.append(str(o))
            self._ancestors[key] = frozenset(seen)
        return self._ancestors[key]

    def ancestors(self, name: str) -> frozenset[str]:
        """The class (or property) itself and everything above it (rdfs:subClassOf/subPropertyOf)."""
        iri = self.iri(name)
        pred = RDFS.subPropertyOf if self.is_property(iri) else RDFS.subClassOf
        return self._closure(iri, pred)

    def is_a(self, sub: str, sup: str) -> bool:
        return self.iri(sup) in self.ancestors(sub)

    def descendants(self, name: str) -> list[str]:
        """The class or property itself and everything below it."""
        iri = self.iri(name)
        pool = self.properties() if self.is_property(iri) else self.classes()
        return sorted(x for x in pool if iri in self.ancestors(x)) or [iri]

    def range(self, prop: str) -> str | None:
        v = self.graph.value(URIRef(self.iri(prop)), RDFS.range)
        return str(v) if v is not None else None

    def domain(self, prop: str) -> str | None:
        v = self.graph.value(URIRef(self.iri(prop)), RDFS.domain)
        return str(v) if v is not None else None

    def unit(self, prop: str) -> str | None:
        v = self.graph.value(URIRef(self.iri(prop)), ECO.unit)
        return str(v) if v is not None else None

    def definition(self, name: str) -> str:
        u = URIRef(self.iri(name))
        for p in (SKOS.definition, RDFS.comment):
            v = self.graph.value(u, p)
            if v is not None:
                return " ".join(str(v).split())
        return ""

    def parents(self, name: str) -> list[str]:
        """Direct parents in this ontology: superclasses, superproperties, broader concepts."""
        u = URIRef(self.iri(name))
        out = {str(o) for p in (RDFS.subClassOf, RDFS.subPropertyOf, SKOS.broader)
               for o in self.graph.objects(u, p) if isinstance(o, URIRef)}
        return sorted(o for o in out if o.startswith(str(ECO)))

    def schema_type(self, cls: str) -> str | None:
        """The schema.org class a class is (or narrows): for JSON-LD."""
        for a in sorted(self.ancestors(cls), key=lambda x: -len(self.ancestors(x))):
            if a.startswith(str(SCHEMA)):
                return a[len(str(SCHEMA)):]
        for p in (SKOS.exactMatch, SKOS.closeMatch, SKOS.broadMatch):
            for o in self.graph.objects(URIRef(self.iri(cls)), p):
                if str(o).startswith(str(SCHEMA)):
                    return str(o)[len(str(SCHEMA)):]
        return None

    # ------------------------------------------------------------------ glossary
    def glossary(self) -> list[Term]:
        """Every glossary term, in label order. Their definitions are the glossary's."""
        if "glossary" not in self._memo:
            self._memo["glossary"] = self._glossary()
        return list(self._memo["glossary"])

    def _glossary(self) -> list[Term]:
        terms = []
        in_scheme = set(self.graph.subjects(SKOS.inScheme, ECO.Glossary))
        for s in in_scheme:
            label = self.graph.value(s, SKOS.prefLabel)
            if label is None:
                continue
            related = sorted(str(self.graph.value(o, SKOS.prefLabel)) for o in self.graph.objects(s, SKOS.related)
                             if o in in_scheme)
            mappings = sorted((MATCHES[p], str(o)) for p in MATCHES for o in self.graph.objects(s, p))
            kind = ("class" if self.is_class(str(s)) else "property" if self.is_property(str(s)) else "concept")
            terms.append(Term(str(s), str(label), str(self.graph.value(s, SKOS.definition) or ""),
                              tuple(related), tuple(mappings), kind))
        return sorted(terms, key=lambda t: t.label)

    def term_for(self, name: str) -> Term | None:
        """The glossary term of a class or property, or of its nearest ancestor that has one."""
        by_iri = {t.iri: t for t in self.glossary()}
        for a in sorted(self.ancestors(name), key=lambda x: -len(self.ancestors(x))):
            if a in by_iri:
                return by_iri[a]
        return None

    # ------------------------------------------------------------------ shapes
    def shapes(self) -> list[PropertyShape]:
        if "shapes" not in self._memo:
            self._memo["shapes"] = self._shapes()
        return list(self._memo["shapes"])

    def _shapes(self) -> list[PropertyShape]:
        g = self.shapes_graph
        out = []
        for node_shape in g.subjects(RDF.type, SH.NodeShape):
            target = g.value(node_shape, SH.targetClass)
            for ps in g.objects(node_shape, SH.property):
                path = g.value(ps, SH.path)
                cons, unsupported = [], []
                for p, o in g.predicate_objects(ps):
                    if p in (SH.path, SH.message, SH.name, SH.description, RDF.type):
                        continue
                    if p == SH.minCount:
                        if int(o) == 1:
                            cons.append(Constraint("min_count", 1))
                        elif int(o) > 1:
                            unsupported.append(f"sh:minCount {int(o)}")
                    elif p == SH["in"]:
                        cons.append(Constraint("in", tuple(_py(x) for x in Collection(g, o))))
                    elif p == SH.pattern:
                        cons.append(Constraint("pattern", str(o)))
                    elif p in (SH.minInclusive, SH.minExclusive, SH.maxInclusive, SH.maxExclusive):
                        kind = {SH.minInclusive: "min_inclusive", SH.minExclusive: "min_exclusive",
                                SH.maxInclusive: "max_inclusive", SH.maxExclusive: "max_exclusive"}[p]
                        cons.append(Constraint(kind, _py(o)))
                    else:
                        unsupported.append(self.curie(str(p)))
                if not isinstance(path, URIRef):
                    unsupported.append("complex sh:path")
                    path = path or URIRef("urn:unknown")
                msg = g.value(ps, SH.message)
                out.append(PropertyShape(str(node_shape), str(target), str(path),
                                         tuple(sorted(cons, key=lambda c: c.kind)),
                                         str(msg) if msg is not None else None, tuple(unsupported)))
        return sorted(out, key=lambda s: (s.shape, s.path))

    def shapes_for(self, cls: str) -> list[PropertyShape]:
        """Shapes that apply to instances of `cls`: those targeting it or any of its ancestors."""
        anc = self.ancestors(cls)
        return [s for s in self.shapes() if s.target in anc]


def _py(v):
    return v.toPython() if isinstance(v, Literal) else str(v)


@cache
def load() -> Ontology:
    g = Graph()
    g.parse(ONTOLOGY_FILE, format="turtle")
    s = Graph()
    s.parse(SHAPES_FILE, format="turtle")
    return Ontology(g, s)
