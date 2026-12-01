import pymupdf
import pytest
import jwt
import time

from civ.uploads import InvalidDocument, prepare_pdf
from fastapi.testclient import TestClient
from civ import api
from civ import tools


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
    client = TestClient(api.app, base_url="https://example.test")
    client.get('/documents')
    response = client.post("/api/documents?filename=bad.pdf", content=b"invalid")
    assert response.status_code == 400


def test_upload_processes_pdf_and_reports_result(monkeypatch):
    def store(slug, title, pages, contents, owner):
        assert slug.startswith("upload-")
        assert title == "report"
        assert "Hello Queens" in pages[0]
        return {"slug": slug, "title": title, "page_count": len(pages)}
    monkeypatch.setattr(api, "_store_upload", store)
    client = TestClient(api.app, base_url="https://example.test")
    client.get('/documents')
    response = client.post("/api/documents?filename=report.pdf", content=make_pdf("Hello Queens"))
    assert response.status_code == 200
    assert response.json()["page_count"] == 1


def test_search_excludes_pending_documents(monkeypatch):
    monkeypatch.setattr(tools, "embed_query", lambda _: [0.0])
    class Connection:
        def execute(self, query, *args):
            assert "d.review_status IN ('legacy', 'approved')" in query and "d.owner_hash = %s" in query
            return self
        def fetchall(self):
            return []
    assert tools.search_documents(Connection(), "test") == {"passages": []}


def test_approval_requires_authorized_session_and_same_origin(monkeypatch):
    settings = {"REVIEW_GITHUB_CLIENT_ID": "client", "REVIEW_GITHUB_CLIENT_SECRET": "secret",
                "REVIEW_SESSION_SECRET": "s" * 40, "REVIEW_CALLBACK_URL": "https://example.test/auth/github/callback",
                "REVIEW_GITHUB_USER_IDS": "123"}
    for key, value in settings.items():
        monkeypatch.setenv(key, value)
    client = TestClient(api.app, base_url="https://example.test")
    assert client.post('/api/documents/upload-123/approve', headers={'Origin': 'https://example.test'}).status_code == 401
    now = int(time.time())
    unauthorized = jwt.encode({"sub": "999", "login": "other", "iat": now, "exp": now + 60, "aud": "civ-review"}, settings["REVIEW_SESSION_SECRET"], algorithm="HS256")
    client.cookies.set("civ_review_session", unauthorized)
    assert client.post('/api/documents/upload-123/approve', headers={'Origin': 'https://example.test'}).status_code == 403
    authorized = jwt.encode({"sub": "123", "login": "reviewer", "iat": now, "exp": now + 60, "aud": "civ-review"}, settings["REVIEW_SESSION_SECRET"], algorithm="HS256")
    client.cookies.set("civ_review_session", authorized)
    assert client.post('/api/documents/upload-123/approve', headers={'Origin': 'https://attacker.test'}).status_code == 403


def test_github_callback_rejects_missing_state(monkeypatch):
    values = {"REVIEW_GITHUB_CLIENT_ID": "client", "REVIEW_GITHUB_CLIENT_SECRET": "secret",
              "REVIEW_SESSION_SECRET": "s" * 40, "REVIEW_CALLBACK_URL": "https://example.test/auth/github/callback",
              "REVIEW_GITHUB_USER_IDS": "123"}
    for key, value in values.items(): monkeypatch.setenv(key, value)
    client = TestClient(api.app, base_url="https://example.test")
    assert client.get('/auth/github/callback?code=fake&state=fake').status_code == 400


def test_github_callback_creates_session_for_allowlisted_user(monkeypatch):
    from civ import review_auth
    values = {"REVIEW_GITHUB_CLIENT_ID": "client", "REVIEW_GITHUB_CLIENT_SECRET": "secret",
              "REVIEW_SESSION_SECRET": "s" * 40, "REVIEW_CALLBACK_URL": "https://example.test/auth/github/callback",
              "REVIEW_GITHUB_USER_IDS": "123"}
    for key, value in values.items(): monkeypatch.setenv(key, value)
    class Reply:
        def __init__(self, data): self.data = data
        def raise_for_status(self): pass
        def json(self): return self.data
    monkeypatch.setattr(review_auth.requests, 'post', lambda *a, **k: Reply({'access_token': 'test-token'}))
    monkeypatch.setattr(review_auth.requests, 'get', lambda *a, **k: Reply({'id': 123, 'login': 'reviewer'}))
    client = TestClient(api.app, base_url='https://example.test')
    client.cookies.set('civ_review_state', 'state', path='/auth/github/callback')
    response = client.get('/auth/github/callback?code=fake&state=state', follow_redirects=False)
    assert response.status_code == 303
    assert client.get('/api/reviewer').json() == {'login': 'reviewer'}
