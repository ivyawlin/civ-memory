import hashlib
import time

import jwt
import psycopg
from fastapi.testclient import TestClient
from vercel.blob import sync as blob

from civ import api, browser_identity


def clients():
    owner = TestClient(api.app, base_url='https://example.test')
    other = TestClient(api.app, base_url='https://example.test')
    owner.get('/documents')
    other.get('/documents')
    return owner, other


def test_owner_can_delete_but_other_browser_cannot_even_as_reviewer(monkeypatch):
    owner, other = clients()
    owner_hash = hashlib.sha256(owner.cookies.get(browser_identity.COOKIE).encode('ascii')).hexdigest()
    monkeypatch.setenv('REVIEW_GITHUB_CLIENT_ID', 'client')
    monkeypatch.setenv('REVIEW_GITHUB_CLIENT_SECRET', 'secret')
    monkeypatch.setenv('REVIEW_SESSION_SECRET', 's' * 40)
    monkeypatch.setenv('REVIEW_CALLBACK_URL', 'https://example.test/auth/github/callback')
    monkeypatch.setenv('REVIEW_GITHUB_USER_IDS', '123')
    now = int(time.time())
    other.cookies.set('civ_review_session', jwt.encode({'sub': '123', 'iat': now, 'exp': now + 60, 'aud': 'civ-review'}, 's' * 40, algorithm='HS256'))
    deleted = []
    class Connection:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, query, params):
            self.row = (1, 'blob:documents/upload-test.pdf') if query.startswith('SELECT') and params[1] == owner_hash else None
            if query.startswith('DELETE'): deleted.append('database')
            return self
        def fetchone(self): return self.row
    monkeypatch.setattr(api, '_connect', Connection)
    monkeypatch.setattr(blob, 'delete_blob', lambda path: deleted.append(path))
    headers = {'Origin': 'https://example.test'}
    assert other.delete('/api/documents/upload-test', headers=headers).status_code == 404
    assert owner.delete('/api/documents/upload-test', headers={'Origin': 'https://other.test'}).status_code == 403
    assert deleted == []
    assert owner.delete('/api/documents/upload-test', headers=headers).status_code == 200
    assert deleted == ['documents/upload-test.pdf', 'database']


def test_blob_failure_keeps_document(monkeypatch):
    owner, _ = clients()
    class Connection:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, query, params):
            assert not query.startswith('DELETE')
            return self
        def fetchone(self): return (1, 'blob:documents/upload-test.pdf')
    monkeypatch.setattr(api, '_connect', Connection)
    def fail(_): raise OSError('storage unavailable')
    monkeypatch.setattr(blob, 'delete_blob', fail)
    assert owner.delete('/api/documents/upload-test', headers={'Origin': 'https://example.test'}).status_code == 502


def test_database_cascades_uploaded_document_deletion(monkeypatch, test_db_url):
    owner, other = clients()
    owner_hash = hashlib.sha256(owner.cookies.get(browser_identity.COOKIE).encode('ascii')).hexdigest()
    monkeypatch.setattr(api, '_connect', lambda: psycopg.connect(test_db_url))
    deleted = []
    monkeypatch.setattr(blob, 'delete_blob', deleted.append)
    slug = 'upload-deletion-test'
    headers = {'Origin': 'https://example.test'}
    try:
        with psycopg.connect(test_db_url) as conn:
            doc_id = conn.execute("INSERT INTO documents (slug, title, pdf_path, page_count, owner_hash, review_status) VALUES (%s, 'test', %s, 1, %s, 'approved') RETURNING id", (slug, f'blob:documents/{slug}.pdf', owner_hash)).fetchone()[0]
            conn.execute("INSERT INTO document_pages (document_id, page_no, text) VALUES (%s, 1, 'hello')", (doc_id,))
            conn.execute("INSERT INTO chunks (document_id, page_no, char_start, char_end, text, embedding) VALUES (%s, 1, 0, 5, 'hello', %s::vector)", (doc_id, '[' + ','.join(['0'] * 384) + ']'))
        assert other.delete(f'/api/documents/{slug}', headers=headers).status_code == 404
        assert owner.delete(f'/api/documents/{slug}', headers=headers).status_code == 200
        assert deleted == [f'documents/{slug}.pdf']
        with psycopg.connect(test_db_url) as conn:
            for table in ('documents', 'document_pages', 'chunks'):
                column = 'id' if table == 'documents' else 'document_id'
                assert conn.execute(f'SELECT count(*) FROM {table} WHERE {column} = %s', (doc_id,)).fetchone()[0] == 0
    finally:
        with psycopg.connect(test_db_url) as conn:
            conn.execute('DELETE FROM documents WHERE slug = %s', (slug,))
