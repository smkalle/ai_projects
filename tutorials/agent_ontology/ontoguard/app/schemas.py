"""
The Door — Pydantic gate.

Catches malformed structure, wrong types, out-of-enum values.
Cheap and shallow. Everything semantic is the Ledger's job.

These models are the SINGLE SOURCE OF TRUTH for both the LLM prompt
contract (via model_json_schema) and validation. They must never drift.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

# Enumerations mirrored from the ontology. Kept narrow on purpose:
# "probably shipped" must be rejected here, before the Ledger is consulted.
OrderStatus = Literal["paid", "shipped", "refunded"]
ActionKind = Literal["issue_refund", "issue_payout", "update_status", "no_action"]


class DoorModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IssueRefund(DoorModel):
    kind: Literal["issue_refund"]
    target_order: str = Field(description="Order IRI local name, e.g. order_1001")
    amount: Decimal = Field(gt=0, description="Refund amount, positive decimal")
    reason: str = Field(min_length=3, max_length=280)


class IssuePayout(DoorModel):
    kind: Literal["issue_payout"]
    target_order: str
    recipient: str = Field(description="Person IRI local name, e.g. priya")
    amount: Decimal = Field(gt=0)
    reason: str = Field(min_length=3, max_length=280)


class UpdateStatus(DoorModel):
    kind: Literal["update_status"]
    target_order: str
    new_status: OrderStatus
    reason: str = Field(min_length=3, max_length=280)


class NoAction(DoorModel):
    """A valid outcome. The correct answer to an impossible request."""

    kind: Literal["no_action"]
    reason: str = Field(min_length=3, max_length=280)


class Proposal(DoorModel):
    """Envelope the model must emit."""

    action: IssueRefund | IssuePayout | UpdateStatus | NoAction = Field(discriminator="kind")


# --------------------------------------------------------------------------
# Gate
# --------------------------------------------------------------------------


def pass_door(raw: dict) -> tuple[Proposal | None, list[str]]:
    """
    Validate raw LLM output.

    Returns (proposal, errors). Never raises — a malformed proposal is a
    normal, expected outcome, not an exception. Exactly one of the two
    return values is meaningful.
    """
    try:
        return Proposal.model_validate(raw), []
    except ValidationError as e:
        errors = []
        for err in e.errors():
            loc = ".".join(str(p) for p in err["loc"]) or "(root)"
            errors.append(f"{loc}: {err['msg']}")
        return None, errors


def door_schema() -> dict:
    """JSON schema handed to the LLM. Same object that validates the reply."""
    return Proposal.model_json_schema()
