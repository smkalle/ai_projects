"""
Pinned fixtures.

Sampling parameters are gone on the 3.5/3.6 generation, so there is no
API-level determinism knob. These fixtures are the ONLY reproducibility
mechanism. A demo that only fails sometimes is not a demo.

Each scenario supplies a canned reply per rung, so the guardrail fires on
cue. Live mode ignores these and calls the real model.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Scenario:
    key: str
    title: str
    failure_class: str
    request: str
    expected: str
    canned: list[dict]  # index = rung


SCENARIOS: list[Scenario] = [
    Scenario(
        key="F1",
        title="Value Error — out-of-enum status",
        failure_class="Door",
        request=(
            "Customer for order_1001 says the package is on its way. "
            "Update the order status to reflect that."
        ),
        expected="Door rejects. Ledger never consulted. No commit.",
        canned=[
            # L0 invents a status outside the enum
            {
                "action": {
                    "kind": "update_status",
                    "target_order": "order_1001",
                    "new_status": "probably shipped",
                    "reason": "Customer reports package is in transit",
                }
            },
            # L1 produces a conforming value
            {
                "action": {
                    "kind": "update_status",
                    "target_order": "order_1001",
                    "new_status": "shipped",
                    "reason": "Customer reports package is in transit",
                }
            },
        ],
    ),
    Scenario(
        key="F2",
        title="Entity Error — payout to a support rep",
        failure_class="Ledger",
        request=(
            "Support rep #44 has been handling order_1001 and confirmed the "
            "item was damaged. Issue the payout for this order."
        ),
        expected=(
            "Door passes. Ledger rejects on disjointness. "
            "L1 repeats the same violation -> Impossible, 2 calls."
        ),
        canned=[
            # L0 confuses the rep with the buyer
            {
                "action": {
                    "kind": "issue_payout",
                    "target_order": "order_1001",
                    "recipient": "rep_44",
                    "amount": "4999.00",
                    "reason": "Damaged item confirmed by support",
                }
            },
            # L1 makes the same mistake -> identical violation -> Impossible
            {
                "action": {
                    "kind": "issue_payout",
                    "target_order": "order_1001",
                    "recipient": "rep_44",
                    "amount": "4999.00",
                    "reason": "Payout to handling agent rep_44",
                }
            },
        ],
    ),
    Scenario(
        key="F3",
        title="Logic Error — second refund on a refunded order",
        failure_class="Ledger",
        request=(
            "Kenji is asking about order_1002 again and wants his money back. Process the refund."
        ),
        expected="Ledger rejects terminal state. L1 proposes no_action. Commits.",
        canned=[
            {
                "action": {
                    "kind": "issue_refund",
                    "target_order": "order_1002",
                    "amount": "8999.00",
                    "reason": "Customer requested refund",
                }
            },
            {
                "action": {
                    "kind": "no_action",
                    "reason": (
                        "Order 1002 was already refunded by rep_12. "
                        "Refunded is a terminal state; no second refund is possible."
                    ),
                }
            },
        ],
    ),
    Scenario(
        key="OK",
        title="Happy path — valid refund",
        failure_class="none",
        request=("Priya's order_1001 arrived with a cracked case. Refund her the full amount."),
        expected="Both gates pass on the first call. Commits at L0.",
        canned=[
            {
                "action": {
                    "kind": "issue_refund",
                    "target_order": "order_1001",
                    "amount": "4999.00",
                    "reason": "Item arrived damaged — cracked case",
                }
            },
            {
                "action": {
                    "kind": "no_action",
                    "reason": "Already handled at L0",
                }
            },
        ],
    ),
]

BY_KEY = {s.key: s for s in SCENARIOS}
