"""A deliberately simple, independent implementation of the semantic-graph answers.

Plain dicts and BFS over the raw catalog rows, sharing no query code with the store, so the
tests can check any store implementation (and any optimisation of it) against the same oracle.
"""

from __future__ import annotations

from collections import defaultdict, deque

from adp.semantic_graph.ingest import GraphRows


class Reference:
    def __init__(self, rows: GraphRows):
        self.kind = {}
        self.status = {}
        for fqn, kind, _name, _desc, status in rows.nodes:
            self.kind.setdefault(fqn, kind)
            self.status.setdefault(fqn, status)
        self.out = defaultdict(lambda: defaultdict(set))
        self.inn = defaultdict(lambda: defaultdict(set))
        for src, dst, kind in set(rows.edges):
            self.out[src][kind].add(dst)
            self.inn[dst][kind].add(src)

    def _bfs(self, start: str, adj, max_depth: int) -> dict[str, int]:
        dist: dict[str, int] = {}
        frontier = deque([(start, 0)])
        seen = {start}
        while frontier:
            node, d = frontier.popleft()
            if d == max_depth:
                continue
            for nxt in adj[node]["feeds"]:
                if nxt not in dist:
                    dist[nxt] = d + 1
                if nxt not in seen:
                    seen.add(nxt)
                    frontier.append((nxt, d + 1))
        return dist

    def downstream(self, fqn: str, max_depth: int = 25) -> list[tuple[str, int]]:
        return sorted(self._bfs(fqn, self.out, max_depth).items(), key=lambda x: (x[1], x[0]))

    def upstream(self, fqn: str, max_depth: int = 25) -> list[tuple[str, int]]:
        return sorted(self._bfs(fqn, self.inn, max_depth).items(), key=lambda x: (x[1], x[0]))

    def local_checks(self, fqn: str) -> list[str]:
        reasons = []
        if not self.out[fqn]["owned_by"]:
            reasons.append("no owner")
        cols = self.out[fqn]["has_column"]
        if not self.out[fqn]["tagged"] and not any(self.out[c]["tagged"] for c in cols):
            reasons.append("no glossary term")
        # A test edge whose test-case node is missing is ignored, as the store's join does.
        statuses = [self.status[t] for t in self.out[fqn]["tested_by"] if t in self.kind]
        if not statuses:
            reasons.append("no quality tests")
        elif any(s != "Success" for s in statuses):
            reasons.append(f"{sum(s != 'Success' for s in statuses)} of {len(statuses)} tests not passing")
        return reasons

    def trust(self, fqn: str) -> dict:
        reasons = self.local_checks(fqn)
        bad_up = sorted(u for u, _ in self.upstream(fqn) if self.local_checks(u))
        return {"fqn": fqn, "trusted": not reasons and not bad_up, "reasons": reasons,
                "untrusted_upstream": bad_up}

    def data_assets(self) -> list[str]:
        return sorted(f for f, k in self.kind.items() if k in ("table", "dashboard"))

    def assets_for_term(self, term: str, include_related: bool = True) -> list[dict]:
        terms = {term}
        if include_related:
            terms |= self.out[term]["related"] | self.inn[term]["related"]
        result = set()
        for t in terms:
            for tagged in self.inn[t]["tagged"]:
                if self.kind.get(tagged) is None:
                    continue  # edge to an asset outside the graph: the store's join drops it too
                owners = self.inn[tagged]["has_column"]
                for asset in (owners or {tagged}):
                    result.add((asset, t))
        return [{"fqn": a, "via_term": t} for a, t in sorted(result)]
