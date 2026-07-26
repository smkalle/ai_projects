"""
Single-provider Gemini client with a two-rung ladder.

L0  gemini-3.5-flash-lite   $0.30 / $2.50 per 1M   thinking=low
L1  gemini-3.6-flash        $1.50 / $7.50 per 1M   thinking=medium

CRITICAL: this adapter never validates, repairs, or retries on content.
It returns whatever came back. All judgment lives behind the Door and the
Ledger. If this file starts sanitising output, the demo's central claim
is quietly compromised.

Note on the 3.5/3.6 generation: temperature, top_p, top_k, candidate_count
and prefilled model turns are all removed. Passing them errors. thinking_level
is the only tuning knob, which is why it is paired with the model ID below.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, cast

LADDER: list[tuple[str, str]] = [
    (os.getenv("ONTO_MODEL_L0", "gemini-3.5-flash-lite"), "low"),
    (os.getenv("ONTO_MODEL_L1", "gemini-3.6-flash"), "medium"),
]

# Cost per 1M tokens, (input, output). For the cost meter in the UI.
PRICING = {
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.6-flash": (1.50, 7.50),
}


def max_rung() -> int:
    """ONTO_LADDER_MAX=0 pins to Flash-Lite only."""
    return min(int(os.getenv("ONTO_LADDER_MAX", "1")), len(LADDER) - 1)


@dataclass
class LLMReply:
    raw: dict
    model: str
    tokens_in: int
    tokens_out: int
    error: str | None = None

    @property
    def cost_usd(self) -> float:
        pin, pout = PRICING.get(self.model, (0.0, 0.0))
        return (self.tokens_in * pin + self.tokens_out * pout) / 1_000_000


SYSTEM_PROMPT = """You are an order-management agent for an e-commerce platform.

Given a support request and the current world state, propose EXACTLY ONE action
as JSON matching the provided schema. Do not explain. Emit only the JSON object.

If no valid action exists, emit kind "no_action" with a reason.

Keep this ordering stable — it is the cached prefix."""


def build_prompt(request: str, world_ttl: str, violation: str | None = None) -> str:
    """
    Stable prefix first (system + world + schema), volatile suffix last.
    This ordering is what makes prompt caching effective.

    On repair, the model receives the violation message ONLY — never the
    prior conversation. That is the logic-drift guardrail.
    """
    parts = [SYSTEM_PROMPT, "\n## World state (Turtle)\n", world_ttl]
    if violation:
        parts += [
            "\n## Your previous proposal was rejected\n",
            violation,
            (
                "\nPropose a different action that does not violate this constraint. "
                "If no such action exists, emit no_action."
            ),
        ]
    parts += ["\n## Request\n", request]
    return "\n".join(parts)


def propose(prompt: str, schema: dict, rung: int) -> LLMReply:
    """Call Gemini at the given rung. Returns raw output, unjudged."""
    model_id, thinking = LADDER[rung]

    try:
        from google import genai
    except ImportError:
        return LLMReply({}, model_id, 0, 0, error="google-genai not installed")

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return LLMReply({}, model_id, 0, 0, error="GEMINI_API_KEY not set")

    try:
        client = genai.Client(api_key=api_key)
        config = {
            "response_mime_type": "application/json",
            "response_json_schema": schema,
            "thinking_config": {"thinking_level": thinking},
        }
        r = client.models.generate_content(
            model=model_id,
            contents=prompt,
            config=cast(Any, config),
        )
        usage = getattr(r, "usage_metadata", None)
        tin = getattr(usage, "prompt_token_count", 0) or 0
        tout = getattr(usage, "candidates_token_count", 0) or 0

        # Malformed JSON is the Door's problem, not ours. Hand it over as
        # an empty dict so the Door produces a real validation error.
        try:
            raw = json.loads(r.text or "")
        except (json.JSONDecodeError, TypeError):
            raw = {"__unparseable__": str(getattr(r, "text", ""))[:400]}

        return LLMReply(raw, model_id, tin, tout)

    except Exception as e:  # noqa: BLE001 - surfaced to UI, never swallowed
        return LLMReply({}, model_id, 0, 0, error=f"{type(e).__name__}: {e}")
