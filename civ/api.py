"""HTTP API and UI.

    uv run uvicorn civ.api:app --reload --port 8000   # then open http://localhost:8000
"""
from typing import Optional
from urllib.parse import urlsplit, urlunsplit

import psycopg
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import agent, config, conversations, cube, dashboards, memo, uploads, review_auth, browser_identity

app = FastAPI(title="Civ Memory")
WEB = config.REPO_ROOT / "web"
app.mount("/vendor", StaticFiles(directory=WEB / "vendor"), name="vendor")  # pinned third-party JS


class Question(BaseModel):
    question: str
    conversation_id: Optional[str] = None  # omit to start a new conversation


class Rename(BaseModel):
    title: str


class BuildDashboard(BaseModel):
    conversation_id: str
    offer_id: str


def _connect():
    return psycopg.connect(config.DATABASE_URL)


def _reviewer_access(request):
    try:
        review_auth.reviewer(request)
        return True
    except HTTPException:
        return False


def _owner(request):
    owner = browser_identity.existing(request)
    if not owner:
        raise HTTPException(401, "Please refresh the page to start a browser session.")
    return owner


def _conversation_access(conn, conversation_id, owner):
    return conn.execute("SELECT owner_hash FROM conversations WHERE id = %s AND (owner_hash IS NULL OR owner_hash = %s)", (conversation_id, owner)).fetchone()


@app.get("/api/documents")
def list_documents(request: Request):
    owner = browser_identity.existing(request)
    reviewer = _reviewer_access(request)
    with _connect() as conn:
        rows = conn.execute("""SELECT slug, title, page_count, ingested_at, review_status, owner_hash, pdf_path FROM documents
            WHERE review_status IN ('legacy', 'approved') OR (review_status = 'pending' AND (owner_hash = %s OR %s))
            ORDER BY ingested_at DESC""", (owner, reviewer)).fetchall()
    return [dict(zip(("slug", "title", "page_count", "ingested_at", "review_status"), row[:5]),
                 can_delete=bool(owner and row[5] == owner and row[6].startswith("blob:documents/upload-")))
            for row in rows]


@app.get("/auth/github/login")
def review_login():
    return review_auth.begin()


@app.get("/auth/github/callback")
def review_callback(request: Request, code: str, state: str):
    return review_auth.callback(request, code, state)


@app.get("/api/reviewer")
def current_reviewer(request: Request):
    claims = review_auth.reviewer(request)
    return {"login": claims["login"]}


@app.post("/api/documents/{slug}/approve")
def approve_document(slug: str, request: Request):
    review_auth.check_origin(request)
    claims = review_auth.reviewer(request)
    with _connect() as conn:
        row = conn.execute("""UPDATE documents SET review_status = 'approved', reviewed_by = %s, reviewed_at = now()
                              WHERE slug = %s AND review_status = 'pending' RETURNING slug""",
                           (claims['sub'], slug)).fetchone()
    if not row:
        raise HTTPException(404, "Pending document not found.")
    return {"slug": slug, "review_status": "approved"}


@app.delete("/api/documents/{slug}")
def delete_uploaded_document(slug: str, request: Request):
    """The browser that uploaded a PDF can delete it, regardless of review status."""
    origin = urlsplit(request.headers.get("origin", ""))
    if origin.netloc != request.url.netloc or origin.scheme != request.url.scheme or origin.path or origin.query or origin.fragment:
        raise HTTPException(403, "Invalid request origin.")
    owner = _owner(request)
    from vercel.blob import sync as blob

    with _connect() as conn:
        row = conn.execute(
            "SELECT id, pdf_path FROM documents WHERE slug = %s AND owner_hash = %s FOR UPDATE", (slug, owner)
        ).fetchone()
        if not row:
            raise HTTPException(404, "Document not found.")
        document_id, path = row
        if not path.startswith("blob:documents/upload-"):
            raise HTTPException(400, "Only uploaded documents can be deleted.")
        try:
            blob.delete_blob(path[5:])
        except Exception as exc:
            raise HTTPException(502, "Could not delete the PDF. Please try again.") from exc
        # The schema cascades from documents to document_pages and chunks.
        conn.execute("DELETE FROM documents WHERE id = %s", (document_id,))
    return {"deleted": True}


@app.post("/api/documents")
async def upload_document(request: Request, filename: str):
    from starlette.concurrency import run_in_threadpool

    owner = _owner(request)
    contents = await request.body()
    if len(contents) > 4 * 1024 * 1024:
        raise HTTPException(413, "PDF must be 4 MB or smaller.")
    try:
        slug, title, pages = uploads.prepare_pdf(filename, contents)
    except uploads.InvalidDocument as exc:
        raise HTTPException(400, str(exc)) from exc
    return await run_in_threadpool(_store_upload, slug, title, pages, contents, owner)


def _store_upload(slug, title, pages, contents, owner):
    from vercel.blob import sync as blob

    path = f"documents/{slug}.pdf"
    blob.put_blob(path, contents, access="private", content_type="application/pdf")
    try:
        with _connect() as conn:
            uploads.save_document(conn, slug, title, pages, f"blob:{path}", owner)
    except Exception:
        blob.delete_blob(path)
        raise
    return {"slug": slug, "title": title, "page_count": len(pages)}


@app.get("/")
def index(request: Request):
    return browser_identity.page(request, FileResponse(WEB / "index.html"))


@app.get("/documents")
def documents_page(request: Request):
    return browser_identity.page(request, FileResponse(WEB / "documents.html"))


@app.get("/d/{dashboard_id}")
def dashboard_page(dashboard_id: str):
    """A dashboard's own URL. The same page renders it; the data comes from /api/dashboards."""
    return FileResponse(WEB / "index.html", media_type="text/html; charset=utf-8")


@app.post("/api/ask")
def ask(q: Question, request: Request):
    """Answer a question and save the turn. History comes from the database, not the client.
    The connection is not held open during the (slow) agent call."""
    question = q.question.strip()
    if not question:
        raise HTTPException(422, "question is empty")
    owner = _owner(request)
    history = []
    can_search_pending = True
    if q.conversation_id:
        with _connect() as conn:
            access = _conversation_access(conn, q.conversation_id, owner)
            if not access:
                raise HTTPException(404, "conversation not found")
            can_search_pending = access[0] is not None
            history = conversations.history(conn, q.conversation_id)
    try:
        result = agent.ask(question, history, owner_hash=owner if can_search_pending else None)
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    with _connect() as conn:
        conversation_id = q.conversation_id or conversations.create(conn, question, owner_hash=owner)
        conversations.append_turn(conn, conversation_id, question, result)
    return {**result, "conversation_id": conversation_id}


@app.get("/api/conversations")
def list_conversations(request: Request):
    with _connect() as conn:
        return conversations.list_all(conn, owner_hash=browser_identity.existing(request))


@app.get("/api/conversations/{conversation_id}")
def get_conversation(conversation_id: str, request: Request):
    with _connect() as conn:
        convo = conversations.get(conn, conversation_id) if _conversation_access(conn, conversation_id, browser_identity.existing(request)) else None
    if not convo:
        raise HTTPException(404, "conversation not found")
    return convo


@app.patch("/api/conversations/{conversation_id}")
def rename_conversation(conversation_id: str, body: Rename, request: Request):
    with _connect() as conn:
        if not _conversation_access(conn, conversation_id, browser_identity.existing(request)) or not conversations.rename(conn, conversation_id, body.title):
            raise HTTPException(404, "conversation not found")
    return {"ok": True}


@app.delete("/api/conversations/{conversation_id}")
def delete_conversation(conversation_id: str, request: Request):
    with _connect() as conn:
        if not _conversation_access(conn, conversation_id, browser_identity.existing(request)) or not conversations.delete(conn, conversation_id):
            raise HTTPException(404, "conversation not found")
    return {"ok": True}


@app.get("/api/dashboards")
def list_dashboards(request: Request):
    with _connect() as conn:
        return dashboards.list_all(conn, owner_hash=browser_identity.existing(request))


@app.post("/api/dashboards")
def build_dashboard(body: BuildDashboard, request: Request):
    """Build the dashboard the agent offered in a conversation. Idempotent per offer: a double
    click or a retry after success returns the existing dashboard without another model call.
    The connection is not held open during the (slow) drafting call."""
    with _connect() as conn:
        access = _conversation_access(conn, body.conversation_id, browser_identity.existing(request))
        if not access:
            raise HTTPException(404, "conversation not found")
        existing = dashboards.by_offer(conn, body.offer_id)
        if existing:
            return {"id": existing, "draft_problems": []}
        offer = conversations.find_offer(conn, body.conversation_id, body.offer_id)
        if not offer:
            raise HTTPException(404, "offer not found in this conversation")
        history = conversations.history(conn, body.conversation_id)
    try:
        raw = dashboards.draft(offer["issue_title"], history)
    except RuntimeError as e:  # model not configured
        raise HTTPException(503, str(e))
    except ValueError as e:    # unparseable draft; the UI offers a retry
        raise HTTPException(502, f"couldn't draft the dashboard: {e}")
    components, problems = dashboards.validate_draft(raw, set(cube.meta()))
    with _connect() as conn:
        dashboard_id = dashboards.create(conn, offer, body.conversation_id, components, problems, owner_hash=access[0])
    return {"id": dashboard_id, "draft_problems": problems}


@app.get("/api/dashboards/{dashboard_id}")
def get_dashboard(dashboard_id: str, request: Request):
    with _connect() as conn:
        allowed = conn.execute("SELECT 1 FROM dashboards WHERE id = %s AND (owner_hash IS NULL OR owner_hash = %s)", (dashboard_id, browser_identity.existing(request))).fetchone()
        dash = dashboards.get(conn, dashboard_id) if allowed else None
    if not dash:
        raise HTTPException(404, "dashboard not found")
    for component in dash['components']:
        component.pop('owner_hash', None)
    return dash


@app.post("/api/dashboards/{dashboard_id}/memo")
def draft_dashboard_memo(dashboard_id: str, request: Request):
    """Draft a cited memo from the latest successful dashboard snapshots."""
    with _connect() as conn:
        allowed = conn.execute(
            "SELECT 1 FROM dashboards WHERE id = %s AND (owner_hash IS NULL OR owner_hash = %s)",
            (dashboard_id, browser_identity.existing(request)),
        ).fetchone()
        dashboard = dashboards.get(conn, dashboard_id) if allowed else None
    if not dashboard:
        raise HTTPException(404, "dashboard not found")
    try:
        return memo.draft(dashboard)
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(502, "couldn't draft the memo: " + str(exc)) from exc


@app.delete("/api/dashboards/{dashboard_id}")
def delete_dashboard(dashboard_id: str, request: Request):
    with _connect() as conn:
        allowed = conn.execute("SELECT 1 FROM dashboards WHERE id = %s AND (owner_hash IS NULL OR owner_hash = %s)", (dashboard_id, browser_identity.existing(request))).fetchone()
        if not allowed or not dashboards.delete(conn, dashboard_id):
            raise HTTPException(404, "dashboard not found")
    return {"ok": True}


@app.post("/api/components/{component_id}/refresh")
def refresh_component(component_id: int, request: Request):
    """Re-run one Component now. A failed refresh is saved and returned (latest.ok = false),
    not raised, so the UI can show it next to the last good snapshot."""
    with _connect() as conn:
        allowed = conn.execute("""SELECT 1 FROM dashboard_components c JOIN dashboards d ON d.id = c.dashboard_id
            WHERE c.id = %s AND (d.owner_hash IS NULL OR d.owner_hash = %s)""", (component_id, browser_identity.existing(request))).fetchone()
    if not allowed:
        raise HTTPException(404, "component not found")
    comp = dashboards.refresh(component_id)
    if not comp:
        raise HTTPException(404, "component not found")
    comp.pop('owner_hash', None)
    return comp


@app.get("/api/chunk/{chunk_id}")
def chunk(chunk_id: int, request: Request):
    """The cited chunk plus its whole page, so the UI can show the passage in context."""
    with _connect() as conn:
        row = conn.execute("""
            SELECT d.slug, d.title, d.url, c.page_no, c.char_start, c.char_end, p.text
            FROM chunks c
            JOIN documents d ON d.id = c.document_id
            JOIN document_pages p ON p.document_id = c.document_id AND p.page_no = c.page_no
            WHERE c.id = %s AND (d.review_status IN ('legacy', 'approved')
                OR (d.review_status = 'pending' AND (d.owner_hash = %s OR %s)))
        """, (chunk_id, browser_identity.existing(request), _reviewer_access(request))).fetchone()
    if not row:
        raise HTTPException(404, "chunk not found")
    keys = ["slug", "title", "url", "page_no", "char_start", "char_end", "page_text"]
    return dict(zip(keys, row))


@app.get("/pdf/{slug}")
def pdf(slug: str, request: Request, page: int = 1):
    with _connect() as conn:
        row = conn.execute("""SELECT pdf_path, url FROM documents WHERE slug = %s
            AND (review_status IN ('legacy', 'approved') OR
                 (review_status = 'pending' AND (owner_hash = %s OR %s)))""",
            (slug, browser_identity.existing(request), _reviewer_access(request))).fetchone()
    if not row:
        raise HTTPException(404, "document not found")
    if row[0].startswith("blob:"):
        from vercel.blob import sync as blob
        result = blob.get_blob(row[0][5:], access="private")
        return Response(content=result.body, media_type="application/pdf")
    path = (config.REPO_ROOT / row[0]).resolve()
    if config.PDF_DIR.resolve() not in path.parents:
        raise HTTPException(403, "outside document store")
    if not path.is_file():  # PDFs aren't in git, so deployments (e.g. Vercel) don't have them (issue #2)
        source = urlsplit(row[1] or "")
        if source.scheme in {"http", "https"} and source.netloc and not source.username and not source.password:
            # The source URL is already exposed as the document's "Original source" link.
            # Redirect here as a fallback, preserving the requested PDF page.
            target = urlunsplit((source.scheme, source.netloc, source.path, source.query, f"page={max(1, page)}"))
            return RedirectResponse(target, status_code=302)
        raise HTTPException(404, "PDF not available on this server and no original source URL is available")
    return FileResponse(path, media_type="application/pdf")
