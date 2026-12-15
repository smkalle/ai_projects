"""The shop's trust gate: it sells only from a catalog table the control plane says is trusted.

The rule is the platform's (Chapter 8): an asset is trusted when it has an owner, a glossary
term and passing tests, and so does everything upstream of it. The shop asks about one asset,
`mart.shop_catalog`, from one of two places:

* `manifest`: the OpenMetadata-shaped manifest the pipeline writes (data/ecommerce/catalog.json),
  loaded into an in-memory semantic graph. Works offline; the demo and the tests use it. (The
  shop never opens graph.duckdb: a second process holding it would block the pipeline's rebuild.)
* `openmetadata`: a live OpenMetadata server (OPENMETADATA_HOST_PORT, OPENMETADATA_JWT_TOKEN).
  Pulls the catalog, test results and lineage over the REST API, then applies the same rule.

The answer is cached for `ttl` seconds. If the check itself fails (manifest missing,
server down), the shop keeps the last answer and says it is stale; with no answer at all it
fails closed, because selling from an unknown catalog is what the gate exists to prevent.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from ..semantic_graph import SemanticGraph, catalog_to_rows

CATALOG_MODEL = "mart.shop_catalog"
CATALOG_FQN = "adp_duckdb.ecommerce." + CATALOG_MODEL


@dataclass
class TrustStatus:
    fqn: str
    trusted: bool
    source: str
    reasons: list[str] = field(default_factory=list)
    untrusted_upstream: list[str] = field(default_factory=list)
    upstream: list[str] = field(default_factory=list)
    checked_at: str = ""
    stale: bool = False
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    def explain(self) -> str:
        if self.trusted:
            return f"{self.fqn} is trusted (owner, glossary term and passing tests, upstream too)."
        parts = list(self.reasons)
        if self.untrusted_upstream:
            parts.append("untrusted upstream: " + ", ".join(self.untrusted_upstream))
        if self.error:
            parts.append(self.error)
        return f"{self.fqn} is not trusted: " + ("; ".join(parts) or "unknown")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class TrustGate:
    def __init__(self, source: str = "manifest", manifest_path: Path | str | None = None,
                 fqn: str = CATALOG_FQN, ttl: float = 30.0):
        if source not in ("manifest", "openmetadata", "off"):
            raise ValueError(f"unknown trust source {source!r}")
        self.source, self.manifest_path, self.fqn, self.ttl = source, manifest_path, fqn, ttl
        self._last: TrustStatus | None = None
        self._at = 0.0
        self._mtime: float | None = None
        self._lock = threading.Lock()

    def status(self, force: bool = False) -> TrustStatus:
        with self._lock:
            mtime = self._manifest_mtime()
            fresh = time.monotonic() - self._at < self.ttl and mtime == self._mtime  # a new build re-checks at once
            if not force and self._last is not None and fresh:
                return self._last
            self._mtime = mtime
            try:
                st = self._check()
            except Exception as e:  # noqa: BLE001 - any failure to check means "unknown"
                msg = f"trust check failed: {type(e).__name__}: {str(e).splitlines()[0][:200]}"
                if self._last is not None:
                    st = TrustStatus(**{**self._last.to_dict(), "stale": True, "error": msg})
                else:
                    st = TrustStatus(self.fqn, False, self.source, error=msg, checked_at=_now())
            self._last, self._at = st, time.monotonic()
            return st

    def _manifest_mtime(self) -> float | None:
        if self.source != "manifest" or not self.manifest_path:
            return None
        try:
            return Path(self.manifest_path).stat().st_mtime
        except OSError:
            return None

    def _check(self) -> TrustStatus:
        if self.source == "off":
            return TrustStatus(self.fqn, True, "off", reasons=["trust gate disabled"], checked_at=_now())
        if self.source == "manifest":
            if not self.manifest_path or not Path(self.manifest_path).exists():
                raise FileNotFoundError(f"no manifest at {self.manifest_path}; run the pipeline first")
            return self._from_graph(_graph_of(json.loads(Path(self.manifest_path).read_text())), "manifest")
        from ..semantic_graph.openmetadata import OpenMetadata

        om = OpenMetadata()
        try:
            catalog = om.fetch_catalog()
        finally:
            om.close()
        return self._from_graph(_graph_of(catalog), "openmetadata")

    def _from_graph(self, g: SemanticGraph, source: str) -> TrustStatus:
        if g.node(self.fqn) is None:
            return TrustStatus(self.fqn, False, source, reasons=["not in the catalog"], checked_at=_now())
        t = g.trust(self.fqn)
        upstream = [f for f, _ in g.upstream(self.fqn)]
        return TrustStatus(self.fqn, t.trusted, source, t.reasons, t.untrusted_upstream, upstream, _now())


def _graph_of(catalog: dict) -> SemanticGraph:
    g = SemanticGraph(":memory:")
    g.load(catalog_to_rows(catalog))
    return g
