"""Document ingestion: PDF -> page text -> chunks with offsets -> embeddings.

    uv run python -m civ.ingest convert         # corpus .docx -> corpus_pdf/*.pdf (via the gotenberg container)
    uv run python -m civ.ingest fetch-sources   # index URLs -> corpus_pdf/sources/*.pdf (originals)
    uv run python -m civ.ingest load            # corpus_pdf/**/*.pdf -> Postgres

Two kinds of document: 'summary' (the curated corpus files) and 'source' (the
original public page or PDF each summary links to, slug '<id>.source').

Only PDFs are ingested (docs/adr/0002). Converting the .docx corpus is a
one-off preparation step, not an upload path.
"""
import re
import sys
from pathlib import Path
from typing import Dict, Optional

import psycopg

from . import config
from .chunking import chunk_page
from .embed import embed_passages, to_pgvector

# Dataset summaries duplicate figures we sync live; embedding them would give
# the agent a second, staler source for the same numbers.
SKIP_PREFIXES = ("data_",)


def slug_of(path: Path) -> str:
    return re.split(r"\s+–\s+", path.stem, maxsplit=1)[0].strip()


def convert(corpus_dir: Path = config.CORPUS_DIR, pdf_dir: Path = config.PDF_DIR) -> None:
    """Convert via the Gotenberg container (LibreOffice), see docker-compose.yml."""
    import requests
    pdf_dir.mkdir(parents=True, exist_ok=True)
    for src in sorted(corpus_dir.glob("*/*.docx")):
        slug = slug_of(src)
        out = pdf_dir / f"{slug}.pdf"
        if slug.startswith(SKIP_PREFIXES) or out.exists():
            continue
        with open(src, "rb") as f:
            resp = requests.post(f"{config.GOTENBERG_URL}/forms/libreoffice/convert",
                                 files={"files": (f"{slug}.docx", f)}, timeout=120)
        resp.raise_for_status()
        out.write_bytes(resp.content)
        print(f"converted {slug}", flush=True)


SOURCES_DIR = config.PDF_DIR / "sources"
MANIFEST = SOURCES_DIR / "manifest.json"
MIN_SOURCE_CHARS = 800  # less extracted text than this usually means a paywall, bot wall or error page
BLOCK_HINTS = ("subscribe to continue", "access denied", "are you a robot", "enable javascript",
               "403 forbidden", "page not found", "captcha")


def source_quality(pdf_bytes: bytes) -> dict:
    """Heuristic check that a fetched PDF holds the actual document."""
    import pymupdf as fitz
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        text = "".join(page.get_text("text") for page in doc)
    lowered = text.lower()
    hints = [h for h in BLOCK_HINTS if h in lowered]
    ok = len(text.strip()) >= MIN_SOURCE_CHARS and not (hints and len(text) < 5 * MIN_SOURCE_CHARS)
    return {"chars": len(text), "block_hints": hints, "ok": ok}


def fetch_sources(index_only: Optional[str] = None) -> None:
    """Download each document's original source as PDF. Direct PDF links are
    downloaded; web pages are rendered by Gotenberg's headless Chromium.
    Results (including failures and suspected paywalls) go to manifest.json."""
    import json
    import time
    import requests

    SOURCES_DIR.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}
    for slug, meta in load_index().items():
        url = meta.get("url")
        if slug.startswith(SKIP_PREFIXES) or not url or (index_only and slug != index_only):
            continue
        out = SOURCES_DIR / f"{slug}.source.pdf"
        if out.exists() and manifest.get(slug, {}).get("ok"):
            continue
        entry = {"url": url}
        try:
            if url.lower().split("?")[0].endswith(".pdf"):
                resp = requests.get(url, timeout=120, headers={"User-Agent": "Mozilla/5.0 (research prototype)"})
                resp.raise_for_status()
                entry["method"] = "download"
            else:
                resp = requests.post(f"{config.GOTENBERG_URL}/forms/chromium/convert/url",
                                     files={"url": (None, url), "waitDelay": (None, "3s")},  # multipart required
                                     timeout=180)
                resp.raise_for_status()
                entry["method"] = "render"
            if not resp.content.startswith(b"%PDF"):
                raise ValueError(f"not a PDF ({resp.headers.get('content-type')})")
            entry.update(source_quality(resp.content))
            out.write_bytes(resp.content)
        except Exception as e:
            entry.update({"ok": False, "error": str(e)[:300]})
            out.unlink(missing_ok=True)
        manifest[slug] = entry
        MANIFEST.write_text(json.dumps(manifest, indent=2))
        print(f"{slug}: {'ok' if entry.get('ok') else 'SKIP'} "
              f"{entry.get('method', '')} {entry.get('chars', '')} {entry.get('error', '')}", flush=True)
        time.sleep(1)  # be polite to the source sites

    bad = {s: e for s, e in manifest.items() if not e.get("ok")}
    print(f"\n{len(manifest) - len(bad)} ok, {len(bad)} need review (see {MANIFEST})")


def load_index(corpus_dir: Path = config.CORPUS_DIR) -> Dict[str, dict]:
    import openpyxl
    path = next(corpus_dir.glob("Index*.xlsx"))
    rows = openpyxl.load_workbook(path, read_only=True).active.iter_rows(values_only=True)
    header = next(rows)
    return {r[0]: dict(zip(header, r)) for r in rows if r and r[0]}


def _as_date(value):
    """Index dates are usually datetimes; a few rows hold a bare year or junk."""
    import datetime as dt
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    return None


def ingest_pdf(conn: psycopg.Connection, pdf: Path, meta: Optional[dict],
               kind: str = "summary") -> int:
    import pymupdf as fitz

    slug = pdf.stem  # '<id>' for summaries, '<id>.source' for originals
    meta = meta or {}
    doc = fitz.open(pdf)
    pages = [page.get_text("text") for page in doc]

    with conn.cursor() as cur:
        cur.execute("DELETE FROM documents WHERE slug = %s", (slug,))  # re-ingest replaces
        cur.execute("""
            INSERT INTO documents (slug, kind, title, category, agency, doc_type, published_date,
                                   publisher, url, pdf_path, page_count)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
        """, (slug, kind, meta.get("title") or slug, meta.get("lane"), meta.get("agency"),
              meta.get("doc_type"), _as_date(meta.get("date")), meta.get("publisher"), meta.get("url"),
              str(pdf.relative_to(config.REPO_ROOT)), len(pages)))
        doc_id = cur.fetchone()[0]

        title = meta.get("title") or slug
        n = 0
        for page_no, text in enumerate(pages, start=1):
            cur.execute("INSERT INTO document_pages (document_id, page_no, text) VALUES (%s, %s, %s)",
                        (doc_id, page_no, text))
            chunks = chunk_page(text)
            if not chunks:
                continue
            # Embed with the title for context; store the raw chunk text.
            vecs = embed_passages([f"{title}\n\n{c.text}" for c in chunks])
            cur.executemany("""
                INSERT INTO chunks (document_id, page_no, char_start, char_end, text, embedding)
                VALUES (%s, %s, %s, %s, %s, %s::vector)
            """, [(doc_id, page_no, c.start, c.end, c.text, to_pgvector(v))
                  for c, v in zip(chunks, vecs)])
            n += len(chunks)
    conn.commit()
    return n


def load(pdf_dir: Path = config.PDF_DIR) -> None:
    import json
    index = load_index()
    summaries = sorted(pdf_dir.glob("*.pdf"))
    if not summaries:
        sys.exit(f"No PDFs in {pdf_dir}. Run `python -m civ.ingest convert` first.")
    manifest = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}
    sources = [p for p in sorted(SOURCES_DIR.glob("*.source.pdf"))
               if manifest.get(p.name.removesuffix(".source.pdf"), {}).get("ok")]
    with psycopg.connect(config.DATABASE_URL) as conn:
        for pdf, kind in [(p, "summary") for p in summaries] + [(p, "source") for p in sources]:
            corpus_id = pdf.stem.removesuffix(".source")
            if corpus_id.startswith(SKIP_PREFIXES):
                continue
            n = ingest_pdf(conn, pdf, index.get(corpus_id), kind)
            print(f"{pdf.stem}: {n} chunks", flush=True)


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "fetch-sources":
        fetch_sources(*sys.argv[2:3])
    else:
        {"convert": convert, "load": load}[cmd]()
