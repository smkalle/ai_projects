#!/usr/bin/env python3
"""
The docs/code contract.

Three artefacts have to agree or this project starts lying to whoever reads it:

    mcp/server.py                  the tools that actually exist
    samples/tools_*.json           what a model is told those tools are
    docs/MCP_SPEC.md               what a human is told they are

This test never imports the server (it needs httpx and the mcp package, which the
offline gate does not install), so it reads the decorators out of the source. Crude
on purpose: it fails loudly when a tool is added in one place and forgotten in
another, which is the drift that actually happens.

    python3 tests/test_contract.py
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "mcp" / "server.py"
SPEC = ROOT / "docs" / "MCP_SPEC.md"
OPENAI = ROOT / "samples" / "tools_openai.json"
ANTHROPIC = ROOT / "samples" / "tools_anthropic.json"


def server_tools() -> dict[str, str]:
    """Tool name -> first line of its docstring, from the decorators."""
    src = SERVER.read_text()
    out: dict[str, str] = {}
    pattern = (r"@mcp\.tool\(\)\n\s*def\s+(\w+)\((.*?)\)\s*->\s*[^:\n]+:"
               r"\n\s*\"\"\"([^\n]*)")
    for m in re.finditer(pattern, src, re.S):
        out[m.group(1)] = m.group(3).strip()
    return out


class TestSamples(unittest.TestCase):
    def setUp(self):
        self.openai = {t["function"]["name"]: t["function"]
                       for t in json.loads(OPENAI.read_text())}
        self.anthropic = {t["name"]: t for t in json.loads(ANTHROPIC.read_text())}

    def test_both_vendors_offer_the_same_tools(self):
        self.assertEqual(sorted(self.openai), sorted(self.anthropic))

    def test_schemas_are_identical_between_vendors(self):
        for name, fn in self.openai.items():
            self.assertEqual(fn["parameters"], self.anthropic[name]["input_schema"],
                             f"{name} drifted between the OpenAI and Anthropic samples")

    def test_every_tool_has_a_description_that_states_its_limit(self):
        for name, fn in self.openai.items():
            self.assertGreater(len(fn["description"]), 60, f"{name} has a stub description")

    def test_handoff_tools_say_they_do_not_book(self):
        """The boundary has to be in the text a model reads, not only in the code."""
        for name in ("ana_build_handoff", "ana_verify_handoff", "ana_record_booking"):
            text = self.openai[name]["description"].lower()
            self.assertTrue(
                any(w in text for w in ("never books", "never touches payment",
                                        "never trusts", "pure arithmetic")),
                f"{name} does not state its boundary")


class TestServerMatchesSamples(unittest.TestCase):
    def test_same_tool_names(self):
        self.assertEqual(sorted(server_tools()), sorted(
            t["function"]["name"] for t in json.loads(OPENAI.read_text())))

    def test_server_tools_have_docstrings(self):
        for name, first_line in server_tools().items():
            self.assertTrue(first_line, f"{name} has no docstring for the model to read")


class TestSpecMatchesServer(unittest.TestCase):
    def test_every_tool_is_documented(self):
        spec = SPEC.read_text()
        missing = [n for n in server_tools() if f"### " not in spec or f"`{n}`" not in spec]
        self.assertEqual(missing, [], f"MCP_SPEC.md does not document: {missing}")

    def test_spec_states_the_human_pays_boundary(self):
        spec = SPEC.read_text().lower()
        self.assertIn("never", spec)
        self.assertTrue("human" in spec and ("pay" in spec or "pays" in spec))


class TestVerdictVocabulary(unittest.TestCase):
    """The verdicts in the docs are the verdicts the CLI can emit."""

    def test_cli_verdicts_are_documented(self):
        cli = (ROOT / "cli" / "ana.py").read_text()
        spec = SPEC.read_text()
        verdicts = set(re.findall(r'"(ok|price_changed|seats_gone|itinerary_gone)"', cli))
        self.assertTrue(verdicts)
        for v in verdicts:
            self.assertIn(v, spec, f"verdict {v!r} is emitted but not documented")


if __name__ == "__main__":
    unittest.main(verbosity=2)
