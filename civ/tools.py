"""The agent's tools. Each returns JSON-serializable data plus what the UI needs to cite it."""
from datetime import date
from typing import List, Optional

import psycopg

from . import config, cube
from .embed import embed_query, to_pgvector

MAX_ROWS = 200

# Source table -> sync dataset, for the data-as-of date shown with every number.
TABLE_DATASETS = {
    "src_311": "311",
    "src_oath_hearings": "oath_hearings",
    "src_dob_now_permits": "dob_now_permits",
    "src_dob_bis_permits": "dob_bis_permits",
    "src_hpd_registrations": "hpd_registrations",
    "src_hpd_registration_contacts": "hpd_registration_contacts",
    "src_hpd_violations": "hpd_violations",
    "src_pluto": "pluto",
    "src_census_tract_pop": "census_acs5",  # also census_dec2020; both share one table
    "src_tract_cdta": "tract_cdta",
}

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "query_metrics",
            "description": (
                "Query verified metrics from the semantic layer for Queens: 311 heat complaints "
                "(heat_complaints), 311 DSNY sanitation complaints (sanitation_complaints), 311 DOB "
                "construction and sidewalk-shed complaints (dob_complaints), HPD violations "
                "(hpd_violations), DSNY summonses heard at OATH incl. composting/organics "
                "(dsny_summonses), sidewalk sheds rebuilt from DOB permits (sidewalk_sheds), by "
                "community district (community_districts.name) and time. Use this for every number you report. "
                "For questions about specific buildings across agencies (e.g. buildings with a long-running "
                "shed AND open HPD violations, or buildings fined by DSNY that also have HPD violations, "
                "and their owners), use building_profiles: one row per building with per-building totals "
                "as dimensions; filter on them (operators gt/gte/lt/lte), list buildings with dimensions such as "
                "building_profiles.address, sort with order, or count matches with building_profiles.count. "
                "To compare districts, use the district_comparison view with dimension "
                "district_comparison.name. Prefer rates over raw counts when comparing districts of "
                "different size: e.g. district_comparison.heat_complaints_per_1k_units, "
                "hpd_heat_violations_per_1k_units, heat_complaints_per_1k_residents, "
                "hpd_heat_violations_per_1k_residents, and heat_complaints_not_inspected_pct "
                "(share of complaints closed without an inspection). Raw counts are also there, e.g. "
                "district_comparison.heat_complaints_count. This view allows no date filters. For one agency over "
                "time, query its cube directly, e.g. heat_complaints.count with time dimension "
                "heat_complaints.created_date. Call list_metrics if unsure which members exist."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "measures": {"type": "array", "items": {"type": "string"}},
                    "dimensions": {"type": "array", "items": {"type": "string"}},
                    "time_dimension": {
                        "type": "object",
                        "description": "Optional time filter/grouping on one time dimension.",
                        "properties": {
                            "dimension": {"type": "string", "description": "e.g. heat_complaints.created_date"},
                            "date_range": {"type": "array", "items": {"type": "string"},
                                           "description": "[start, end] as YYYY-MM-DD"},
                            "granularity": {"type": "string", "enum": ["month", "quarter", "year"]},
                        },
                        "required": ["dimension"],
                    },
                    "filters": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "member": {"type": "string"},
                                "operator": {"type": "string", "enum": ["equals", "notEquals", "gt", "gte", "lt", "lte",
                                                                        "contains", "set", "notSet"]},
                                "values": {"type": "array", "items": {"type": "string"},
                                           "description": "Omit for set / notSet (has a value / is empty)."},
                            },
                            "required": ["member", "operator"],
                        },
                    },
                    "order": {
                        "type": "array",
                        "description": "Sort rows, e.g. [{\"member\": \"building_profiles.shed_active_days\", \"direction\": \"desc\"}].",
                        "items": {
                            "type": "object",
                            "properties": {
                                "member": {"type": "string"},
                                "direction": {"type": "string", "enum": ["asc", "desc"]},
                            },
                            "required": ["member", "direction"],
                        },
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_metrics",
            "description": ("List every cube (with what it covers and how to use it) and every metric and "
                            "dimension with its definition."),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_documents",
            "description": (
                "Semantic search over public documents: Council hearings and testimony, agency reports, "
                "press releases, local news, community board statements. Returns passages with ids. "
                "kind='source' is the original public document; kind='summary' is a curated corpus "
                "summary of it. Prefer citing sources when both say the same thing."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "k": {"type": "integer", "minimum": 1, "maximum": 10, "default": 6},
                },
                "required": ["query"],
            },
        },
    },
]


def list_metrics() -> dict:
    """Cube descriptions say what each cube covers and how to use it; member descriptions
    define each metric. Both come from this repo's model and are trusted."""
    return {"cubes": cube.cubes(), "members": cube.meta()}


def build_cube_query(measures: Optional[List[str]] = None, dimensions: Optional[List[str]] = None,
                     time_dimension: Optional[dict] = None,
                     filters: Optional[List[dict]] = None,
                     order: Optional[List[dict]] = None) -> dict:
    """Validate member names and translate tool input to a Cube query."""
    measures = list(measures or [])
    if not measures and not dimensions:
        raise ValueError("Give at least one measure or dimension.")
    known = cube.meta()
    names = (measures + list(dimensions or []) + [f["member"] for f in filters or []]
             + [o["member"] for o in order or []])
    if time_dimension:
        names.append(time_dimension["dimension"])
    unknown = [n for n in names if n not in known]
    if unknown:
        raise ValueError(f"Unknown members {unknown}. Call list_metrics to see valid names.")

    q = {"measures": measures, "dimensions": dimensions or [], "limit": MAX_ROWS}
    if filters:
        q["filters"] = [{k: v for k, v in f.items() if k != "values" or f["operator"] not in ("set", "notSet")}
                        for f in filters]
    if order:
        q["order"] = [[o["member"], o.get("direction", "desc")] for o in order]
    if time_dimension:
        td = {"dimension": time_dimension["dimension"]}
        if time_dimension.get("date_range"):
            td["dateRange"] = time_dimension["date_range"]
        if time_dimension.get("granularity"):
            td["granularity"] = time_dimension["granularity"]
        q["timeDimensions"] = [td]
    return q


def datasets_for_sql(generated_sql: str) -> List[str]:
    """Sync datasets whose tables appear in Cube's generated SQL. Reading the SQL
    (rather than member names) stays correct for views and derived measures."""
    import re
    tables = set(re.findall(r"public\.(src_[a-z0-9_]+)", generated_sql))
    datasets = {TABLE_DATASETS[t] for t in tables if t in TABLE_DATASETS}
    if "2020/dec/pl:" in generated_sql:  # the census table holds both sources
        datasets.add("census_dec2020")
        if "acs/acs5" not in generated_sql:
            datasets.discard("census_acs5")
    return sorted(datasets)


def data_as_of(conn: psycopg.Connection, datasets: List[str]) -> dict:
    rows = conn.execute("SELECT dataset, last_synced_at FROM sync_state WHERE dataset = ANY(%s)",
                        (datasets,)).fetchall()
    return {d: ts.isoformat() if ts else None for d, ts in rows}


def query_metrics(conn: psycopg.Connection, **args) -> dict:
    q = build_cube_query(**args)
    result = cube.load(q)
    members = q["measures"] + q["dimensions"] + [t["dimension"] for t in q.get("timeDimensions", [])]
    defs = cube.meta()
    return {
        "rows": result["data"],
        "query": q,
        "definitions": {m: defs[m]["description"] for m in members},
        "data_as_of": data_as_of(conn, datasets_for_sql(cube.sql(q))),
        "truncated": len(result["data"]) >= MAX_ROWS,
    }


def _search_documents_by_keyword(conn: psycopg.Connection, query: str, k: int,
                                 since: Optional[date], owner_hash: Optional[str],
                                 model_error: Exception) -> dict:
    """Keyword fallback for environments where the local ONNX model cannot initialize."""
    import re

    terms = list(dict.fromkeys(re.findall(r"[A-Za-z0-9]+", query)))[:20]
    if not terms:
        return {
            "passages": [],
            "retrieval_method": "keyword_fallback",
            "retrieval_note": "The embedding model was unavailable and the query had no searchable terms.",
        }
    tsquery = " OR ".join(terms)
    where = """WHERE (d.review_status IN ('legacy', 'approved')
                OR (d.review_status = 'pending' AND d.owner_hash = %s))"""
    params = [tsquery, owner_hash]
    if since:
        where += " AND COALESCE(d.published_date, d.ingested_at::date) >= %s"
        params.append(since)

    rows = conn.execute(f"""
        WITH q AS (SELECT websearch_to_tsquery('english', %s) AS terms),
        hits AS MATERIALIZED (
            SELECT c.id, d.slug, d.kind, d.title, d.agency, d.doc_type, d.published_date, d.url, d.review_status,
                   c.page_no, c.char_start, c.char_end, c.text,
                   ts_rank_cd(to_tsvector('english', c.text), q.terms) AS score
            FROM chunks c JOIN documents d ON d.id = c.document_id CROSS JOIN q
            {where}
              AND to_tsvector('english', c.text) @@ q.terms
            ORDER BY score DESC
            LIMIT %s
        )
        SELECT id, slug, kind, title, agency, doc_type, published_date, url, review_status,
               page_no, char_start, char_end, text, score
        FROM hits ORDER BY score DESC
    """, (tsquery, *params[1:], min(int(k), 10))).fetchall()
    cols = ["chunk_id", "slug", "kind", "title", "agency", "doc_type", "published_date", "url", "review_status",
            "page_no", "char_start", "char_end", "text", "score"]
    passages = []
    for row in rows:
        passage = dict(zip(cols, row))
        passage["published_date"] = passage["published_date"].isoformat() if passage["published_date"] else None
        passage["score"] = round(float(passage["score"]), 3)
        passages.append(passage)
    return {
        "passages": passages,
        "retrieval_method": "keyword_fallback",
        "retrieval_note": (
            "The semantic embedding model could not be loaded "
            f"({type(model_error).__name__}: {model_error}). Results use keyword matching and may be incomplete."
        ),
    }


def search_documents(conn: psycopg.Connection, query: str, k: int = 6,
                     since: Optional[date] = None, owner_hash: Optional[str] = None) -> dict:
    """Top-k passages by semantic similarity, falling back to keyword search if the
    embedding model cannot initialize. `since` keeps only documents dated on or after it."""
    try:
        vec = to_pgvector(embed_query(query))
    except Exception as exc:
        return _search_documents_by_keyword(conn, query, k, since, owner_hash, exc)
    where, params = "WHERE (d.review_status IN ('legacy', 'approved') OR (d.review_status = 'pending' AND d.owner_hash = %s))", [vec, owner_hash]
    if since:
        # HNSW picks ~40 nearest candidates before applying WHERE, so a narrow date filter
        # would silently return fewer than k passages. Iterative scan keeps fetching until
        # k pass the filter. relaxed_order can return them slightly out of order, so the
        # outer query sorts again. Local to this transaction.
        conn.execute("SELECT set_config('hnsw.iterative_scan', 'relaxed_order', true)")
        where += " AND COALESCE(d.published_date, d.ingested_at::date) >= %s"
        params.append(since)
    rows = conn.execute(f"""
        WITH hits AS MATERIALIZED (
            SELECT c.id, d.slug, d.kind, d.title, d.agency, d.doc_type, d.published_date, d.url, d.review_status,
                   c.page_no, c.char_start, c.char_end, c.text,
                   c.embedding <=> %s::vector AS distance
            FROM chunks c JOIN documents d ON d.id = c.document_id
            {where}
            ORDER BY distance
            LIMIT %s
        )
        SELECT id, slug, kind, title, agency, doc_type, published_date, url, review_status,
               page_no, char_start, char_end, text, 1 - distance AS score
        FROM hits ORDER BY distance
    """, (*params, min(int(k), 10))).fetchall()
    cols = ["chunk_id", "slug", "kind", "title", "agency", "doc_type", "published_date", "url", "review_status",
            "page_no", "char_start", "char_end", "text", "score"]
    passages = []
    for r in rows:
        p = dict(zip(cols, r))
        p["published_date"] = p["published_date"].isoformat() if p["published_date"] else None
        p["score"] = round(float(p["score"]), 3)
        passages.append(p)
    return {"passages": passages}
