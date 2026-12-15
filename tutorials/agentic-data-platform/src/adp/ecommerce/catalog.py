"""Describe the built warehouse as an OpenMetadata-shaped catalog (the "manifest").

The manifest has the same shape as `adp.semantic_graph.openmetadata.fetch_catalog()` returns
from a live server, so it serves two purposes:

- offline, it feeds the semantic graph directly (`adp-ecommerce graph`), no server needed;
- online, `openmetadata_publish` sends the same entities to OpenMetadata.

Entity ids are UUIDv5 of the fully qualified name, so they are stable across runs.
"""

from __future__ import annotations

import uuid

import duckdb

from adp.ontology import load as load_ontology

from .models import DOMAINS, GLOSSARY, MODELS, REPORTS, TEAMS, TERMS, Model
from .warehouse import latest_results

SERVICE = "adp_duckdb"
DATABASE = "ecommerce"
DASHBOARD_SERVICE = "adp_reports"

# OpenMetadata column dataType values for the DuckDB types the models produce.
_TYPES = {"VARCHAR": "VARCHAR", "INTEGER": "INT", "BIGINT": "BIGINT", "HUGEINT": "NUMBER",
          "DOUBLE": "DOUBLE", "FLOAT": "FLOAT", "BOOLEAN": "BOOLEAN", "DATE": "DATE",
          "TIMESTAMP": "TIMESTAMP", "TINYINT": "TINYINT", "SMALLINT": "SMALLINT"}


def table_fqn(model_name: str) -> str:
    return f"{SERVICE}.{DATABASE}.{model_name}"


def dashboard_fqn(report_name: str) -> str:
    return f"{DASHBOARD_SERVICE}.{report_name}"


def term_name(term: str) -> str:
    """Glossary term names are slugs, so their FQNs never need quoting."""
    return term.lower().replace(" ", "-")


def term_fqn(term: str) -> str:
    return f"{GLOSSARY}.{term_name(term)}"


def entity_id(fqn: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"adp:{fqn}"))


def om_type(duckdb_type: str) -> dict:
    t = duckdb_type.upper()
    if t.endswith("[]"):
        return {"dataType": "ARRAY", "arrayDataType": _TYPES.get(t[:-2], "UNKNOWN"),
                "dataTypeDisplay": duckdb_type.lower()}
    if t.startswith("DECIMAL"):
        return {"dataType": "DECIMAL", "dataTypeDisplay": duckdb_type.lower()}
    if t.startswith("TIMESTAMP"):
        return {"dataType": "TIMESTAMP", "dataTypeDisplay": duckdb_type.lower()}
    out = {"dataType": _TYPES.get(t, "UNKNOWN"), "dataTypeDisplay": duckdb_type.lower()}
    if out["dataType"] == "VARCHAR":
        out["dataLength"] = 65535  # OpenMetadata requires a length for VARCHAR
    return out


def _tag(term: str) -> dict:
    return {"tagFQN": term_fqn(term), "source": "Glossary", "labelType": "Manual", "state": "Confirmed"}


def _owner(team: str) -> dict:
    return {"id": entity_id(f"team:{team}"), "type": "team", "name": team, "fullyQualifiedName": team}


def _domain(name: str) -> dict:
    return {"id": entity_id(f"domain:{name}"), "type": "domain", "name": name, "fullyQualifiedName": name}


def _columns(con: duckdb.DuckDBPyConnection, m: Model) -> list[dict]:
    schema, table = m.name.split(".")
    rows = con.execute(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_schema = ? AND table_name = ? ORDER BY ordinal_position", [schema, table]).fetchall()
    fqn = table_fqn(m.name)
    cols = []
    for name, dtype in rows:
        desc, terms = m.columns.get(name, (None, ()))
        cols.append({"name": name, "fullyQualifiedName": f"{fqn}.{name}", "description": desc,
                     **om_type(dtype), "tags": [_tag(t) for t in terms]})
    return cols


def _test_definition(kind: str, columns: str) -> str:
    multi = "," in columns
    return {"not_null": "columnValuesToBeNotNull",
            "unique": "tableCustomSQLQuery" if multi else "columnValuesToBeUnique",
            "accepted_values": "columnValuesToBeInSet",
            "row_count_between": "tableRowCountToBeBetween",
            "custom": "tableCustomSQLQuery"}[kind]


def build_manifest(con: duckdb.DuckDBPyConnection) -> dict:
    """The catalog for the warehouse `con` points at, with the latest test results."""
    tables, dashboards, lineage, test_cases = [], [], [], []
    by_name = {m.name: m for m in MODELS}

    for m in MODELS:
        fqn = table_fqn(m.name)
        tables.append({
            "id": entity_id(fqn), "name": m.name.split(".")[1], "fullyQualifiedName": fqn,
            "databaseSchema": f"{SERVICE}.{DATABASE}.{m.schema}",
            "description": m.description, "tableType": "Regular",
            "columns": _columns(con, m), "owners": [_owner(m.owner)], "domains": [_domain(m.domain)],
            "tags": [_tag(t) for t in m.terms], "sourceDataset": m.source,
        })
        for dep in m.depends_on:
            cols = [{"fromColumns": [table_fqn(c) for c in ups], "toColumn": f"{fqn}.{col}"}
                    for col, ups in m.column_lineage.items()
                    if any(u.rsplit(".", 1)[0] == dep for u in ups)]
            for cl in cols:  # only the upstream columns that belong to this edge's source
                cl["fromColumns"] = [c for c in cl["fromColumns"] if c.startswith(table_fqn(dep) + ".")]
            lineage.append({"fromEntity": entity_id(table_fqn(dep)), "toEntity": entity_id(fqn),
                            "lineageDetails": {"columnsLineage": cols, "source": "QueryLineage"}})

    for r in REPORTS:
        fqn = dashboard_fqn(r.name)
        dashboards.append({
            "id": entity_id(fqn), "name": r.name, "displayName": r.title, "fullyQualifiedName": fqn,
            "description": r.description, "owners": [_owner(r.owner)], "domains": [_domain(r.domain)],
            "tags": [_tag(t) for t in r.terms], "sourceUrl": f"reports/{r.name}.html",
        })
        for src in r.reads:
            lineage.append({"fromEntity": entity_id(table_fqn(src)), "toEntity": entity_id(fqn),
                            "lineageDetails": {"columnsLineage": [], "source": "Manual"}})

    for res in latest_results(con):
        m = by_name[res.model]
        fqn = table_fqn(m.name)
        single_col = res.columns and "," not in res.columns
        link = f"<#E::table::{fqn}::columns::{res.columns}>" if single_col else f"<#E::table::{fqn}>"
        tc_fqn = f"{fqn}.{res.columns}.{res.test}" if single_col else f"{fqn}.{res.test}"
        test = next(t for t in m.tests if t.name == res.test)
        test_cases.append({
            "id": entity_id(tc_fqn), "name": res.test, "fullyQualifiedName": tc_fqn,
            "entityLink": link, "testDefinition": _test_definition(res.kind, res.columns),
            "description": test.description or None,
            "sql": test.failing_sql(m.name),
            "parameterValues": _parameters(test, m),
            "testCaseResult": {"testCaseStatus": res.status, "result": res.message,
                               "timestamp": int(res.ran_at.timestamp() * 1000)},
        })

    test_cases += _report_tests(con)

    onto = load_ontology()
    by_label = {t.label: t for t in onto.glossary()}
    glossary_terms = [{
        "id": entity_id(term_fqn(t)), "name": term_name(t), "displayName": t,
        "fullyQualifiedName": term_fqn(t), "description": desc, "glossary": GLOSSARY,
        "relatedTerms": [{"fullyQualifiedName": term_fqn(r), "type": "glossaryTerm"} for r in related],
        # OpenMetadata 2.x glossary terms carry the concept's IRI and its SKOS mappings
        "iri": by_label[t].iri,
        "conceptMappings": [{"conceptIri": iri, "mappingType": kind, "source": "ecommerce.ttl"}
                            for kind, iri in by_label[t].mappings],
    } for t, (desc, related) in TERMS.items()]

    return {"tables": tables, "dashboards": dashboards, "glossaryTerms": glossary_terms,
            "testCases": test_cases, "lineage": lineage, "ontology": ontology_section(onto),
            "teams": [{"name": k, "description": v} for k, v in TEAMS.items()],
            "domains": [{"name": k, "description": v} for k, v in DOMAINS.items()],
            "glossary": {"name": GLOSSARY, "description": "Business terms for the open ecommerce demo."}}


def ontology_section(onto=None) -> dict:
    """The ontology as the semantic graph reads it: classes and properties with their parents,
    glossary term and schema.org type; and what each table's rows are (bindings) or are about."""
    onto = onto or load_ontology()

    def concept(iri: str, kind: str) -> dict:
        term = next((t for t in onto.glossary() if t.iri == iri), None)
        return {"iri": iri, "name": onto.curie(iri), "label": onto.label(iri), "kind": kind,
                "description": onto.definition(iri), "parents": onto.parents(iri),
                "term": term_fqn(term.label) if term else None,
                "schemaType": onto.schema_type(iri) if kind == "class" else None}

    concepts = [concept(c, "class") for c in onto.classes()]
    concepts += [concept(p, "property") for p in onto.properties()]
    seen = {c["iri"] for c in concepts}
    concepts += [concept(t.iri, "concept") for t in onto.glossary() if t.iri not in seen]
    bindings, about = [], []
    for m in MODELS:
        if m.binding:
            b = m.binding
            bindings.append({
                "table": table_fqn(m.name), "class": onto.iri(b.cls), "key": list(b.key),
                "types": [{"when": cond, "class": onto.iri(c)} for cond, c in b.types],
                "columns": {c: onto.iri(p) for c, p in b.props.items()},
                "links": {c: {"property": onto.iri(lk.prop), "target": onto.iri(lk.target), "when": lk.when}
                          for c, lk in b.links.items()},
            })
        if m.about:
            about.append({"table": table_fqn(m.name), "concepts": [onto.iri(c) for c in m.about]})
    return {"iri": onto.iri("eco:").rstrip("#"), "concepts": concepts, "bindings": bindings, "about": about}


def _parameters(test, m: Model) -> list[dict]:
    if test.kind == "accepted_values":
        import json
        return [{"name": "allowedValues", "value": json.dumps(list(test.values))}]
    if test.kind == "row_count_between":
        out = [{"name": "minValue", "value": str(test.min_rows or 0)}]
        if test.max_rows is not None:
            out.append({"name": "maxValue", "value": str(test.max_rows)})
        return out
    if test.kind == "custom" or (test.kind == "unique" and len(test.columns) > 1):
        # tableCustomSQLQuery fails when the query returns rows: return the failing rows.
        sql = (test.sql.format(table=m.name) if test.kind == "custom" else
               f"SELECT {', '.join(test.columns)} FROM {m.name} GROUP BY ALL HAVING count(*) > 1")
        return [{"name": "sqlExpression", "value": sql}, {"name": "strategy", "value": "ROWS"}]
    return []


def _report_tests(con: duckdb.DuckDBPyConnection) -> list[dict]:
    """Each report's own check: were its inputs trusted when it was rendered?

    OpenMetadata's test cases attach to tables, so the publisher keeps these local (the
    semantic graph reads them from this manifest) and records the outcome in the report's
    description instead.
    """
    exists = con.execute("SELECT count(*) FROM information_schema.tables "
                         "WHERE table_schema = 'meta' AND table_name = 'report_runs'").fetchone()[0]
    if not exists:
        return []
    out = []
    for name, status, trusted, problems, rendered_at in con.execute(
            "SELECT report, status, inputs_trusted, problems, rendered_at FROM meta.report_runs ORDER BY report"
    ).fetchall():
        fqn = dashboard_fqn(name)
        tc = f"{fqn}.inputs_trusted"
        out.append({
            "id": entity_id(tc), "name": "inputs_trusted", "fullyQualifiedName": tc,
            "entityLink": f"<#E::dashboard::{fqn}>", "testDefinition": "reportInputsTrusted",
            "description": "Every table the report reads passed the trust rule when it was rendered.",
            "parameterValues": [],
            "testCaseResult": {"testCaseStatus": "Success" if trusted else "Failed",
                               "result": f"{status}; untrusted inputs: {problems}" if not trusted else status,
                               "timestamp": int(rendered_at.timestamp() * 1000)},
        })
    return out
