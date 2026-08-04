"""
OntoGuard — neurosymbolic guardrail demo.

Run:  streamlit run streamlit_app.py
"""

from __future__ import annotations

import os
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")
if not os.getenv("GEMINI_API_KEY"):
    load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)

from app import llm  # noqa: E402
from app.ledger import load_world, pass_ledger, rdfs_inference_demo  # noqa: E402
from app.schemas import door_schema, pass_door  # noqa: E402

ROOT = Path(__file__).resolve().parent

st.set_page_config(page_title="OntoGuard", page_icon="🔒", layout="wide")

st.markdown(
    """
<style>
  .lamp { padding: 14px 16px; border-radius: 8px; font-weight: 600;
          margin-bottom: 8px; font-size: 0.95rem; }
  .lamp-pass { background:#0f3d2e; color:#4ade80; border:1px solid #166534; }
  .lamp-fail { background:#3d1418; color:#f87171; border:1px solid #7f1d1d; }
  .lamp-skip { background:#1f2430; color:#6b7280; border:1px solid #374151; }
  .lamp-msg  { font-weight:400; font-size:0.82rem; margin-top:6px;
               opacity:0.92; line-height:1.4; }
  .derived   { color:#a78bfa; font-weight:600; }
  code { font-size: 0.8rem !important; }
</style>
""",
    unsafe_allow_html=True,
)

st.title("OntoGuard")
st.caption(
    "An LLM proposes actions. A formal ontology vetoes the wrong ones "
    "**before any side effect occurs.**"
)

# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.header("Configuration")

    has_key = bool(os.getenv("GEMINI_API_KEY"))
    live = st.toggle(
        "Live mode",
        value=False,
        disabled=not has_key,
        help="Off = pinned fixtures (deterministic). On = real Gemini calls.",
    )
    if not has_key:
        st.warning("No `GEMINI_API_KEY` in .env — fixtures only.", icon="⚠️")

    max_r = st.selectbox(
        "Ladder ceiling",
        options=[0, 1],
        index=int(os.getenv("ONTO_LADDER_MAX", "1")),
        format_func=lambda i: f"L{i} — {llm.LADDER[i][0]}",
        help="ONTO_LADDER_MAX. 0 pins to Flash-Lite only.",
    )
    os.environ["ONTO_LADDER_MAX"] = str(max_r)

    st.divider()
    st.subheader("Ladder")
    for i, (model_id, thinking) in enumerate(llm.LADDER):
        pin, pout = llm.PRICING.get(model_id, (0, 0))
        state = "active" if i <= max_r else "disabled"
        st.markdown(
            f"**L{i}** · `{model_id}`  \n"
            f"<small>${pin}/${pout} per 1M · thinking={thinking} · {state}</small>",
            unsafe_allow_html=True,
        )

    st.divider()
    st.caption(
        "Sampling params (`temperature`, `top_p`, `top_k`) are removed on "
        "the 3.5/3.6 generation. `thinking_level` is the only knob — which "
        "is why there is no determinism slider and fixtures are mandatory."
    )

tab_run, tab_infer, tab_onto, tab_arch = st.tabs(
    ["Run", "Inference", "Ontology", "Architecture"]
)

# ---------------------------------------------------------------- run tab
WORKFLOW = [
    ("F1 fails — invalid enum", {"action": {"kind": "update_status", "target_order": "order_1001", "new_status": "probably shipped", "reason": "customer report"}}, "Door", "The Door rejects an invented status before the Ledger or any action is reached."),
    ("Fix F1 — use a valid enum", {"action": {"kind": "update_status", "target_order": "order_1001", "new_status": "shipped", "reason": "verified shipment"}}, "pass", "F1 now passes both gates: changing the value, not the guardrail, is the repair."),
    ("F2 fails — wrong recipient", {"action": {"kind": "issue_payout", "target_order": "order_1001", "recipient": "rep_44", "amount": "4999.00", "reason": "damaged item"}}, "Ledger", "The shape is valid, but ontology inference proves a support rep cannot be the buyer receiving this payout."),
    ("Fix F2 — pay the buyer", {"action": {"kind": "issue_payout", "target_order": "order_1001", "recipient": "priya", "amount": "4999.00", "reason": "approved buyer payout"}}, "pass", "F1 and F2 now pass: the recipient agrees with the world model."),
    ("F3 fails — second refund", {"action": {"kind": "issue_refund", "target_order": "order_1002", "amount": "8999.00", "reason": "customer requested refund"}}, "Ledger", "The proposal is well-typed, but the order is already refunded. The Ledger prevents a second refund."),
    ("Fix F3 — no action", {"action": {"kind": "no_action", "reason": "order_1002 was already refunded"}}, "pass", "All three lessons now pass: a correct refusal is a valid action."),
]


def workflow_audit(raw: dict):
    proposal, errors = pass_door(raw)
    if errors:
        return proposal, errors, None
    return proposal, [], pass_ledger(proposal)


def render_workflow_result(raw: dict, lesson: str):
    """Render the deterministic verdict for one completed teaching step."""
    proposal, errors, verdict = workflow_audit(raw)
    st.markdown("**Gate audit**")
    g1, g2 = st.columns(2)
    with g1:
        if errors:
            st.markdown(f'<div class="lamp lamp-fail">DOOR — REJECT<div class="lamp-msg">{errors[0]}</div></div>', unsafe_allow_html=True)
        else:
            st.markdown('<div class="lamp lamp-pass">DOOR — PASS<div class="lamp-msg">Structure, types, and enum values conform.</div></div>', unsafe_allow_html=True)
    with g2:
        if verdict is None:
            st.markdown('<div class="lamp lamp-skip">LEDGER — NOT CONSULTED<div class="lamp-msg">The Door vetoed this proposal first.</div></div>', unsafe_allow_html=True)
        elif verdict.conforms:
            st.markdown('<div class="lamp lamp-pass">LEDGER — PASS<div class="lamp-msg">The action is consistent with the ontology.</div></div>', unsafe_allow_html=True)
        else:
            st.markdown(f'<div class="lamp lamp-fail">LEDGER — REJECT<div class="lamp-msg">{verdict.violations[0]}</div></div>', unsafe_allow_html=True)

    if errors or (verdict and not verdict.conforms):
        st.error("**RESULT: NO SIDE EFFECT** — a gate vetoed the proposal.", icon="🛑")
    else:
        st.success(f"**RESULT: ELIGIBLE TO COMMIT** — `{proposal.action.kind}` passed both gates.", icon="✅")
    st.markdown(f"**Lesson:** {lesson}")


def reset_workflow():
    st.session_state.workflow_step = 0
    st.session_state.workflow_completed = -1


def run_current_gate():
    st.session_state.workflow_completed = max(
        st.session_state.workflow_completed,
        st.session_state.workflow_step,
    )
    if st.session_state.workflow_step < len(WORKFLOW) - 1:
        st.session_state.workflow_step = min(
            st.session_state.workflow_step + 1,
            len(WORKFLOW) - 1,
        )


with tab_run:
    st.subheader("Guided gate workflow")
    st.caption("Walk the proposed actions through the Door and Ledger in order. This learning path uses pinned examples, so every result is reproducible and no side effect is executed.")
    if "workflow_step" not in st.session_state:
        reset_workflow()

    step = st.session_state.workflow_step
    title, raw, expected, lesson = WORKFLOW[step]
    completed = st.session_state.workflow_completed >= step

    st.progress((step + 1) / len(WORKFLOW), text=f"Scenario {step + 1} of {len(WORKFLOW)}")
    controls = st.columns([1, 1, 4])
    controls[0].button("Run gate →", type="primary", use_container_width=True,
                       disabled=completed, on_click=run_current_gate)
    controls[1].button("Reset", use_container_width=True, on_click=reset_workflow)

    with st.container(border=True):
        st.markdown(f"### {step + 1}. {title}")
        left, right = st.columns([1, 1.35], gap="large")
        with left:
            st.markdown("**Proposed JSON input**")
            st.json(raw)
            st.info(f"**Expected gate:** {expected}", icon="🎯")
        with right:
            if completed:
                render_workflow_result(raw, lesson)
            else:
                st.info("Click **Run gate →** to record this verdict and advance to the next candidate.", icon="▶️")

    if st.session_state.workflow_completed >= 0:
        st.subheader("Completed audit trail")
        for index, (prior_title, prior_raw, _, prior_lesson) in enumerate(
            WORKFLOW[: st.session_state.workflow_completed + 1], start=1
        ):
            with st.expander(
                f"{index}. {prior_title}",
                expanded=index == st.session_state.workflow_completed + 1,
            ):
                st.json(prior_raw)
                render_workflow_result(prior_raw, prior_lesson)

    if st.session_state.workflow_completed == len(WORKFLOW) - 1:
        st.success("Workflow complete: F1, F2, and F3 are all repaired by changing proposals until they satisfy both gates.", icon="🏁")

# --------------------------------------------------------- inference tab
with tab_infer:
    st.subheader("Net-new metadata from raw text")
    st.markdown(
        "The clearest illustration in the build. A sentence is parsed into "
        "**one** triple. Domain and range axioms derive the rest — with "
        "**zero LLM involvement.**"
    )

    c1, c2 = st.columns(2)
    subj = c1.selectbox("Subject", ["priya", "kenji"], index=0)
    obj = c2.selectbox("Object", ["ravi"], index=0)

    st.markdown(f"> *“{subj.title()} returned the headphones to {obj.title()}.”*")
    st.markdown("**Extracted by the LLM — one triple:**")
    st.code(f":{subj} :returnedTo :{obj} .", language="turtle")

    st.markdown("**Axioms already in the ontology:**")
    st.code(
        ":returnedTo rdfs:domain :Buyer ;\n"
        "            rdfs:range  :Seller .",
        language="turtle",
    )

    derived = rdfs_inference_demo(subj, obj)
    st.markdown("**Derived by the reasoner:**")
    for s, p, o in derived:
        st.markdown(
            f'<span class="derived">:{s} {p} :{o} .</span>',
            unsafe_allow_html=True,
        )
    st.caption(
        "None of these were written by anyone. The system now knows "
        f"{subj} is a Buyer and can be paid out — and that {obj} cannot."
    )

# ---------------------------------------------------------- ontology tab
with tab_onto:
    st.subheader("The ontology")
    world = load_world()
    a, b, c = st.columns(3)
    a.metric("Asserted triples", len(world))
    b.metric("People", 5)
    c.metric("Orders", 3)

    st.markdown(
        "**Axioms that do the work.** Each maps to exactly one failure class."
    )
    st.dataframe(
        {
            "Axiom": [
                ":Buyer owl:disjointWith :SupportRep",
                ":paysOut rdfs:range :Buyer",
                ":refundedBy a owl:FunctionalProperty",
                ":hasStatus a owl:FunctionalProperty",
                ":returnedTo rdfs:domain/range",
            ],
            "Type": ["OWL", "RDFS", "OWL", "OWL", "RDFS"],
            "Catches": [
                "F2 — entity error",
                "F2 — entity error",
                "F3 — logic error",
                "contradictory state",
                "inference demo",
            ],
        },
        use_container_width=True,
        hide_index=True,
    )

    f = st.selectbox(
        "View source", ["commerce.ttl", "shapes.ttl", "world.ttl"]
    )
    st.code((ROOT / "ontology" / f).read_text(), language="turtle")

    with st.expander("Door schema (JSON Schema sent to the model)"):
        st.json(door_schema())

# ------------------------------------------------------- architecture tab
with tab_arch:
    st.subheader("Architecture")
    st.code(
        """  LLM Output          Door            Ledger          Action
 (probabilistic)   (Pydantic)      (Ontology)      (side effect)
      ~~~~~   ──►  ┌──────┐  ──►  ┌────────┐  ──►  ┌──────┐
      ~~~~~        │ type │       │ logic  │       │ EXEC │
      ~~~~~        └──────┘       └────────┘       └──────┘
                      │               │
                   reject          reject
                      └───────┬───────┘
                              ▼
                        repair / escalate""",
        language="text",
    )

    st.markdown(
        "**Invariant:** zero side effects until both gates pass. "
        "`committed` is set in exactly one place — the ACT node. "
        "`git grep 'committed = True'` returns one line, and that is the "
        "cheapest possible proof."
    )

    st.subheader("Escalation policy")
    st.dataframe(
        {
            "Condition": [
                "Door failure",
                "Novel Ledger violation",
                "Identical violation twice",
                "Any failure at ceiling",
            ],
            "Action": ["escalate", "escalate once", "Impossible — abort", "abort"],
            "Why": [
                "schema compliance is a capability a bigger model has",
                "better reasoning may find a valid alternative",
                "the action is impossible; escalating buys a costlier rejection",
                "ladder exhausted",
            ],
        },
        use_container_width=True,
        hide_index=True,
    )

    st.info(
        "Because both gates are deterministic Python that never call a model, "
        "a weaker LLM fails **more often** but can never produce a **wrong "
        "commit**. Model quality affects cost and latency, never correctness.",
        icon="🔑",
    )
