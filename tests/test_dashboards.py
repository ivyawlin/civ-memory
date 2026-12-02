"""Dashboards: draft validation and time windows (pure), and building/refreshing through the
HTTP API with the model and Cube replaced by fakes. DB tests need the test database (conftest.py)."""
from datetime import date

import psycopg
import pytest
from fastapi.testclient import TestClient

from civ import agent, api, conversations, dashboards, tools

KNOWN = {"heat_complaints.count", "heat_complaints.created_date", "heat_complaints.community_district"}
TODAY = date(2026, 11, 26)


# ---------------------------------------------------------------- pure

def test_validate_draft_keeps_valid_reports_dropped_and_adds_key_players():
    draft = {"components": [
        {"kind": "metric", "title": "Complaints by month",
         "spec": {"measures": ["heat_complaints.count"],
                  "time_dimension": {"dimension": "heat_complaints.created_date", "granularity": "month",
                                     "window_days": 365}},
         "layout": {"chart": "line"}},
        {"kind": "metric", "title": "Made up", "spec": {"measures": ["nope.count"]}},
        {"kind": "prompt", "title": "Advocacy", "spec": {"question": "What new advocacy?", "window_days": 30}},
        {"kind": "prompt", "title": "Bad window", "spec": {"question": "x", "window_days": 0}},
        {"kind": "chart", "title": "Wrong kind"},
        {"kind": "prompt", "spec": {"question": "no title"}},
    ]}
    comps, problems = dashboards.validate_draft(draft, KNOWN)
    assert [c["title"] for c in comps] == ["Complaints by month", "Advocacy", dashboards.KEY_PLAYERS["title"]]
    assert comps[0]["spec"]["time_dimension"]["window_days"] == 365
    assert len(problems) == 4 and "nope.count" in problems[0]


def test_validate_draft_unknown_chart_falls_back_to_table():
    comps, _ = dashboards.validate_draft({"components": [
        {"kind": "metric", "title": "t", "spec": {"measures": ["heat_complaints.count"]}, "layout": {"chart": "pie"}}]}, KNOWN)
    assert comps[0]["layout"] == {"chart": "table"}


def test_validate_draft_tolerates_garbage():
    comps, problems = dashboards.validate_draft({"components": ["text", None]}, KNOWN)
    assert comps == [dashboards.KEY_PLAYERS] and len(problems) == 2


def test_metric_window_moves_with_refresh_date():
    spec = {"measures": ["heat_complaints.count"],
            "time_dimension": {"dimension": "heat_complaints.created_date", "granularity": "month", "window_days": 30}}
    args = dashboards.metric_args(spec, TODAY)
    assert args["time_dimension"]["date_range"] == ["2026-10-27", "2026-11-26"]
    assert dashboards.metric_args(spec, date(2026, 11, 27))["time_dimension"]["date_range"][0] == "2026-10-28"


def test_metric_without_window_has_no_date_range():
    args = dashboards.metric_args({"measures": ["m"], "time_dimension": {"dimension": "d", "granularity": "year"}}, TODAY)
    assert "date_range" not in args["time_dimension"]


def test_prompt_since_prefers_fixed_date_over_window():
    assert dashboards.prompt_since({"since": "2026-11-10", "window_days": 5}, TODAY) == date(2026, 11, 10)
    assert dashboards.prompt_since({"window_days": 14}, TODAY) == date(2026, 11, 12)
    assert dashboards.prompt_since({}, TODAY) is None


def test_parse_json_tolerates_fences():
    assert dashboards._parse_json('```json\n{"components": []}\n```') == {"components": []}
    with pytest.raises(ValueError):
        dashboards._parse_json("sorry, I can't")


def test_only_first_offer_per_answer_counts():
    offers = []
    agent._offer({"issue_title": "Heat in CD 1"}, offers)
    assert "error" in agent._offer({"issue_title": "Again"}, offers)
    assert len(offers) == 1 and offers[0]["issue_title"] == "Heat in CD 1"


# ---------------------------------------------------------------- API (database)

@pytest.fixture
def client(monkeypatch, test_db_url):
    drafts = []

    def fake_draft(issue_title, history):
        drafts.append({"issue_title": issue_title, "history": history})
        return {"components": [
            {"kind": "metric", "title": "Heat complaints", "spec": {"measures": ["heat_complaints.count"]},
             "layout": {"chart": "number"}},
            {"kind": "metric", "title": "Bogus", "spec": {"measures": ["nope.count"]}}]}

    monkeypatch.setattr(dashboards, "draft", fake_draft)
    monkeypatch.setattr(api.cube, "meta", lambda: {m: {} for m in KNOWN})
    c = TestClient(api.app)
    c.drafts = drafts
    with psycopg.connect(test_db_url) as conn:  # a conversation in which the agent offered a dashboard
        cid = conversations.create(conn, "heat in CD 1?")
        conversations.append_turn(conn, cid, "heat in CD 1?", {
            "question_id": "q1", "answer": "Lots. You can build a dashboard.",
            "offers": [{"offer_id": "offer-1", "issue_title": "Heat in CD 1"}]})
    c.conversation_id = cid
    yield c
    with psycopg.connect(test_db_url) as conn:  # dashboards first: deleting the conversation only nulls the link
        conn.execute("DELETE FROM dashboards WHERE conversation_id = %s", (cid,))
        conversations.delete(conn, cid)


def _build(client, offer_id="offer-1"):
    return client.post("/api/dashboards", json={"conversation_id": client.conversation_id, "offer_id": offer_id})


def test_build_is_idempotent_per_offer(client):
    first = _build(client)
    assert first.status_code == 200
    assert "nope.count" in first.json()["draft_problems"][0]
    assert _build(client).json()["id"] == first.json()["id"]
    assert len(client.drafts) == 1                     # the retry didn't call the model again
    assert client.drafts[0]["history"][0] == {"role": "user", "content": "heat in CD 1?"}

    dash = client.get(f"/api/dashboards/{first.json()['id']}").json()
    assert dash["issue_title"] == "Heat in CD 1"
    assert [c["title"] for c in dash["components"]] == ["Heat complaints", dashboards.KEY_PLAYERS["title"]]
    assert all(c["latest"] is None for c in dash["components"])


def test_unknown_offer_is_404_before_calling_the_model(client):
    assert _build(client, "never-offered").status_code == 404
    assert client.drafts == []


def test_failed_refresh_keeps_last_good_snapshot(client, monkeypatch):
    dash = client.get(f"/api/dashboards/{_build(client).json()['id']}").json()
    metric = dash["components"][0]["id"]

    values = iter([10, 13])
    monkeypatch.setattr(tools, "query_metrics", lambda conn, **args: {
        "rows": [{"heat_complaints.count": next(values)}], "query": args, "data_as_of": {}})
    client.post(f"/api/components/{metric}/refresh")
    ok = client.post(f"/api/components/{metric}/refresh").json()
    assert ok["latest"]["ok"] and ok["last_good"]["result"]["rows"][0]["heat_complaints.count"] == 13
    assert ok["previous_good"]["result"]["rows"][0]["heat_complaints.count"] == 10   # for "what changed"

    def cube_down(conn, **args):
        raise ConnectionError("Cube is down")
    monkeypatch.setattr(tools, "query_metrics", cube_down)
    failed = client.post(f"/api/components/{metric}/refresh")
    assert failed.status_code == 200                   # a failed refresh is data, not an HTTP error
    body = failed.json()
    assert body["latest"]["ok"] is False and "Cube is down" in body["latest"]["error"]
    assert body["last_good"]["result"]["rows"][0]["heat_complaints.count"] == 13


def test_prompt_refresh_passes_the_stored_window(client, monkeypatch):
    dash = client.get(f"/api/dashboards/{_build(client).json()['id']}").json()
    key_players = dash["components"][-1]
    seen = {}

    def fake_answer(question, issue_title, since, today, owner_hash=None):
        seen.update(question=question, issue_title=issue_title, since=since)
        return {"answer": "Nothing new in the documents for this window.", "passages": {}}
    monkeypatch.setattr(agent, "answer_component", fake_answer)
    body = client.post(f"/api/components/{key_players['id']}/refresh").json()
    assert body["latest"]["ok"]
    assert seen["issue_title"] == "Heat in CD 1" and seen["since"] is not None


def test_refresh_unknown_component_is_404(client):
    assert client.post("/api/components/999999999/refresh").status_code == 404


def test_dashboard_page_serves_the_app(client):
    r = client.get("/d/anything")
    assert r.status_code == 200 and "Civ Memory" in r.text


# ---------------------------------------------------------------- date-filtered search (database)

def test_search_since_filters_by_published_or_upload_date(test_db_url, monkeypatch):
    vec = [0.0] * 383 + [1.0]
    monkeypatch.setattr(tools, "embed_query", lambda q: vec)
    slugs = {"t_old": date(2024, 1, 1), "t_new": date(2026, 11, 20), "t_undated": None}
    with psycopg.connect(test_db_url) as conn:
        conn.execute("DELETE FROM documents WHERE slug = ANY(%s)", (list(slugs),))
        for slug, published in slugs.items():
            doc = conn.execute("""INSERT INTO documents (slug, title, published_date, pdf_path, page_count)
                                  VALUES (%s, %s, %s, 'x.pdf', 1) RETURNING id""", (slug, slug, published)).fetchone()[0]
            conn.execute("INSERT INTO document_pages VALUES (%s, 1, 'text')", (doc,))
            conn.execute("""INSERT INTO chunks (document_id, page_no, char_start, char_end, text, embedding)
                            VALUES (%s, 1, 0, 4, 'text', %s::vector)""", (doc, tools.to_pgvector(vec)))
        try:
            got = {p["slug"] for p in tools.search_documents(conn, "q", k=10, since=date(2026, 11, 1))["passages"]}
            assert {"t_new", "t_undated"} <= got        # undated falls back to upload date (today)
            assert "t_old" not in got
        finally:
            conn.rollback()
