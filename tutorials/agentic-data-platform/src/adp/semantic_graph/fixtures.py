"""Synthetic OpenMetadata-shaped catalogs for offline runs, tests and benchmarks.

The shape follows a typical warehouse: raw -> staging -> intermediate -> marts -> dashboards,
each asset reading from one to four assets in earlier layers (mostly the previous layer,
sometimes skipping one). Governance coverage is partial, as in real catalogs: most tables have
owners, fewer have glossary terms or tests, and a few tests fail.
"""

from __future__ import annotations

import random
import uuid

LAYERS = [("raw", 0.30), ("stg", 0.30), ("int", 0.20), ("mart", 0.15), ("dash", 0.05)]


def synthetic_catalog(n_assets: int = 1000, seed: int = 7, *, n_terms: int | None = None,
                      skip_layer_rate: float = 0.2) -> dict:
    rng = random.Random(seed)
    uid = lambda: str(uuid.UUID(int=rng.getrandbits(128)))  # noqa: E731  deterministic ids
    n_terms = n_terms or max(20, n_assets // 50)
    domains = [f"domain_{i}" for i in range(12)]
    owners = [f"team_{i}" for i in range(max(5, n_assets // 200))]

    terms = [{"id": uid(), "name": f"Term{i}", "fullyQualifiedName": f"Business.Term{i}",
              "description": f"Definition of term {i}", "relatedTerms": []} for i in range(n_terms)]
    for t in terms:
        for other in rng.sample(terms, k=rng.randint(0, 2)):
            if other is not t:
                t["relatedTerms"].append({"fullyQualifiedName": other["fullyQualifiedName"]})

    def term_tags(p: float, k: int = 2) -> list[dict]:
        if rng.random() >= p:
            return []
        return [{"tagFQN": t["fullyQualifiedName"], "source": "Glossary"}
                for t in rng.sample(terms, k=rng.randint(1, k))]

    layers: list[list[dict]] = []
    tables, dashboards, lineage, tests = [], [], [], []
    counter = 0
    for layer, share in LAYERS:
        members = []
        for _ in range(max(1, int(n_assets * share))):
            counter += 1
            name = f"{layer}_{counter}"
            owner = rng.choice(owners)
            asset = {
                "id": uid(), "name": name,
                "owners": ([{"type": "team", "name": owner, "fullyQualifiedName": owner}]
                           if rng.random() < 0.85 else []),
                "domains": [{"fullyQualifiedName": rng.choice(domains), "name": "d"}],
                "tags": term_tags(0.45),
            }
            if layer == "dash":
                asset["fullyQualifiedName"] = f"reports.{name}"
                dashboards.append(asset)
            else:
                fqn = f"warehouse.analytics.{layer}.{name}"
                asset["fullyQualifiedName"] = fqn
                asset["columns"] = [
                    {"name": f"c{j}", "fullyQualifiedName": f"{fqn}.c{j}", "tags": term_tags(0.08, 1)}
                    for j in range(rng.randint(5, 20))]
                tables.append(asset)
                if rng.random() < 0.6:
                    for k in range(rng.randint(1, 3)):
                        on_column = rng.random() < 0.5
                        link = (f"<#E::table::{fqn}::columns::{rng.choice(asset['columns'])['name']}>"
                                if on_column else f"<#E::table::{fqn}>")
                        tests.append({
                            "id": uid(), "name": f"{name}_test_{k}",
                            "fullyQualifiedName": f"{fqn}.test_{k}", "entityLink": link,
                            "testCaseResult": {"testCaseStatus":
                                               "Failed" if rng.random() < 0.03 else "Success"}})
            # Lineage from earlier layers.
            if layers:
                for _ in range(rng.randint(1, 4)):
                    source_layer = (rng.choice(layers) if rng.random() < skip_layer_rate and len(layers) > 1
                                    else layers[-1])
                    src = rng.choice(source_layer)
                    edge = {"fromEntity": src["id"], "toEntity": asset["id"], "lineageDetails": {}}
                    if "columns" in src and "columns" in asset:
                        edge["lineageDetails"]["columnsLineage"] = [
                            {"fromColumns": [rng.choice(src["columns"])["fullyQualifiedName"]],
                             "toColumn": col["fullyQualifiedName"]}
                            for col in asset["columns"] if rng.random() < 0.5]
                    lineage.append(edge)
            members.append(asset)
        layers.append(members)

    return {"tables": tables, "dashboards": dashboards, "glossaryTerms": terms,
            "testCases": tests, "lineage": lineage}


def tiny_catalog() -> dict:
    """A hand-written catalog whose answers can be checked by eye. Used by the tests.

        raw.orders ─┐
                    ├─> stg.orders ─> mart.revenue ─> reports.revenue
        raw.fx ─────┘                     ^
        raw.refunds ──────────────────────┘   (skips a layer)
    """
    def table(i, fqn, owner=True, tags=(), cols=("id", "amount"), col_tags=None):
        col_tags = col_tags or {}
        return {"id": i, "name": fqn.rsplit(".", 1)[-1], "fullyQualifiedName": fqn,
                "owners": [{"name": "data", "fullyQualifiedName": "data"}] if owner else [],
                "domains": [{"fullyQualifiedName": "Sales", "name": "Sales"}],
                "tags": [{"tagFQN": t, "source": "Glossary"} for t in tags],
                "columns": [{"name": c, "fullyQualifiedName": f"{fqn}.{c}",
                             "tags": [{"tagFQN": t, "source": "Glossary"} for t in col_tags.get(c, ())]}
                            for c in cols]}

    tables = [
        table("t1", "raw.orders", tags=("Business.Order",)),
        table("t2", "raw.fx", owner=False, tags=("Business.Currency",)),
        table("t3", "raw.refunds", col_tags={"amount": ("Business.Revenue",)}),
        table("t4", "stg.orders", tags=("Business.Order",)),
        table("t5", "mart.revenue", tags=("Business.Revenue", "PII.None")),
    ]
    tables[4]["tags"][1]["source"] = "Classification"  # not a glossary term
    dashboards = [{"id": "d1", "name": "revenue", "fullyQualifiedName": "reports.revenue",
                   "owners": [{"name": "bi", "fullyQualifiedName": "bi"}],
                   "tags": [{"tagFQN": "Business.Revenue", "source": "Glossary"}]}]
    terms = [
        {"name": "Order", "fullyQualifiedName": "Business.Order"},
        {"name": "Currency", "fullyQualifiedName": "Business.Currency"},
        {"name": "Revenue", "fullyQualifiedName": "Business.Revenue",
         "relatedTerms": [{"fullyQualifiedName": "Business.Order"}]},
    ]
    tests = [
        {"name": "t", "fullyQualifiedName": f"{fqn}.rows", "entityLink": f"<#E::table::{fqn}>",
         "testCaseResult": {"testCaseStatus": "Success"}}
        for fqn in ("raw.orders", "raw.fx", "stg.orders", "mart.revenue", "reports.revenue")
    ] + [
        {"name": "t", "fullyQualifiedName": "raw.refunds.amount.not_null",
         "entityLink": "<#E::table::raw.refunds::columns::amount>",
         "testCaseResult": {"testCaseStatus": "Failed"}},
    ]
    lineage = [
        {"fromEntity": "t1", "toEntity": "t4", "lineageDetails": {"columnsLineage": [
            {"fromColumns": ["raw.orders.amount"], "toColumn": "stg.orders.amount"}]}},
        {"fromEntity": "t2", "toEntity": "t4"},
        {"fromEntity": "t4", "toEntity": "t5", "lineageDetails": {"columnsLineage": [
            {"fromColumns": ["stg.orders.amount"], "toColumn": "mart.revenue.amount"}]}},
        {"fromEntity": "t3", "toEntity": "t5"},
        {"fromEntity": "t5", "toEntity": "d1"},
    ]
    return {"tables": tables, "dashboards": dashboards, "glossaryTerms": terms,
            "testCases": tests, "lineage": lineage}
