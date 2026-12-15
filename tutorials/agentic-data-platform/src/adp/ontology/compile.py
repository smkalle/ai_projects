"""Compile SHACL shapes to SQL data quality tests for a bound table.

For every property shape that applies to a class a table's rows can have, and every constraint
in it, this produces one check:

* a test the model already has when it is equivalent (the check names it, `generated=False`), so
  nothing runs twice and the model's hand-written tests keep their names;
* otherwise a generated test. Whole-table `sh:minCount 1` and `sh:in` become the platform's
  standard `not_null` and `accepted_values` tests (OpenMetadata knows them); everything else, and
  anything restricted to a subclass's rows, is a SQL query returning the violating rows.

The binding's key also yields `unique` (and `not_null` for a single-column key): an instance must
be identifiable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .binding import Binding
from .vocab import Ontology, PropertyShape

_OPS = {"min_inclusive": ">=", "min_exclusive": ">", "max_inclusive": "<=", "max_exclusive": "<"}


@dataclass(frozen=True)
class Check:
    """One shape constraint (or key rule) on one table, and the test that checks it."""

    shape: str  # node shape IRI, or "key"
    path: str  # property IRI, or the key's columns
    constraint: str
    column: str
    test: str  # test name on the model
    generated: bool
    kind: str = "custom"  # not_null | unique | accepted_values | custom
    columns: tuple[str, ...] = ()
    values: tuple[str, ...] = ()
    sql: str | None = None  # custom: query returning violating rows, with {table}
    description: str = ""


def _snake(s: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", s).lower()


def _lit(v) -> str:
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, int | float):
        return repr(v)
    return "'" + str(v).replace("'", "''") + "'"


def _braces(sql: str) -> str:
    """Escape braces for str.format, which fills in {table} (regexes like [0-9]{8} contain them)."""
    return sql.replace("{", "{{").replace("}", "}}")


def column_for(binding: Binding, onto: Ontology, prop: str) -> str | None:
    """The column bound to `prop`, or to a sub-property of it."""
    cols = binding.columns()
    for col, p in cols.items():
        if onto.iri(p) == prop:
            return col
    for col, p in cols.items():
        if onto.is_a(p, prop):
            return col
    return None


def checks(binding: Binding, onto: Ontology, existing=()) -> tuple[list[Check], list[str]]:
    """Checks for a bound table, and problems (required properties with no column, unsupported
    constraints). `existing` holds the model's own tests: objects with name, kind, columns, values."""
    have = {(t.kind, tuple(t.columns), tuple(str(v) for v in t.values)): t.name for t in existing}
    out: list[Check] = []
    problems: list[str] = []
    row_classes = binding.classes(onto)
    seen_shapes: set[tuple[str, str]] = set()

    def add(c: Check) -> None:
        sig = (c.kind, c.columns, c.values)
        if c.kind != "custom" and sig in have:
            c = Check(**{**c.__dict__, "test": have[sig], "generated": False})
        else:
            twin = next((x for x in out if (x.kind != "custom" and (x.kind, x.columns, x.values) == sig)
                         or (x.kind == "custom" and x.test == c.test)), None)
            if twin is not None:  # one test checks both: record the constraint against it
                c = Check(**{**c.__dict__, "test": twin.test, "generated": False})
        out.append(c)

    # identity: the key
    key = tuple(binding.key)
    add(Check("key", ",".join(key), "unique", ",".join(key), f"{'_'.join(key)}_unique", True, "unique", key,
              description=f"From the ontology: each row is one {onto.label(binding.cls)}, identified by "
                          f"{', '.join(key)}."))
    if len(key) == 1:
        add(Check("key", key[0], "not_null", key[0], f"{key[0]}_not_null", True, "not_null", key,
                  description=f"From the ontology: every {onto.label(binding.cls)} has its identifier."))

    for cls in row_classes:
        for shape in onto.shapes_for(cls):
            if (shape.shape, shape.path) in seen_shapes:
                continue
            seen_shapes.add((shape.shape, shape.path))
            applies = [c for c in row_classes if shape.target in onto.ancestors(c)]
            whole = len(applies) == len(row_classes)
            problems += [f"{onto.curie(shape.shape)} {onto.curie(shape.path)}: {u} is not supported"
                         for u in shape.unsupported]
            col = column_for(binding, onto, shape.path)
            if col is None:
                if any(c.kind == "min_count" for c in shape.constraints):
                    problems.append(f"{onto.curie(shape.shape)} requires {onto.curie(shape.path)} on "
                                    f"{onto.curie(shape.target)}, but no column is bound to it")
                continue
            for con in shape.constraints:
                add(_check(binding, onto, shape, con, col, whole, applies))
    return out, problems


def _check(b: Binding, onto: Ontology, s: PropertyShape, con, col: str, whole: bool, applies: list[str]) -> Check:
    what = onto.label(s.target)
    plain_link = col not in b.links or not b.links[col].when
    prop = onto.label(s.path)
    if s.message:
        reason = s.message
    elif con.kind == "min_count":
        reason = f"every {what} has a {prop}"
    elif con.kind == "in":
        reason = f"{prop} is one of {', '.join(map(str, con.value))}"
    elif con.kind == "pattern":
        reason = f"{prop} matches {con.value}"
    else:
        reason = f"{prop} {_OPS[con.kind]} {con.value} on every {what}"
    desc = f"From the ontology ({onto.curie(s.shape)}): {reason}"
    base = {"shape": s.shape, "path": s.path, "constraint": con.kind, "column": col, "description": desc}

    if whole and plain_link and con.kind == "min_count":
        return Check(**base, test=f"{col}_not_null", generated=True, kind="not_null", columns=(col,))
    if whole and con.kind == "in":
        vals = tuple(str(v) for v in con.value)
        return Check(**base, test=f"{col}_accepted_values", generated=True, kind="accepted_values",
                     columns=(col,), values=vals)

    if con.kind == "min_count":
        bad = f"NOT {b.present_sql(col)}"
    elif con.kind == "in":
        bad = f"{col} IS NOT NULL AND CAST({col} AS VARCHAR) NOT IN ({', '.join(_lit(str(v)) for v in con.value)})"
    elif con.kind == "pattern":
        bad = f"{col} IS NOT NULL AND NOT regexp_matches(CAST({col} AS VARCHAR), {_lit(con.value)})"
    else:
        bad = f"{col} IS NOT NULL AND NOT ({col} {_OPS[con.kind]} {_lit(con.value)})"
    name = {"min_count": "required", "in": "in_set", "pattern": "pattern",
            "min_inclusive": "min", "min_exclusive": "above", "max_inclusive": "max",
            "max_exclusive": "below"}[con.kind]
    if whole:
        sql = f"SELECT * FROM {{table}} WHERE {_braces(bad)}"
        test = f"onto_{col}_{name}"
    else:
        classes = ", ".join(_lit(c) for c in applies)
        sql = (f"SELECT * FROM (SELECT *, {_braces(b.type_sql(onto))} AS __class FROM {{table}}) "
               f"WHERE __class IN ({_braces(classes)}) AND {_braces(bad)}")
        test = f"onto_{col}_{name}_{_snake(onto.curie(s.target).split(':')[-1])}"
    return Check(**base, test=test, generated=True, kind="custom", sql=sql)
