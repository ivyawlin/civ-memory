import pymupdf
import pytest

from civ.uploads import InvalidDocument, prepare_pdf
from fastapi.testclient import TestClient
from civ import api


def make_pdf(text):
    with pymupdf.open() as doc:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text)
        return doc.tobytes()


def test_same_name_has_unique_identifiers_and_readable_text():
    contents = make_pdf("Hello Queens")
    first, title, pages = prepare_pdf("report.pdf", contents)
    second, _, _ = prepare_pdf("report.pdf", contents)
    assert first != second
    assert title == "report"
    assert "Hello Queens" in pages[0]


def test_rejects_invalid_and_image_only_documents():
    with pytest.raises(InvalidDocument):
        prepare_pdf("report.pdf", b"not a pdf")
    with pytest.raises(InvalidDocument):
        prepare_pdf("report.pdf", make_pdf(""))


def test_upload_rejects_bad_file_before_storage(monkeypatch):
    def must_not_store(*args):
        pytest.fail("invalid files must not be stored")
    monkeypatch.setattr(api, "_store_upload", must_not_store)
    response = TestClient(api.app).post("/api/documents?filename=bad.pdf", content=b"invalid")
    assert response.status_code == 400


def test_upload_processes_pdf_and_reports_result(monkeypatch):
    def store(slug, title, pages, contents):
        assert slug.startswith("upload-")
        assert title == "report"
        assert "Hello Queens" in pages[0]
        return {"slug": slug, "title": title, "page_count": len(pages)}
    monkeypatch.setattr(api, "_store_upload", store)
    response = TestClient(api.app).post("/api/documents?filename=report.pdf", content=make_pdf("Hello Queens"))
    assert response.status_code == 200
    assert response.json()["page_count"] == 1
