# Samples

Small, runnable examples of driving the `ana-booking` MCP server.

| File | What it shows |
|---|---|
| `mcp_client.py` | Shortest possible MCP client: `initialize` → `tools/list` → `tools/call`. |
| `agent_loop.py` | Full tool-calling loop (model → tool calls → MCP → results → answer). |
| `tools_openai.json` | All eight tools as OpenAI function-calling schemas. |
| `tools_anthropic.json` | The same tools in Anthropic `tools` format. |
| `prompts.md` | Prompt cookbook + a system prompt that prevents bad quotes. |

## Prerequisites

```bash
# the server needs mcp + httpx in its own venv
cd ../mcp
uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt
cd ../samples

# the client sample needs the mcp SDK too
pip install mcp
```

Point the samples at the server's interpreter if it is not the current one:

```bash
ANA_PYTHON=../mcp/.venv/bin/python python3 mcp_client.py
```

## Run

```bash
python3 mcp_client.py DEL NRT 2026-12-25
python3 agent_loop.py
```

`agent_loop.py` prints the tool call it "decided" to make (on stderr) and then a
natural-language answer, so you can see the loop end to end without an API key.

## Wiring a real model

In `agent_loop.py`, replace `scripted_model()` with your provider call and keep
the loop as-is:

```python
# OpenAI
resp = client.chat.completions.create(model="gpt-4o", messages=messages, tools=TOOLS)
msg = resp.choices[0].message.model_dump()

# Anthropic
resp = anthropic.messages.create(
    model="claude-sonnet-4-5", max_tokens=1024,
    system=SYSTEM_PROMPT, messages=messages, tools=TOOLS_ANTHROPIC)
```

Two things to keep: `tool_call_id` must be echoed back on the tool message
(OpenAI), and tool results must be a JSON string, not a dict.
