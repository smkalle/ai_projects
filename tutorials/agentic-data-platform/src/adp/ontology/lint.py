"""Static checks: do the models' bindings agree with the ontology, and with the glossary tags?

Run on every build's model list (tests/test_ontology.py) and by `adp-ontology lint`. Errors:

* a binding names a class or property the ontology does not define, or uses a datatype property
  for a link (or the other way round);
* a property is used outside its domain, or a link points at a class outside its range;
* a column's type cannot hold the property's range (VARCHAR for xsd:integer, ...);
* a shape requires a property that no column is bound to, or uses a constraint the compiler
  cannot check;
* the glossary tags OpenMetadata will show disagree with the binding: a table must carry the
  glossary term of its class (or of an ancestor), a link column the term of its target class, and
  a column bound to a property that is itself a glossary term (List Price, Nutri-Score) that term;
* a model in stg, core or mart says neither what its rows are (`binding`) nor what it is about
  (`about`). Raw models are the datasets as published and may stay unbound.
"""

from __future__ import annotations

from dataclasses import dataclass

from .compile import checks
from .vocab import XSD, Ontology

# xsd range -> DuckDB types that can hold it
_TYPES = {
    str(XSD.string): {"VARCHAR"},
    str(XSD.anyURI): {"VARCHAR"},
    str(XSD.integer): {"TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT",
                       "UINTEGER", "UBIGINT"},
    str(XSD.decimal): {"DOUBLE", "FLOAT", "DECIMAL", "INTEGER", "BIGINT", "HUGEINT", "SMALLINT"},
    str(XSD.boolean): {"BOOLEAN"},
    str(XSD.dateTime): {"TIMESTAMP", "TIMESTAMP WITH TIME ZONE"},
    str(XSD.date): {"DATE"},
}


@dataclass(frozen=True)
class Issue:
    level: str  # error | info
    model: str
    message: str

    def __str__(self) -> str:
        return f"{self.level:5s} {self.model}: {self.message}"


def lint(models, onto: Ontology, column_types: dict[str, dict[str, str]] | None = None) -> list[Issue]:
    """`models`: objects with name, binding, about, terms, columns ({col: (description, terms)}), tests.
    `column_types`: optional {model: {column: DuckDB type}} from a built warehouse."""
    issues: list[Issue] = []
    glossary = {t.label: t for t in onto.glossary()}

    def err(m, msg):
        issues.append(Issue("error", m.name, msg))

    def known(name: str, what: str) -> bool:
        try:
            iri = onto.iri(name)
        except KeyError:
            return False
        if what == "class":
            return onto.is_class(iri)
        if what == "property":
            return onto.is_property(iri)
        return onto.is_class(iri) or onto.is_property(iri) or iri in {t.iri for t in glossary.values()}

    def tagged_with_ancestor(terms, iri) -> bool:
        anc = onto.ancestors(iri)
        return any(glossary[t].iri in anc for t in terms if t in glossary)

    for m in models:
        b = getattr(m, "binding", None)
        about = getattr(m, "about", ())
        if b is None:
            if not about and m.schema != "raw":
                err(m, "says neither what its rows are (binding) nor what it is about (about)")
            for c in about:
                if not known(c, "concept"):
                    err(m, f"about {c}: not in the ontology")
            continue
        names = [("class", b.cls)] + [("class", c) for _, c in b.types] + \
                [("property", p) for p in b.props.values()] + \
                [("property", lk.prop) for lk in b.links.values()] + [("class", lk.target) for lk in b.links.values()]
        bad = [n for w, n in names if not known(n, w)]
        for n in bad:
            err(m, f"{n} is not in the ontology")
        if bad:
            continue
        for _, c in b.types:
            if not onto.is_a(c, b.cls):
                err(m, f"row type {c} is not a subclass of {b.cls}")
        row_classes = b.classes(onto)
        cols = column_types.get(m.name) if column_types else None
        for col, prop in b.props.items():
            if onto.is_object_property(prop):
                err(m, f"{col}: {prop} is an object property; bind it as a link")
            _domain(m, col, prop, row_classes, onto, err)
            rng = onto.range(prop)
            if cols is not None and col in cols and rng in _TYPES:
                t = cols[col].upper().split("(")[0]
                if t not in _TYPES[rng]:
                    err(m, f"{col} is {cols[col]}, which cannot hold {onto.curie(prop)} ({onto.curie(rng)})")
        for col, lk in b.links.items():
            if not onto.is_object_property(lk.prop):
                err(m, f"{col}: {lk.prop} is a datatype property; bind it as a column property")
            _domain(m, col, lk.prop, row_classes, onto, err)
            rng = onto.range(lk.prop)
            if rng and not onto.is_a(lk.target, rng):
                err(m, f"{col}: {lk.target} is outside the range of {lk.prop} ({onto.curie(rng)})")
        if cols is not None:
            for col in [*b.key, *b.columns()]:
                if col not in cols:
                    err(m, f"binding names column {col}, which the table does not have")

        # glossary tags must agree with the binding
        term = onto.term_for(b.cls)
        if term and not tagged_with_ancestor(m.terms, b.cls):
            err(m, f"rows are {onto.curie(onto.iri(b.cls))}: tag the table with the glossary term "
                   f"{term.label!r} (or one of an ancestor class)")
        for col, lk in b.links.items():
            t = onto.term_for(lk.target)
            col_terms = m.columns.get(col, (None, ()))[1]
            if t and not tagged_with_ancestor(col_terms, lk.target):
                err(m, f"{col} links to {lk.target}: tag the column with {t.label!r}")
        for col, prop in b.props.items():
            own = next((t for t in glossary.values() if t.iri == onto.iri(prop)), None)
            col_terms = m.columns.get(col, (None, ()))[1]
            if own and own.label not in col_terms:
                err(m, f"{col} is {prop}, a glossary term: tag the column with {own.label!r}")

        _, problems = checks(b, onto, getattr(m, "tests", ()))
        for p in problems:
            err(m, p)
    return issues


def _domain(m, col, prop, row_classes, onto, err) -> None:
    dom = onto.domain(prop)
    if dom and not any(onto.is_a(c, dom) for c in row_classes):
        err(m, f"{col}: {onto.curie(onto.iri(prop))} applies to {onto.curie(dom)}, not to these rows")
