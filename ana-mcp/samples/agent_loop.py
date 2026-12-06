#!/usr/bin/env python3
"""
Agent loop sample: an LLM-style tool-calling loop against the ana-booking MCP server.

The loop is real; the "model" is scripted so the sample runs with no API key and
no vendor SDK. Swap `scripted_model()` for a real model call — the shape is
exactly what OpenAI / Anthropic tool calling expects:

    model -> tool_calls -> dispatch via MCP -> tool results -> model -> answer

Run:
    pip install mcp
    python3 agent_loop.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(HERE, "..", "mcp", "server.py")
TOOLS_FILE = os.path.join(HERE, "tools_openai.json")
PYTHON = os.environ.get("ANA_PYTHON", sys.executable)


# --------------------------------------------------------------------------
# 1. Tool schema — this is what you send to the model
# --------------------------------------------------------------------------

with open(TOOLS_FILE) as fh:
    TOOLS = json.load(fh)


# --------------------------------------------------------------------------
# 2. The "model"
# --------------------------------------------------------------------------

def scripted_model(messages: list[dict], tools: list[dict]) -> dict:
    """Stand-in for an LLM: returns tool calls, then a final answer.

    Replace with, e.g.:

        resp = client.chat.completions.create(
            model="gpt-4o", messages=messages, tools=tools)
        return resp.choices[0].message
    """
    if not any(m["role"] == "tool" for m in messages):
        return {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "ana_search_fares",
                        "arguments": json.dumps({
                            "origin": "DEL",
                            "destination": "NRT",
                            "departure_date": "2026-12-25",
                            "return_date": "2027-01-06",
                            "cabin": "ECONOMY",
                            "convert_to": "INR",
                        }),
                    },
                }
            ],
        }

    tool_payload = json.loads(messages[-1]["content"])
    low = tool_payload.get("combined_lowest") or {}
    amount = (low.get("total") or {}).get("amount")
    inr = low.get("converted_total")
    return {
        "role": "assistant",
        "content": (
            f"ANA Delhi to Tokyo, out 25 Dec and back 6 Jan: the round-trip "
            f"through-fare is {amount} JPY"
            + (f" (about {inr:,.0f} INR)" if inr else "")
            + ". Quoting it as two one-ways would overstate the price."
        ),
    }


# --------------------------------------------------------------------------
# 3. MCP dispatch
# --------------------------------------------------------------------------

class MCPToolbox:
    """Owns one MCP session and executes tool calls by name."""

    def __init__(self) -> None:
        self._session: ClientSession | None = None

    async def __aenter__(self):
        self._params = StdioServerParameters(command=PYTHON, args=[SERVER])
        self._ctx = stdio_client(self._params)
        read, write = await self._ctx.__aenter__()
        self._session_ctx = ClientSession(read, write)
        self._session = await self._session_ctx.__aenter__()
        await self._session.initialize()
        return self

    async def __aexit__(self, *exc):
        await self._session_ctx.__aexit__(*exc)
        await self._ctx.__aexit__(*exc)

    async def call(self, name: str, arguments: dict) -> dict:
        result = await self._session.call_tool(name, arguments)
        text = result.content[0].text if result.content else "{}"
        return json.loads(text)


# --------------------------------------------------------------------------
# 4. The loop
# --------------------------------------------------------------------------

async def run(question: str, max_turns: int = 6) -> str:
    messages = [{"role": "user", "content": question}]

    async with MCPToolbox() as toolbox:
        for turn in range(max_turns):
            msg = scripted_model(messages, TOOLS)
            messages.append(msg)

            if not msg.get("tool_calls"):
                return msg["content"]

            for call in msg["tool_calls"]:
                fn = call["function"]
                args = json.loads(fn["arguments"])
                print(f"  [turn {turn}] {fn['name']}({json.dumps(args)[:70]}…)",
                      file=sys.stderr)
                data = await toolbox.call(fn["name"], args)
                messages.append({
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": json.dumps(data),
                })

    return "stopped after max turns"


if __name__ == "__main__":
    question = ("What does ANA charge for Delhi to Tokyo, out 25 Dec 2026, "
                "back 6 Jan 2027, economy? Give me the total in INR too.")
    answer = asyncio.run(run(question))
    print(f"\nQ: {question}\nA: {answer}")
