"""
The Ledger — ontology gate.

Catches actions that are well-formed but FALSE: semantically valid JSON
describing something the world does not permit.

Two mechanisms:
  1. OWL 2 RL entailment  -> derives new facts, detects contradictions
  2. SHACL validation     -> enforces constraints over the derived graph

Nothing here calls an LLM. Given the same proposal and the same world,
this module returns the same verdict every time, forever. That property
is the entire thesis and test T13 exists to defend it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import owlrl
from pyshacl import validate
from rdflib import RDF, Graph, Namespace, URIRef
from rdflib import Literal as RDFLiteral
from rdflib.namespace import OWL, RDFS, SH, XSD

from app.schemas import Proposal

CM = Namespace("http://ontoguard.dev/commerce#")
SCHEMA = Namespace("https://schema.org/")

ONTOLOGY_DIR = Path(__file__).resolve().parent.parent / "ontology"

STATUS_IRI = {
    "paid": CM.Paid,
    "shipped": CM.Shipped,
    "refunded": CM.Refunded,
}

ACTION_CLASS = {
    "issue_refund": CM.IssueRefund,
    "issue_payout": CM.IssuePayout,
    "update_status": CM.UpdateStatus,
}


@dataclass
class LedgerVerdict:
    conforms: bool
    violations: list[str] = field(default_factory=list)
    entailed: list[tuple[str, str, str]] = field(default_factory=list)
    inconsistent: bool = False

    def signature(self) -> tuple[str, ...]:
        """Stable identity for a verdict, used to detect repeated failures."""
        return tuple(sorted(self.violations))


# --------------------------------------------------------------------------
# Graph loading
# --------------------------------------------------------------------------


def load_world() -> Graph:
    g = Graph()
    g.parse(ONTOLOGY_DIR / "commerce.ttl", format="turtle")
    g.parse(ONTOLOGY_DIR / "world.ttl", format="turtle")
    return g


def load_shapes() -> Graph:
    g = Graph()
    g.parse(ONTOLOGY_DIR / "shapes.ttl", format="turtle")
    return g


def _short(term) -> str:
    if isinstance(term, URIRef):
        s = str(term)
        for prefix, ns in (
            ("", str(CM)),
            ("schema:", str(SCHEMA)),
            ("rdf:", str(RDF)),
            ("rdfs:", str(RDFS)),
            ("xsd:", str(XSD)),
        ):
            if s.startswith(ns):
                return prefix + s[len(ns) :]
        return s
    return str(term)


# --------------------------------------------------------------------------
# Proposal -> RDF
# --------------------------------------------------------------------------


def proposal_to_graph(prop: Proposal) -> Graph:
    """Materialise the proposed action as triples so the reasoner can see it."""
    g = Graph()
    g.bind("", CM)
    g.bind("schema", SCHEMA)

    a = prop.action
    if a.kind == "no_action":
        return g  # nothing to validate; trivially conformant

    node = CM["proposed_action"]
    g.add((node, RDF.type, ACTION_CLASS[a.kind]))
    g.add((node, RDF.type, CM.Action))
    g.add((node, CM.targetOrder, CM[a.target_order]))

    if a.kind == "issue_refund":
        g.add((node, CM.amount, RDFLiteral(Decimal(a.amount))))
    elif a.kind == "issue_payout":
        g.add((node, CM.amount, RDFLiteral(Decimal(a.amount))))
        g.add((node, CM.recipient, CM[a.recipient]))
        # The load-bearing triple for F2: paysOut has rdfs:range :Buyer,
        # so this entails the recipient is a Buyer. If they are a SupportRep,
        # the disjointness axiom is violated.
        g.add((node, CM.paysOut, CM[a.recipient]))
    elif a.kind == "update_status":
        g.add((node, CM.newStatus, STATUS_IRI[a.new_status]))

    return g


# --------------------------------------------------------------------------
# The gate
# --------------------------------------------------------------------------


def pass_ledger(prop: Proposal, world: Graph | None = None) -> LedgerVerdict:
    """
    Run OWL 2 RL entailment then SHACL validation over world + proposal.

    Deterministic. Same inputs -> same verdict, always.
    """
    world = world if world is not None else load_world()
    reference_violations = _validate_references(prop, world)
    if reference_violations:
        return LedgerVerdict(conforms=False, violations=reference_violations)

    combined = Graph()
    for t in world:
        combined.add(t)

    for t in proposal_to_graph(prop):
        combined.add(t)
    pre_reasoning = set(combined)

    # --- 1. Entailment ---------------------------------------------------
    try:
        owlrl.DeductiveClosure(
            owlrl.OWLRL_Semantics, rdfs_closure=True, axiomatic_triples=False
        ).expand(combined)
    except Exception as exc:
        message = f"Ontology reasoning failed: {type(exc).__name__}."
        return LedgerVerdict(
            conforms=False,
            violations=[message],
            inconsistent=True,
        )

    entailed = [
        (_short(s), _short(p), _short(o))
        for (s, p, o) in combined
        if (s, p, o) not in pre_reasoning
    ]
    entailed.sort()

    # OWL 2 RL signals contradiction by entailing owl:Nothing membership
    # or by asserting sameAs across disjoint classes. Detect explicitly.
    contradiction_msgs = _detect_contradictions(combined, prop)

    # --- 2. SHACL --------------------------------------------------------
    try:
        _conforms, report_graph, _report_text = validate(
            data_graph=combined,
            shacl_graph=load_shapes(),
            ont_graph=None,
            inference="none",
            abort_on_first=False,
            meta_shacl=False,
            advanced=True,
            debug=False,
        )
    except Exception as exc:
        message = f"SHACL validation failed: {type(exc).__name__}."
        return LedgerVerdict(
            conforms=False,
            violations=[message],
            entailed=entailed,
            inconsistent=True,
        )

    violations = contradiction_msgs + _extract_messages(report_graph)
    violations = sorted(set(violations))

    return LedgerVerdict(
        conforms=(not violations),
        violations=violations,
        entailed=entailed,
        inconsistent=bool(contradiction_msgs),
    )


def _validate_references(prop: Proposal, world: Graph) -> list[str]:
    action = prop.action
    if action.kind == "no_action":
        return []

    order = CM[action.target_order]
    violations = []
    if (order, RDF.type, SCHEMA.Order) not in world:
        violations.append(f"Unknown target order: {action.target_order}.")
        return violations

    if action.kind == "issue_payout":
        recipient = CM[action.recipient]
        if not any(world.triples((recipient, RDF.type, None))):
            violations.append(f"Unknown payout recipient: {action.recipient}.")

    if action.kind in ("issue_refund", "issue_payout"):
        order_amount = world.value(order, CM.amount)
        if order_amount is not None and action.amount > Decimal(str(order_amount)):
            violations.append("Action amount exceeds the order amount.")

    return sorted(violations)


def _detect_contradictions(g: Graph, prop: Proposal) -> list[str]:
    """
    Explicit disjointness check.

    OWL 2 RL's contradiction signal is indirect; rather than parse for
    owl:Nothing we check the disjoint pairs directly against the expanded
    graph. Clearer to read, and the message is actually useful to a user.
    """
    msgs: list[str] = []
    disjoint_pairs = set(g.subject_objects(OWL.disjointWith))
    for subj in set(g.subjects(RDF.type, None)):
        types = set(g.objects(subj, RDF.type))
        for a, b in disjoint_pairs:
            if a in types and b in types:
                msgs.append(
                    f"{_short(subj)} is entailed to be both "
                    f"{_short(a)} and {_short(b)}, which are disjoint classes."
                )
    return msgs


def _extract_messages(report_graph: Graph) -> list[str]:
    """Extract deterministic violation messages from the SHACL report graph."""
    msgs = {
        str(message)
        for result in report_graph.subjects(RDF.type, SH.ValidationResult)
        for message in report_graph.objects(result, SH.resultMessage)
    }
    return sorted(msgs)


# --------------------------------------------------------------------------
# RDFS inference demo (spec §5)
# --------------------------------------------------------------------------


def rdfs_inference_demo(subject: str, obj: str) -> list[tuple[str, str, str]]:
    """
    "Priya returned the headphones to Ravi."

    Assert :returnedTo and let domain/range inference derive class
    membership with zero LLM involvement.
    """
    g = Graph()
    g.parse(ONTOLOGY_DIR / "commerce.ttl", format="turtle")
    before = set(g)
    g.add((CM[subject], CM.returnedTo, CM[obj]))
    before.add((CM[subject], CM.returnedTo, CM[obj]))

    owlrl.DeductiveClosure(owlrl.RDFS_Semantics, axiomatic_triples=False).expand(g)

    noise = {RDFS.Resource, URIRef("http://www.w3.org/2002/07/owl#Thing")}
    derived = [
        (_short(s), _short(p), _short(o))
        for (s, p, o) in g
        if (s, p, o) not in before
        and s in (CM[subject], CM[obj])
        and p == RDF.type
        and o not in noise
    ]
    return sorted(set(derived))
