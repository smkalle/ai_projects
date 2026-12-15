"""Universal Commerce Protocol plumbing: the business profile, capability negotiation, envelopes.

Implements UCP release 2026-04-08 (https://ucp.dev, overview: Discovery, Governance and
Negotiation). What the shop declares at /.well-known/ucp:

* service `dev.ucp.shopping` over two transports, REST and MCP (same operations, same state);
* capabilities: checkout, fulfillment (extends checkout), catalog search and catalog lookup;
* one payment handler, a test-only token handler (no real card data is ever accepted).

On every request the platform names its own profile (REST: the `UCP-Agent` header; MCP:
`meta["ucp-agent"].profile`). The shop fetches it, checks its protocol version, and intersects
capabilities as the spec's algorithm says. Responses carry the negotiated capabilities that are
relevant to the operation in their `ucp` envelope.
"""

from __future__ import annotations

import ipaddress
import json
import re
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlparse

import httpx

from . import schemas

VERSION = "2026-04-08"
SPEC = f"https://ucp.dev/{VERSION}/specification"
SCHEMA = f"https://ucp.dev/{VERSION}/schemas"
SERVICE = "dev.ucp.shopping"

CHECKOUT = "dev.ucp.shopping.checkout"
FULFILLMENT = "dev.ucp.shopping.fulfillment"
SEARCH = "dev.ucp.shopping.catalog.search"
LOOKUP = "dev.ucp.shopping.catalog.lookup"

CAPABILITIES: dict[str, dict] = {
    CHECKOUT: {"spec": f"{SPEC}/checkout", "schema": f"{SCHEMA}/shopping/checkout.json"},
    FULFILLMENT: {"spec": f"{SPEC}/fulfillment", "schema": f"{SCHEMA}/shopping/fulfillment.json",
                  "extends": CHECKOUT},
    SEARCH: {"spec": f"{SPEC}/catalog/search", "schema": f"{SCHEMA}/shopping/catalog_search.json"},
    LOOKUP: {"spec": f"{SPEC}/catalog/lookup", "schema": f"{SCHEMA}/shopping/catalog_lookup.json"},
}

# A test-only handler that takes opaque tokens: "success_token" pays, "fail_token" is declined.
# It is the one the UCP reference sample and conformance suite use; it never sees card numbers.
PAYMENT_HANDLER_NAME = "dev.mock.payment_handler"
PAYMENT_HANDLER_ID = "mock_payment_handler"
PAYMENT_HANDLER = {
    "id": PAYMENT_HANDLER_ID,
    "version": VERSION,
    "spec": f"https://ucp.dev/{VERSION}/schemas/mock_payment_handler/spec",
    "available_instruments": [{"type": "card"}],
    "config": {"test_only": True, "tokens": {"success_token": "approved", "fail_token": "declined"}},
}

# Which root capability each operation belongs to (overview: Response Capability Selection).
OPERATION_ROOT = {
    "create_checkout": CHECKOUT, "get_checkout": CHECKOUT, "update_checkout": CHECKOUT,
    "complete_checkout": CHECKOUT, "cancel_checkout": CHECKOUT,
    "search_catalog": SEARCH, "lookup_catalog": LOOKUP, "get_product": LOOKUP,
}


def business_profile(rest_endpoint: str, mcp_endpoint: str) -> dict:
    caps = {name: [{"version": VERSION, **meta}] for name, meta in CAPABILITIES.items()}
    service = {"version": VERSION, "spec": f"{SPEC}/overview"}
    return {
        "ucp": {
            "version": VERSION,
            "services": {SERVICE: [
                {**service, "transport": "rest", "endpoint": rest_endpoint,
                 "schema": f"https://ucp.dev/{VERSION}/services/shopping/rest.openapi.json"},
                {**service, "transport": "mcp", "endpoint": mcp_endpoint,
                 "schema": f"https://ucp.dev/{VERSION}/services/shopping/mcp.openrpc.json"},
            ]},
            "capabilities": caps,
            "payment_handlers": {PAYMENT_HANDLER_NAME: [PAYMENT_HANDLER]},
        }
    }


# ---------------------------------------------------------------------------------- errors
class ProtocolError(Exception):
    """A transport-level failure (overview: Error Codes). REST status and MCP code both given."""

    def __init__(self, http_status: int, code: str, content: str, mcp_code: int = -32000,
                 continue_url: str | None = None):
        super().__init__(content)
        self.http_status, self.code, self.content = http_status, code, content
        self.mcp_code, self.continue_url = mcp_code, continue_url

    def body(self) -> dict:
        b = {"code": self.code, "content": self.content}
        if self.continue_url:
            b["continue_url"] = self.continue_url
        return b


def message(type_: str, code: str, content: str, path: str | None = None,
            severity: str | None = None) -> dict:
    m = {"type": type_, "code": code, "content": content}
    if path:
        m["path"] = path
    if type_ == "error":
        m["severity"] = severity or "recoverable"
    return m


def error_response(messages: list[dict], continue_url: str | None = None) -> dict:
    """The resourceless Error Response: nothing was created, here is why."""
    body = {"ucp": {"version": VERSION, "status": "error"}, "messages": messages}
    if continue_url:
        body["continue_url"] = continue_url
    return body


# ---------------------------------------------------------------------------------- negotiation
_PROFILE_PARAM = re.compile(r'(?:^|[;,\s])profile\s*=\s*"([^"]*)"')


def parse_ucp_agent(header: str | None) -> str | None:
    """`UCP-Agent: profile="https://…"` (an RFC 8941 dictionary) -> the profile URL."""
    if not header:
        return None
    m = _PROFILE_PARAM.search(header)
    return m.group(1) if m else None


@dataclass
class Negotiated:
    profile_url: str
    capabilities: dict[str, str] = field(default_factory=dict)  # name -> version
    webhooks: dict[str, str] = field(default_factory=dict)

    def has(self, name: str) -> bool:
        return name in self.capabilities

    def envelope(self, operation: str) -> dict:
        root = OPERATION_ROOT[operation]
        caps = {}
        for name, version in self.capabilities.items():
            ext = CAPABILITIES[name].get("extends")
            if name == root or ext == root or (isinstance(ext, list) and root in ext):
                caps[name] = [{"version": version}]
        env = {"version": VERSION, "status": "success", "capabilities": caps}
        if root == CHECKOUT:
            env["payment_handlers"] = {PAYMENT_HANDLER_NAME: [PAYMENT_HANDLER]}
        return env


def intersect(platform_caps: dict) -> dict[str, str]:
    """The spec's intersection algorithm: shared names, highest shared version, prune orphans."""
    out: dict[str, str] = {}
    for name in CAPABILITIES:
        theirs = platform_caps.get(name) or []
        versions = {c.get("version") for c in theirs if isinstance(c, dict)}
        if VERSION in versions:
            out[name] = VERSION
    changed = True
    while changed:
        changed = False
        for name in list(out):
            ext = CAPABILITIES[name].get("extends")
            parents = [ext] if isinstance(ext, str) else (ext or [])
            if parents and not any(p in out for p in parents):
                del out[name]
                changed = True
    return out


class ProfileResolver:
    """Fetches, validates and caches platform profiles.

    Fetching a URL the caller chose is a server-side request: only https is allowed, except plain
    http to a loopback address when `allow_loopback_http` (local development and tests), and
    responses are size-limited and never redirected.
    """

    MAX_BYTES = 512 * 1024

    def __init__(self, allow_loopback_http: bool = True, timeout: float = 5.0, default_ttl: int = 300,
                 continue_url: str | None = None):
        self.allow_loopback_http, self.timeout, self.default_ttl = allow_loopback_http, timeout, default_ttl
        self.continue_url = continue_url
        self._cache: dict[str, tuple[float, dict]] = {}
        self._lock = threading.Lock()
        self.preloaded: dict[str, dict] = {}  # url -> profile, for tests and offline demos

    def _check_url(self, url: str) -> None:
        try:
            u = urlparse(url)
        except ValueError:
            u = None
        if not u or not u.netloc or u.scheme not in ("https", "http"):
            raise ProtocolError(400, "invalid_profile_url", f"Agent profile URL is not usable: {url!r}",
                                -32001, self.continue_url)
        if u.scheme == "http":
            host = (u.hostname or "").strip("[]")
            try:
                loopback = host == "localhost" or ipaddress.ip_address(host).is_loopback
            except ValueError:
                loopback = False
            if not (self.allow_loopback_http and loopback):
                raise ProtocolError(400, "invalid_profile_url",
                                    "Agent profile URL must use https", -32001, self.continue_url)

    def fetch(self, url: str) -> dict:
        if url in self.preloaded:
            return self.preloaded[url]
        with self._lock:
            hit = self._cache.get(url)
            if hit and hit[0] > time.monotonic():
                return hit[1]
        self._check_url(url)
        try:
            with httpx.Client(timeout=self.timeout, follow_redirects=False) as http:
                with http.stream("GET", url, headers={"Accept": "application/json"}) as r:
                    if r.status_code != 200:
                        raise ProtocolError(424, "profile_unreachable",
                                            f"Agent profile fetch returned HTTP {r.status_code}", -32001,
                                            self.continue_url)
                    raw = b""
                    for chunk in r.iter_bytes():
                        raw += chunk
                        if len(raw) > self.MAX_BYTES:
                            raise ProtocolError(422, "profile_malformed", "Agent profile is too large",
                                                -32001, self.continue_url)
                    ttl = _max_age(r.headers.get("cache-control"), self.default_ttl)
        except httpx.HTTPError as e:
            raise ProtocolError(424, "profile_unreachable", f"Unable to fetch agent profile: {type(e).__name__}",
                                -32001, self.continue_url) from None
        try:
            profile = json.loads(raw)
        except ValueError:
            raise ProtocolError(422, "profile_malformed", "Agent profile is not JSON", -32001,
                                self.continue_url) from None
        self.validate(profile)
        with self._lock:
            self._cache[url] = (time.monotonic() + ttl, profile)
        return profile

    def validate(self, profile: dict) -> None:
        ucp = profile.get("ucp") if isinstance(profile, dict) else None
        if not isinstance(ucp, dict) or not isinstance(ucp.get("capabilities", {}), dict):
            raise ProtocolError(422, "profile_malformed", "Agent profile has no ucp object", -32001,
                                self.continue_url)
        problems = schemas.check("platform_profile", ucp)
        if problems:
            raise ProtocolError(422, "profile_malformed",
                                f"Agent profile does not match the UCP schema at {problems[0]['path']}: "
                                f"{problems[0]['message']}", -32001, self.continue_url)
        if ucp.get("version") != VERSION:
            raise ProtocolError(422, "version_unsupported",
                                f"Protocol version {ucp.get('version')} is not supported. This business "
                                f"supports version {VERSION}.", -32001, self.continue_url)

    def negotiate(self, url: str | None) -> Negotiated:
        if not url:
            raise ProtocolError(400, "invalid_profile_url",
                                "Requests must name the agent profile (UCP-Agent header, or meta.ucp-agent "
                                "on MCP)", -32001, self.continue_url)
        profile = self.fetch(url)
        caps = profile["ucp"].get("capabilities") or {}
        hooks = {}
        return Negotiated(url, intersect(caps), hooks)


def _max_age(cache_control: str | None, default: int) -> int:
    m = re.search(r"max-age=(\d+)", cache_control or "")
    return min(int(m.group(1)), 3600) if m else default
