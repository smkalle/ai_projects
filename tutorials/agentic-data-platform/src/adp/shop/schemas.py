"""Validate UCP payloads against the official UCP 2026-04-08 JSON schemas (vendored in ucp_spec/).

UCP publishes one schema per entity, written for responses. Each property is annotated with
`ucp_request`: whether a request must send it (`required`), may send it (`optional`) or must
not (`omit`), sometimes per operation (`{"create": "required", "update": "optional", ...}`).
`request_validator("create")` applies those annotations to every schema file and validates a
request with the result, the way the protocol's own tooling derives request schemas.

Everything resolves locally: the schemas' `$id`s are registered in a `referencing.Registry`,
so validation never fetches anything from the network.
"""

from __future__ import annotations

import copy
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

SPEC_DIR = Path(__file__).parent / "ucp_spec"
SCHEMA_DIR = SPEC_DIR / "schemas"
BASE = "https://ucp.dev/schemas/"

# What each operation's payload is, as a reference into the schemas.
CHECKOUT = BASE + "shopping/fulfillment.json#/$defs/dev.ucp.shopping.checkout"  # checkout + fulfillment
ROOTS = {
    "checkout": CHECKOUT,
    "search_request": BASE + "shopping/catalog_search.json#/$defs/search_request",
    "search_response": BASE + "shopping/catalog_search.json#/$defs/search_response",
    "lookup_request": BASE + "shopping/catalog_lookup.json#/$defs/lookup_request",
    "lookup_response": BASE + "shopping/catalog_lookup.json#/$defs/lookup_response",
    "get_product_request": BASE + "shopping/catalog_lookup.json#/$defs/get_product_request",
    "get_product_response": BASE + "shopping/catalog_lookup.json#/$defs/get_product_response",
    "error_response": BASE + "shopping/types/error_response.json",
    "business_profile": BASE + "ucp.json#/$defs/business_schema",
    "platform_profile": BASE + "ucp.json#/$defs/platform_schema",
}


def _load() -> dict[str, dict]:
    docs = {}
    for f in sorted(SCHEMA_DIR.rglob("*.json")):
        doc = json.loads(f.read_text())
        docs[doc.get("$id") or BASE + f.relative_to(SCHEMA_DIR).as_posix()] = doc
    return docs


def for_request(node: Any, op: str) -> Any:
    """Apply `ucp_request` annotations for one operation (create | update | complete)."""
    if isinstance(node, list):
        return [for_request(x, op) for x in node]
    if not isinstance(node, dict):
        return node
    out = {k: for_request(v, op) for k, v in node.items() if k != "ucp_request"}
    props = node.get("properties")
    if isinstance(props, dict):
        required = list(node.get("required", []))
        kept = {}
        for name, sub in props.items():
            mode = sub.get("ucp_request") if isinstance(sub, dict) else None
            if isinstance(mode, dict):
                mode = mode.get(op)
            if mode == "omit":
                required = [r for r in required if r != name]
                continue
            if mode == "required" and name not in required:
                required.append(name)
            elif mode == "optional":
                required = [r for r in required if r != name]
            kept[name] = for_request(sub, op)
        out["properties"] = kept
        if required:
            out["required"] = required
        else:
            out.pop("required", None)
    return out


@lru_cache(maxsize=None)
def registry(op: str | None = None) -> Registry:
    """All UCP schemas; with `op`, rewritten as that operation's request schemas."""
    docs = _load()
    if op:
        docs = {i: for_request(copy.deepcopy(d), op) for i, d in docs.items()}
    return Registry().with_resources(
        (i, Resource.from_contents(d, default_specification=DRAFT202012)) for i, d in docs.items())


@lru_cache(maxsize=None)
def validator(root: str, op: str | None = None) -> Draft202012Validator:
    ref = ROOTS.get(root, root)
    return Draft202012Validator({"$ref": ref}, registry=registry(op))


def request_validator(op: str, root: str = "checkout") -> Draft202012Validator:
    return validator(root, op)


def errors(v: Draft202012Validator, payload: Any, limit: int = 5) -> list[dict[str, str]]:
    """Validation errors as UCP-style (path, message) pairs, most specific first."""
    found = sorted(v.iter_errors(payload), key=lambda e: (-len(e.absolute_path), e.message))
    out = []
    for e in found[:limit]:
        path = "$" + "".join(f"[{p}]" if isinstance(p, int) else f".{p}" for p in e.absolute_path)
        out.append({"path": path, "message": e.message[:300]})
    return out


def check(root: str, payload: Any, op: str | None = None) -> list[dict[str, str]]:
    """Errors validating `payload` against `root` (a ROOTS key or a schema URI); [] when valid."""
    return errors(validator(root, op), payload)


def mcp_openrpc() -> dict:
    return json.loads((SPEC_DIR / "services" / "shopping" / "mcp.openrpc.json").read_text())
