"""Materialise the warehouse as a knowledge graph: bound tables → RDF instances of the ontology.

Each bound table's rows become resources (DATA + <class>/<key>) typed by the binding (and its row
types), with one triple per bound column. Links point at the linked instance's IRI, so rows of
different tables about the same thing meet: an order line's product is the stg.products row, the
shop's offer is for that same product. Every resource also says which table it came from
(prov:wasDerivedFrom), and the export carries the bindings themselves (table eco:represents class,
column eco:mapsTo property), so the graph can answer "where does this come from?" as well.

Output is N-Triples, streamed: the full Online Retail II warehouse is about ten million triples,
so `limit` caps the rows per table when you only want to look around.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Iterator
from datetime import date, datetime
from decimal import Decimal
from urllib.parse import quote

from .binding import Binding
from .vocab import CATALOG, DATA, ECO, XSD, Ontology

RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
RDFS_LABEL = "http://www.w3.org/2000/01/rdf-schema#label"
DERIVED = "http://www.w3.org/ns/prov#wasDerivedFrom"
DATASET = "http://www.w3.org/ns/dcat#Dataset"


def _esc(s: str) -> str:
    return (s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r"))


def literal(value, rng: str | None) -> str:
    if isinstance(value, bool) or rng == str(XSD.boolean):
        return f'"{str(bool(value)).lower()}"^^<{XSD.boolean}>'
    if rng == str(XSD.integer):
        return f'"{int(value)}"^^<{XSD.integer}>'
    if rng == str(XSD.decimal) or isinstance(value, float | Decimal):
        d = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
        return f'"{format(d, "f")}"^^<{XSD.decimal}>'
    if isinstance(value, datetime):
        return f'"{value.isoformat()}"^^<{XSD.dateTime}>'
    if isinstance(value, date):
        return f'"{value.isoformat()}"^^<{XSD.date}>'
    if rng == str(XSD.anyURI):
        return f'"{_esc(str(value))}"^^<{XSD.anyURI}>'
    return f'"{_esc(str(value))}"'


def local(onto: Ontology, cls: str) -> str:
    return onto.iri(cls).rsplit("#", 1)[-1]


def instance_iri(onto: Ontology, cls: str, key: tuple) -> str:
    if len(key) == 1:
        part = quote(str(key[0]), safe="")
    else:  # composite (possibly null) keys: a stable hash of the values
        part = hashlib.sha1(json.dumps([str(k) if k is not None else None for k in key]).encode()).hexdigest()[:20]
    return f"{DATA}{local(onto, cls)}/{part}"


def table_iri(fqn: str) -> str:
    return CATALOG + quote(fqn, safe=".")


def metadata(models: Iterable, onto: Ontology, table_fqn) -> Iterator[str]:
    """The bindings as triples: tables represent classes, columns map to properties."""
    for m in models:
        b = getattr(m, "binding", None)
        about = getattr(m, "about", ())
        if b is None and not about:
            continue
        t = table_iri(table_fqn(m.name))
        yield f"<{t}> <{RDF_TYPE}> <{DATASET}> ."
        yield f'<{t}> <{RDFS_LABEL}> "{m.name}" .'
        if b is not None:
            for c in b.classes(onto):
                yield f"<{t}> <{ECO.represents}> <{c}> ."
            for col, prop in b.columns().items():
                yield f"<{t}.{quote(col)}> <{ECO.mapsTo}> <{onto.iri(prop)}> ."
                yield f"<{t}> <{ECO.hasColumn}> <{t}.{quote(col)}> ."
        for c in about:
            yield f"<{t}> <{ECO.about}> <{onto.iri(c)}> ."


def rows(con, model, onto: Ontology, table_fqn, limit: int | None = None,
         seen_targets: set[str] | None = None) -> Iterator[str]:
    """N-Triples for one bound table."""
    b: Binding = model.binding
    seen_targets = seen_targets if seen_targets is not None else set()
    cols = list(dict.fromkeys([*b.key, *b.columns()]))
    link_cols = {c: f"({b.present_sql(c)}) AS __has_{i}" for i, c in enumerate(b.links)}
    sql = (f"SELECT {', '.join(cols)}, {b.type_sql(onto)} AS __class"
           f"{''.join(', ' + v for v in link_cols.values())} FROM {model.name}"
           + (f" LIMIT {int(limit)}" if limit else ""))
    cur = con.execute(sql)
    src = table_iri(table_fqn(model.name))
    ranges = {c: onto.range(p) for c, p in b.props.items()}
    props = {c: onto.iri(p) for c, p in b.props.items()}
    links = {c: (onto.iri(lk.prop), lk.target, i) for i, (c, lk) in enumerate(b.links.items())}
    n_cols = len(cols)
    while batch := cur.fetchmany(10_000):
        for r in batch:
            v = dict(zip(cols, r[:n_cols], strict=True))
            has = r[n_cols + 1:]
            s = instance_iri(onto, b.cls, tuple(v[k] for k in b.key))
            yield f"<{s}> <{RDF_TYPE}> <{r[n_cols]}> ."
            yield f"<{s}> <{DERIVED}> <{src}> ."
            for c, p in props.items():
                if v[c] is not None:
                    yield f"<{s}> <{p}> {literal(v[c], ranges[c])} ."
            for c, (p, target, i) in links.items():
                if not has[i]:
                    continue
                o = instance_iri(onto, target, (v[c],))
                yield f"<{s}> <{p}> <{o}> ."
                if o not in seen_targets:
                    seen_targets.add(o)
                    yield f"<{o}> <{RDF_TYPE}> <{onto.iri(target)}> ."
                    yield f"<{o}> <{RDFS_LABEL}> {literal(v[c], None)} ."


def ntriples(con, models: Iterable, onto: Ontology, table_fqn, limit: int | None = None,
             only: set[str] | None = None) -> Iterator[str]:
    models = [m for m in models if only is None or m.name in only]
    yield from metadata(models, onto, table_fqn)
    seen: set[str] = set()
    for m in models:
        if getattr(m, "binding", None) is not None:
            yield from rows(con, m, onto, table_fqn, limit, seen)
