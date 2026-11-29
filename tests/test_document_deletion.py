import time

import jwt
import psycopg
from fastapi.testclient import TestClient
from vercel.blob import sync as blob

from civ import api


def reviewer_client(monkeypatch):
    settings = {
        'REVIEW_GITHUB_CLIENT_ID': 'client', 'REVIEW_GITHUB_CLIENT_SECRET': 'secret',
        'REVIEW_SESSION_SECRET': 's' * 40, 'REVIEW_CALLBACK_URL': 'https://example.test/auth/github/callback',
        'REVIEW_GITHUB_USER_IDS': '123',
    }
    for key, value in settings.items():
        monkeypatch.setenv(key, value)
    client = TestClient(api.app, base_url='https://example.test')
    token = jwt.encode({'sub': '123', 'login': 'reviewer', 'iat': int(time.time()),
                        'exp': int(time.time()) + 60, 'aud': 'civ-review'},
                       settings['REVIEW_SESSION_SECRET'], algorithm='HS256')
    client.cookies.set('civ_review_session', token)
    return client


def test_delete_requires_reviewer_and_same_origin(monkeypatch):
    client = reviewer_client(monkeypatch)
    client.cookies.clear()
    assert client.delete('/api/documents/upload-test', headers={'Origin': 'https://example.test'}).status_code == 401
    client = reviewer_client(monkeypatch)
    assert client.delete('/api/documents/upload-test', headers={'Origin': 'https://other.test'}).status_code == 403


def test_legacy_documents_are_not_deleted(monkeypatch):
    client = reviewer_client(monkeypatch)
    class Connection:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, query, params): return self
        def fetchone(self): return (1, 'legacy/local.pdf')
    monkeypatch.setattr(api, '_connect', Connection)
    monkeypatch.setattr(blob, 'delete_blob', lambda _: (_ for _ in ()).throw(AssertionError('should not delete')))
    response = client.delete('/api/documents/legacy', headers={'Origin': 'https://example.test'})
    assert response.status_code == 400


def test_blob_error_preserves_database(monkeypatch):
    client = reviewer_client(monkeypatch)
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
    response = client.delete('/api/documents/upload-test', headers={'Origin': 'https://example.test'})
    assert response.status_code == 502


def test_deletes_uploaded_pdf_and_cascades_database(monkeypatch, test_db_url):
    client = reviewer_client(monkeypatch)
    deleted = []
    monkeypatch.setattr(blob, 'delete_blob', deleted.append)
    monkeypatch.setattr(api, '_connect', lambda: psycopg.connect(test_db_url))
    slug = 'upload-deletion-test'
    try:
        with psycopg.connect(test_db_url) as conn:
            doc_id = conn.execute("INSERT INTO documents (slug, title, pdf_path, page_count) VALUES (%s, 'test', %s, 1) RETURNING id", (slug, f'blob:documents/{slug}.pdf')).fetchone()[0]
            conn.execute("INSERT INTO document_pages (document_id, page_no, text) VALUES (%s, 1, 'hello')", (doc_id,))
            conn.execute("INSERT INTO chunks (document_id, page_no, char_start, char_end, text, embedding) VALUES (%s, 1, 0, 5, 'hello', %s::vector)", (doc_id, '[' + ','.join(['0'] * 384) + ']'))
        response = client.delete(f'/api/documents/{slug}', headers={'Origin': 'https://example.test'})
        assert response.status_code == 200
        assert deleted == [f'documents/{slug}.pdf']
        with psycopg.connect(test_db_url) as conn:
            for table in ('documents', 'document_pages', 'chunks'):
                column = 'id' if table == 'documents' else 'document_id'
                assert conn.execute(f'SELECT count(*) FROM {table} WHERE {column} = %s', (doc_id,)).fetchone()[0] == 0
    finally:
        with psycopg.connect(test_db_url) as conn:
            conn.execute('DELETE FROM documents WHERE slug = %s', (slug,))


def test_storage_failure_does_not_delete_database_record(monkeypatch, test_db_url):
    client = reviewer_client(monkeypatch)
    monkeypatch.setattr(api, '_connect', lambda: psycopg.connect(test_db_url))
    def fail(_):
        raise OSError('storage unavailable')
    monkeypatch.setattr(blob, 'delete_blob', fail)
    slug = 'upload-deletion-error-test'
    try:
        with psycopg.connect(test_db_url) as conn:
            conn.execute("INSERT INTO documents (slug, title, pdf_path, page_count) VALUES (%s, 'test', %s, 1)", (slug, f'blob:documents/{slug}.pdf'))
        assert client.delete(f'/api/documents/{slug}', headers={'Origin': 'https://example.test'}).status_code == 502
        with psycopg.connect(test_db_url) as conn:
            assert conn.execute('SELECT 1 FROM documents WHERE slug = %s', (slug,)).fetchone()
    finally:
        with psycopg.connect(test_db_url) as conn:
            conn.execute('DELETE FROM documents WHERE slug = %s', (slug,))
