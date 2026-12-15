"""Validate an exported knowledge graph against shapes.ttl with a SHACL engine (pyshacl).

This is the reference the SQL compiler is tested against: on the same data, the shapes a SHACL
engine reports as violated must be the ones whose compiled tests fail. Needs the `ontology` extra.
"""

from __future__ import annotations

from dataclasses import dataclass

from rdflib import Graph
from rdflib.namespace import SH

from .vocab import load


@dataclass(frozen=True)
class Violation:
    focus: str
    shape: str  # node shape IRI
    path: str
    message: str


def validate(data: Graph) -> tuple[bool, list[Violation]]:
    from pyshacl import validate as shacl

    onto = load()
    conforms, report, _ = shacl(data, shacl_graph=onto.shapes_graph, ont_graph=onto.graph,
                                inference="rdfs", abort_on_first=False, allow_warnings=True)
    out = []
    for r in report.subjects(SH.resultSeverity, SH.Violation):
        source = report.value(r, SH.sourceShape)
        node_shape = next(iter(onto.shapes_graph.subjects(SH.property, source)), source)
        out.append(Violation(str(report.value(r, SH.focusNode)), str(node_shape),
                             str(report.value(r, SH.resultPath)), str(report.value(r, SH.resultMessage))))
    return bool(conforms), out
