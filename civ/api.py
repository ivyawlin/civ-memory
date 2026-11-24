"""HTTP API and UI.

    uv run uvicorn civ.api:app --reload --port 8000   # then open http://localhost:8000
"""
from typing import Optional

import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import agent, config, conversations

app = FastAPI(title="Civ Memory")
WEB = config.REPO_ROOT / "web"
app.mount("/vendor", StaticFiles(directory=WEB / "vendor"), name="vendor")  # pinned third-party JS


class Question(BaseModel):
    question: str
    conversation_id: Optional[str] = None  # omit to start a new conversation


class Rename(BaseModel):
    title: str


def _connect():
    return psycopg.connect(config.DATABASE_URL)


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


@app.post("/api/ask")
def ask(q: Question):
    """Answer a question and save the turn. History comes from the database, not the client.
    The connection is not held open during the (slow) agent call."""
    question = q.question.strip()
    if not question:
        raise HTTPException(422, "question is empty")
    history = []
    if q.conversation_id:
        with _connect() as conn:
            if not conversations.exists(conn, q.conversation_id):
                raise HTTPException(404, "conversation not found")
            history = conversations.history(conn, q.conversation_id)
    try:
        result = agent.ask(question, history)
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    with _connect() as conn:
        conversation_id = q.conversation_id or conversations.create(conn, question)
        conversations.append_turn(conn, conversation_id, question, result)
    return {**result, "conversation_id": conversation_id}


@app.get("/api/conversations")
def list_conversations():
    with _connect() as conn:
        return conversations.list_all(conn)


@app.get("/api/conversations/{conversation_id}")
def get_conversation(conversation_id: str):
    with _connect() as conn:
        convo = conversations.get(conn, conversation_id)
    if not convo:
        raise HTTPException(404, "conversation not found")
    return convo


@app.patch("/api/conversations/{conversation_id}")
def rename_conversation(conversation_id: str, body: Rename):
    with _connect() as conn:
        if not conversations.rename(conn, conversation_id, body.title):
            raise HTTPException(404, "conversation not found")
    return {"ok": True}


@app.delete("/api/conversations/{conversation_id}")
def delete_conversation(conversation_id: str):
    with _connect() as conn:
        if not conversations.delete(conn, conversation_id):
            raise HTTPException(404, "conversation not found")
    return {"ok": True}


@app.get("/api/chunk/{chunk_id}")
def chunk(chunk_id: int):
    """The cited chunk plus its whole page, so the UI can show the passage in context."""
    with _connect() as conn:
        row = conn.execute("""
            SELECT d.slug, d.title, d.url, c.page_no, c.char_start, c.char_end, p.text
            FROM chunks c
            JOIN documents d ON d.id = c.document_id
            JOIN document_pages p ON p.document_id = c.document_id AND p.page_no = c.page_no
            WHERE c.id = %s
        """, (chunk_id,)).fetchone()
    if not row:
        raise HTTPException(404, "chunk not found")
    keys = ["slug", "title", "url", "page_no", "char_start", "char_end", "page_text"]
    return dict(zip(keys, row))


@app.get("/pdf/{slug}")
def pdf(slug: str):
    with _connect() as conn:
        row = conn.execute("SELECT pdf_path FROM documents WHERE slug = %s", (slug,)).fetchone()
    if not row:
        raise HTTPException(404, "document not found")
    path = (config.REPO_ROOT / row[0]).resolve()
    if config.PDF_DIR.resolve() not in path.parents:
        raise HTTPException(403, "outside document store")
    return FileResponse(path, media_type="application/pdf")
