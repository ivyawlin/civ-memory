"""HTTP API and UI.

    uv run uvicorn civ.api:app --reload --port 8000   # then open http://localhost:8000
"""
from typing import List

import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import agent, config

app = FastAPI(title="Civ Memory")
WEB = config.REPO_ROOT / "web"


class Turn(BaseModel):
    role: str
    content: str


class Question(BaseModel):
    question: str
    history: List[Turn] = []


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


@app.post("/api/ask")
def ask(q: Question):
    try:
        return agent.ask(q.question, [h.model_dump() for h in q.history])
    except RuntimeError as e:
        raise HTTPException(503, str(e))


@app.get("/api/chunk/{chunk_id}")
def chunk(chunk_id: int):
    """The cited chunk plus its whole page, so the UI can show the passage in context."""
    with psycopg.connect(config.DATABASE_URL) as conn:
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
    with psycopg.connect(config.DATABASE_URL) as conn:
        row = conn.execute("SELECT pdf_path FROM documents WHERE slug = %s", (slug,)).fetchone()
    if not row:
        raise HTTPException(404, "document not found")
    path = (config.REPO_ROOT / row[0]).resolve()
    if config.PDF_DIR.resolve() not in path.parents:
        raise HTTPException(403, "outside document store")
    return FileResponse(path, media_type="application/pdf")
