"""Conversation persistence through the HTTP API. The agent is replaced by a fake, so no
model is called. Needs Postgres (skips without it unless CIV_REQUIRE_DB is set)."""
import os
from datetime import datetime, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from civ import api, config, conversations
from civ.conversations import TITLE_CHARS, title_from


def test_title_short_question_kept_whole():
    assert title_from("  Heat complaints\nin Astoria? ") == "Heat complaints in Astoria?"


def test_title_long_question_cut_at_word():
    t = title_from("word " * 40)
    assert t.endswith("…") and len(t) <= TITLE_CHARS + 1 and not t[:-1].endswith(" ")


def test_title_empty():
    assert title_from("   ") == "New conversation"


@pytest.fixture
def client(monkeypatch):
    try:
        psycopg.connect(config.DATABASE_URL, connect_timeout=2).close()
    except psycopg.OperationalError:
        if os.environ.get("CIV_REQUIRE_DB"):
            raise
        pytest.skip("Postgres not running (docker compose up -d)")

    calls = []

    def fake_ask(question, history=None):
        calls.append({"question": question, "history": list(history or [])})
        if question == "fail":
            raise RuntimeError("model unavailable")
        return {"question_id": f"q{len(calls)}", "answer": f"answer to {question} [M1]",
                "metrics": {"M1": {"rows": [], "data_as_of": {"x": datetime.now(timezone.utc)}}},
                "passages": {}, "trace": [], "cost": {}}

    monkeypatch.setattr(api.agent, "ask", fake_ask)
    c = TestClient(api.app)
    c.calls = calls
    created = []
    c.created = created
    yield c
    with psycopg.connect(config.DATABASE_URL) as conn:  # the dev DB is shared: clean up
        for cid in created:
            conversations.delete(conn, cid)


def _ask(client, question, conversation_id=None):
    r = client.post("/api/ask", json={"question": question, "conversation_id": conversation_id})
    if r.status_code == 200 and r.json()["conversation_id"] not in client.created:
        client.created.append(r.json()["conversation_id"])
    return r


def test_first_question_creates_conversation_and_follow_up_gets_history(client):
    first = _ask(client, "How many heat complaints?").json()
    cid = first["conversation_id"]
    _ask(client, "And per capita?", cid)

    assert client.calls[0]["history"] == []
    assert client.calls[1]["history"] == [
        {"role": "user", "content": "How many heat complaints?"},
        {"role": "assistant", "content": "answer to How many heat complaints? [M1]"}]

    convo = client.get(f"/api/conversations/{cid}").json()
    assert convo["title"] == "How many heat complaints?"
    assert [m["role"] for m in convo["messages"]] == ["user", "assistant"] * 2
    assert convo["messages"][1]["result"]["metrics"]["M1"]["rows"] == []  # citations survive reload


def test_list_newest_first(client):
    a = _ask(client, "older").json()["conversation_id"]
    b = _ask(client, "newer").json()["conversation_id"]
    _ask(client, "bump older", a)
    ids = [c["id"] for c in client.get("/api/conversations").json()]
    assert ids.index(a) < ids.index(b)


def test_failed_answer_saves_nothing(client):
    cid = _ask(client, "ok").json()["conversation_id"]
    r = _ask(client, "fail", cid)
    assert r.status_code == 503
    assert len(client.get(f"/api/conversations/{cid}").json()["messages"]) == 2

    before = len(client.get("/api/conversations").json())
    assert _ask(client, "fail").status_code == 503  # a new chat whose first answer fails
    assert len(client.get("/api/conversations").json()) == before


def test_unknown_conversation_is_404_before_calling_the_model(client):
    r = _ask(client, "hello", "does-not-exist")
    assert r.status_code == 404 and client.calls == []


def test_rename_and_delete(client):
    cid = _ask(client, "to rename").json()["conversation_id"]
    assert client.patch(f"/api/conversations/{cid}", json={"title": "  Cooling  law "}).status_code == 200
    assert client.get(f"/api/conversations/{cid}").json()["title"] == "Cooling law"

    assert client.delete(f"/api/conversations/{cid}").status_code == 200
    assert client.get(f"/api/conversations/{cid}").status_code == 404
    assert client.delete(f"/api/conversations/{cid}").status_code == 404
    with psycopg.connect(config.DATABASE_URL) as conn:  # messages cascade
        assert conn.execute("SELECT count(*) FROM messages WHERE conversation_id = %s",
                            (cid,)).fetchone()[0] == 0


def test_empty_question_rejected(client):
    assert _ask(client, "   ").status_code == 422 and client.calls == []
