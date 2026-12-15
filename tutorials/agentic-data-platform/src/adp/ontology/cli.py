"""adp-ontology: look at the ecommerce ontology, check the models against it, and query the data
as a knowledge graph.

    adp-ontology describe                      # classes, properties, glossary, shapes
    adp-ontology describe eco:OrderLine        # one concept: parents, children, shapes, tables
    adp-ontology lint                          # bindings vs ontology vs glossary tags (and column types)
    adp-ontology tests                         # every shape constraint and the SQL test that checks it
    adp-ontology export --out kg.nt --limit 1000
    adp-ontology validate                      # pyshacl on the export, compared with the SQL tests
    adp-ontology sparql offers_written_off     # a bundled query (queries/*.rq) or a .rq file
    adp-ontology turtle [--shapes]             # print the ontology (or the shapes) as Turtle

Commands that read data use the warehouse in --data-dir (default: $ADP_DATA_DIR or data/ecommerce).
"""

from __future__ import annotations

import argparse
import signal
import sys
from collections import Counter
from importlib import resources
from pathlib import Path

from .compile import checks
from .lint import lint
from .vocab import load

QUERIES = resources.files("adp.ontology") / "queries"


def _models():
    from adp.ecommerce.models import HAND_WRITTEN, MODELS
    return MODELS, HAND_WRITTEN


def _warehouse(data_dir: str | None):
    from adp.ecommerce.paths import DataDir
    from adp.ecommerce.warehouse import connect

    data = DataDir(Path(data_dir)) if data_dir else DataDir.default()
    if not data.warehouse.exists():
        sys.exit(f"no warehouse at {data.warehouse}: run `adp-ecommerce build` first")
    return connect(data.warehouse, read_only=True)


def _column_types(con) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for schema, table, col, typ in con.execute(
            "SELECT table_schema, table_name, column_name, data_type FROM information_schema.columns").fetchall():
        out.setdefault(f"{schema}.{table}", {})[col] = typ
    return out


def describe(name: str | None) -> None:
    onto = load()
    if not name:
        print(f"{onto.iri('eco:').rstrip('#')}  ({len(onto.classes())} classes, {len(onto.properties())} "
              f"properties, {len(onto.glossary())} glossary terms, {len(onto.shapes())} property shapes)\n")

        def tree(iri: str, depth: int, parent_schema: str | None) -> None:
            term = onto.term_for(iri)
            schema = onto.schema_type(iri)
            label = f"  [{term.label}]" if term and term.iri == iri else ""
            print(f"{'  ' * depth}{onto.curie(iri):26s}{label:22s}"
                  f"{'schema:' + schema if schema and schema != parent_schema else ''}")
            for c in sorted(c for c in onto.classes() if iri in onto.parents(c)):
                tree(c, depth + 1, schema)

        print("classes (glossary term, schema.org alignment):")
        for root in [c for c in onto.classes() if not onto.parents(c)]:
            tree(root, 1, None)
        print("\nproperties:")
        for p in onto.properties():
            dom, rng = onto.domain(p), onto.range(p)
            print(f"  {onto.curie(p):22s} {onto.curie(dom) if dom else '-':22s} -> "
                  f"{onto.curie(rng) if rng else '-'}")
        return
    iri = onto.iri(name)
    print(f"{onto.curie(iri)}  {onto.label(iri)!r}")
    print(f"  {onto.definition(iri)}")
    for what, items in (("parents", onto.parents(iri)),
                        ("children", [c for c in onto.classes() + onto.properties() if iri in onto.parents(c)])):
        if items:
            print(f"  {what}: {', '.join(onto.curie(i) for i in items)}")
    if onto.is_property(iri):
        print(f"  domain: {onto.curie(onto.domain(iri) or '-')}  range: {onto.curie(onto.range(iri) or '-')}"
              + (f"  unit: {onto.unit(iri)}" if onto.unit(iri) else ""))
    term = onto.term_for(iri)
    if term:
        print(f"  glossary term: {term.label}" + ("" if term.iri == iri else f" (of {onto.curie(term.iri)})"))
    if onto.schema_type(iri):
        print(f"  schema.org: {onto.schema_type(iri)}")
    for s in onto.shapes_for(iri) if onto.is_class(iri) else [s for s in onto.shapes() if s.path == iri]:
        rule = ", ".join(f"{c.kind} {c.value}" for c in s.constraints)
        print(f"  shape {onto.curie(s.shape)}: {onto.curie(s.path)} {rule}")
    models, _ = _models()
    for m in models:
        b = m.binding
        if b and iri in b.classes(onto):
            print(f"  rows of {m.name}")
        if b:
            for col, p in b.columns().items():
                if onto.iri(p) == iri:
                    print(f"  column {m.name}.{col}")
            for col, lk in b.links.items():
                if onto.iri(lk.target) == iri:
                    print(f"  linked from {m.name}.{col} ({onto.curie(onto.iri(lk.prop))})")
        if iri in [onto.iri(c) for c in m.about]:
            print(f"  about: {m.name}")


def run_lint(data_dir: str | None, with_types: bool) -> int:
    models, _ = _models()
    types = _column_types(_warehouse(data_dir)) if with_types else None
    issues = lint(models, load(), types)
    for i in issues:
        print(i)
    bound = sum(1 for m in models if m.binding)
    print(f"{len(issues)} issues; {bound} bound tables, "
          f"{sum(1 for m in models if m.about and not m.binding)} aggregates with `about`"
          + ("; column types checked" if with_types else ""))
    return 1 if any(i.level == "error" for i in issues) else 0


def list_tests(model: str | None) -> None:
    onto = load()
    _, hand = _models()
    for m in hand:
        if not m.binding or (model and m.name != model):
            continue
        found, _ = checks(m.binding, onto, m.tests)
        print(m.name)
        for c in found:
            src = "new " if c.generated else "have"
            where = onto.curie(c.shape) if c.shape != "key" else "key"
            path = onto.curie(c.path) if c.shape != "key" else c.path
            print(f"  {src} {c.test:48s} {where} {path} {c.constraint}")


def export(data_dir: str | None, out: str, limit: int | None, tables: list[str] | None) -> None:
    from adp.ecommerce.catalog import table_fqn

    from .export import ntriples

    models, _ = _models()
    con = _warehouse(data_dir)
    n = 0
    with open(out, "w", encoding="utf-8") as f:
        for line in ntriples(con, models, load(), table_fqn, limit, set(tables) if tables else None):
            f.write(line + "\n")
            n += 1
    print(f"wrote {n:,} triples to {out}")


def _graph(data_dir: str | None, limit: int | None):
    from rdflib import Graph

    from adp.ecommerce.catalog import table_fqn

    from .export import ntriples

    models, _ = _models()
    g = Graph()
    g.parse(data="\n".join(ntriples(_warehouse(data_dir), models, load(), table_fqn, limit)), format="nt")
    return g


def validate(data_dir: str | None, limit: int | None) -> int:
    """pyshacl on the knowledge graph, per (shape, property), next to the compiled SQL tests."""
    try:
        from .shacl import validate as shacl
    except ImportError:
        sys.exit("validate needs pyshacl: pip install -e '.[ontology]'")
    onto = load()
    g = _graph(data_dir, limit)
    conforms, violations = shacl(g)
    by_shape = Counter((v.shape, v.path) for v in violations)
    con = _warehouse(data_dir)
    models, _ = _models()
    sql: Counter = Counter()
    for m in models:
        if not m.binding:
            continue
        tests = {t.name: t for t in m.tests}
        for c in checks(m.binding, onto, m.tests)[0]:
            if c.shape != "key":
                sql[(c.shape, c.path)] += con.execute(tests[c.test].failing_sql(m.name)).fetchone()[0]
    print(f"{len(g):,} triples; SHACL {'conforms' if conforms else 'does not conform'}: "
          f"{len(violations):,} violations\n")
    print(f"  {'shape':28s} {'property':20s} {'SHACL':>8s} {'SQL':>8s}")
    disagree = 0
    for key in sorted(set(by_shape) | set(sql)):
        a, b = by_shape.get(key, 0), sql.get(key, 0)
        mark = "" if (a > 0) == (b > 0) else "   <- disagree"
        disagree += bool(mark)
        if a or b or mark:
            print(f"  {onto.curie(key[0]):28s} {onto.curie(key[1]):20s} {a:8,} {b:8,}{mark}")
    print("\nSQL counts failing rows; SHACL counts focus nodes (rows sharing a key are one node)."
          + (" With --limit, references to rows that were cut off look missing." if limit else ""))
    return 1 if disagree else 0


def sparql(query: str, data_dir: str | None, limit: int | None) -> None:
    path = Path(query)
    text = path.read_text() if path.suffix == ".rq" and path.exists() else (QUERIES / f"{query}.rq").read_text()
    g = _graph(data_dir, limit)
    g += load().graph
    res = g.query(text)
    names = [str(v) for v in res.vars]
    print("\t".join(names))
    onto = load()
    for row in res:
        print("\t".join("" if v is None else onto.curie(str(v)) for v in row))


def main(argv: list[str] | None = None) -> int:
    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    p = argparse.ArgumentParser(prog="adp-ontology", description=__doc__.split("\n\n")[0])
    p.add_argument("--data-dir", help="default: $ADP_DATA_DIR or data/ecommerce")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("describe", help="the ontology, or one class or property")
    d.add_argument("name", nargs="?", help="e.g. eco:OrderLine or eco:listPrice")
    li = sub.add_parser("lint", help="check the models' bindings and glossary tags against the ontology")
    li.add_argument("--types", action="store_true", help="also check column types in the built warehouse")
    t = sub.add_parser("tests", help="shape constraints and the tests that check them")
    t.add_argument("model", nargs="?")
    e = sub.add_parser("export", help="write the warehouse as N-Triples")
    e.add_argument("--out", default="knowledge_graph.nt")
    e.add_argument("--limit", type=int, help="rows per table")
    e.add_argument("--table", action="append", help="only these models (repeatable)")
    v = sub.add_parser("validate", help="SHACL-validate the export and compare with the SQL tests")
    v.add_argument("--limit", type=int)
    q = sub.add_parser("sparql", help="run a SPARQL query over the ontology and the exported data")
    q.add_argument("query", help=f"a .rq file, or one of: {', '.join(sorted(f.name[:-3] for f in QUERIES.iterdir() if f.name.endswith('.rq')))}")
    q.add_argument("--limit", type=int, help="rows per table to export first")
    tt = sub.add_parser("turtle", help="print the ontology as Turtle")
    tt.add_argument("--shapes", action="store_true", help="print the SHACL shapes instead")
    args = p.parse_args(argv)

    if args.cmd == "describe":
        describe(args.name)
    elif args.cmd == "lint":
        return run_lint(args.data_dir, args.types)
    elif args.cmd == "tests":
        list_tests(args.model)
    elif args.cmd == "export":
        export(args.data_dir, args.out, args.limit, args.table)
    elif args.cmd == "validate":
        return validate(args.data_dir, args.limit)
    elif args.cmd == "sparql":
        sparql(args.query, args.data_dir, args.limit)
    elif args.cmd == "turtle":
        name = "shapes.ttl" if args.shapes else "ecommerce.ttl"
        sys.stdout.write((resources.files("adp.ontology") / name).read_text())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
