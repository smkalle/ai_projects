"""How a table's rows and columns map to the ontology: a small, R2RML-like binding.

    Binding(
        cls="eco:OrderLine",                          # what one row is
        key=("invoice", "invoice_ts", ...),            # what identifies it
        types=(("line_type = 'product' AND is_cancellation", "eco:CancellationLine"), ...),
        props={"quantity": "eco:quantity", ...},      # column -> datatype property
        links={"invoice": Link("eco:partOfOrder", "eco:Order"), ...},  # column -> relation
    )

`types` refines the class row by row: the first SQL condition a row meets gives its class (a
subclass of `cls`); rows meeting none are `cls`. Shapes for a subclass are checked only on its
rows. A link's column holds the key of the target instance; `when` limits it to some rows.

Instance IRIs are DATA + <class>/<key>, where <class> is the binding's `cls` (or a link's target),
so two tables about the same thing (stg.customers and mart.customer_rfm) describe the same
resources, and a link from one table lands on rows of another.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Link:
    prop: str  # object property
    target: str  # class of the linked instance; the column holds its key
    when: str | None = None  # SQL condition: rows where the link applies (default: all)


@dataclass(frozen=True)
class Binding:
    cls: str
    key: tuple[str, ...]
    props: dict[str, str] = field(default_factory=dict)
    links: dict[str, Link] = field(default_factory=dict)
    types: tuple[tuple[str, str], ...] = ()

    def columns(self) -> dict[str, str]:
        """Every bound column and the property it maps to."""
        return {**self.props, **{c: link.prop for c, link in self.links.items()}}

    def type_sql(self, onto) -> str:
        """A SQL expression giving each row's class IRI."""
        if not self.types:
            return f"'{onto.iri(self.cls)}'"
        whens = " ".join(f"WHEN {cond} THEN '{onto.iri(c)}'" for cond, c in self.types)
        return f"CASE {whens} ELSE '{onto.iri(self.cls)}' END"

    def classes(self, onto) -> list[str]:
        """Every class a row of this table can have."""
        return [onto.iri(self.cls), *(onto.iri(c) for _, c in self.types)]

    def present_sql(self, column: str) -> str:
        """SQL that is true when the row has a value for the column's property."""
        link = self.links.get(column)
        if link and link.when:
            return f"({column} IS NOT NULL AND ({link.when}))"
        return f"{column} IS NOT NULL"
