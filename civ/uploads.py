"""Validation helpers for PDF uploads.

The upload endpoint must validate before writing either blobs or database rows.
"""
from pathlib import PurePath
from uuid import uuid4

from .chunking import chunk_page
from .embed import embed_passages, to_pgvector


class InvalidDocument(ValueError):
    """A file cannot be indexed as a text PDF."""


def prepare_pdf(filename: str, contents: bytes) -> tuple[str, str, list[str]]:
    """Return a unique document slug, a display title and extracted page text."""
    import pymupdf

    # A filename is a label, never a filesystem path or storage key.
    name = PurePath(filename.replace("\\", "/")).name
    if not name.lower().endswith(".pdf") or not contents.startswith(b"%PDF-"):
        raise InvalidDocument("Please upload a PDF file.")
    try:
        with pymupdf.open(stream=contents, filetype="pdf") as document:
            if document.needs_pass:
                raise InvalidDocument("Password-protected PDFs are not supported.")
            pages = [page.get_text("text") for page in document]
    except InvalidDocument:
        raise
    except Exception as exc:
        raise InvalidDocument("This PDF could not be read.") from exc
    if not pages or not any(page.strip() for page in pages):
        raise InvalidDocument("The PDF has no readable text; scanned PDFs are not supported.")
    title = name[:-4].strip() or "Untitled document"
    return f"upload-{uuid4().hex}", title, pages


def save_document(conn, slug: str, title: str, pages: list[str], blob_path: str, owner_hash: str) -> int:
    """Save pages and their vectors together; the caller controls the transaction."""
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO documents (slug, kind, title, pdf_path, page_count, review_status, owner_hash)
                       VALUES (%s, 'source', %s, %s, %s, 'pending', %s) RETURNING id""",
                    (slug, title, blob_path, len(pages), owner_hash))
        document_id = cur.fetchone()[0]
        for page_no, text in enumerate(pages, start=1):
            cur.execute("INSERT INTO document_pages (document_id, page_no, text) VALUES (%s, %s, %s)",
                        (document_id, page_no, text))
            chunks = chunk_page(text)
            if chunks:
                vectors = embed_passages([f"{title}\n\n{chunk.text}" for chunk in chunks])
                cur.executemany("""INSERT INTO chunks
                    (document_id, page_no, char_start, char_end, text, embedding)
                    VALUES (%s, %s, %s, %s, %s, %s::vector)""",
                    [(document_id, page_no, chunk.start, chunk.end, chunk.text, to_pgvector(vector))
                     for chunk, vector in zip(chunks, vectors)])
    return document_id
