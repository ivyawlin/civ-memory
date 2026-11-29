"""End-to-end authorization checks against the isolated test database."""
import uuid

import psycopg
from fastapi.testclient import TestClient

from civ import api, browser_identity, tools


def test_pending_document_and_new_chat_are_private(monkeypatch, test_db_url):
    owner = TestClient(api.app, base_url="https://example.test")
    other = TestClient(api.app, base_url="https://example.test")
    owner.get('/documents')
    other.get('/documents')
    owner_token = owner.cookies.get(browser_identity.COOKIE)
    import hashlib
    owner_hash = hashlib.sha256(owner_token.encode('ascii')).hexdigest()
    slug = 'test-private-' + uuid.uuid4().hex
    cid = None
    monkeypatch.setattr(api.agent, 'ask', lambda question, history=None, owner_hash=None: {
        'question_id': 'test', 'answer': 'private answer', 'metrics': {}, 'passages': {}, 'trace': [], 'cost': {}})
    try:
        with psycopg.connect(test_db_url) as conn:
            conn.execute("""INSERT INTO documents (slug, title, pdf_path, page_count, review_status, owner_hash)
                         VALUES (%s, 'private', 'blob:test', 1, 'pending', %s)""", (slug, owner_hash))
        assert slug in [d['slug'] for d in owner.get('/api/documents').json()]
        assert slug not in [d['slug'] for d in other.get('/api/documents').json()]
        assert other.get('/pdf/' + slug).status_code == 404
        response = owner.post('/api/ask', json={'question': 'private question'})
        assert response.status_code == 200
        cid = response.json()['conversation_id']
        assert other.get('/api/conversations/' + cid).status_code == 404
        assert cid not in [c['id'] for c in other.get('/api/conversations').json()]
        assert other.patch('/api/conversations/' + cid, json={'title': 'changed'}).status_code == 404
        assert other.delete('/api/conversations/' + cid).status_code == 404
    finally:
        with psycopg.connect(test_db_url) as conn:
            if cid: conn.execute('DELETE FROM conversations WHERE id = %s', (cid,))
            conn.execute('DELETE FROM documents WHERE slug = %s', (slug,))


def test_pending_search_only_visible_to_uploader_until_approved(monkeypatch, test_db_url):
    slug = 'test-search-private-' + uuid.uuid4().hex
    owner_hash = 'a' * 64
    vector = [1.0] + [0.0] * 383
    monkeypatch.setattr(tools, 'embed_query', lambda _: vector)
    try:
        with psycopg.connect(test_db_url) as conn:
            doc_id = conn.execute("""INSERT INTO documents (slug, title, pdf_path, page_count, review_status, owner_hash)
                VALUES (%s, 'private test', 'blob:test', 1, 'pending', %s) RETURNING id""", (slug, owner_hash)).fetchone()[0]
            conn.execute("INSERT INTO document_pages (document_id, page_no, text) VALUES (%s, 1, 'unique private text')", (doc_id,))
            conn.execute("""INSERT INTO chunks (document_id, page_no, char_start, char_end, text, embedding)
                VALUES (%s, 1, 0, 19, 'unique private text', %s::vector)""", (doc_id, tools.to_pgvector(vector)))
        with psycopg.connect(test_db_url) as conn:
            own = tools.search_documents(conn, 'unique private text', k=10, owner_hash=owner_hash)['passages']
            other = tools.search_documents(conn, 'unique private text', k=10, owner_hash='b' * 64)['passages']
            assert slug in [p['slug'] for p in own]
            assert slug not in [p['slug'] for p in other]
            conn.execute("UPDATE documents SET review_status = 'approved' WHERE id = %s", (doc_id,))
            approved = tools.search_documents(conn, 'unique private text', k=10, owner_hash='b' * 64)['passages']
            assert slug in [p['slug'] for p in approved]
    finally:
        with psycopg.connect(test_db_url) as conn:
            conn.execute('DELETE FROM documents WHERE slug = %s', (slug,))


def test_private_dashboard_rejects_other_browsers(test_db_url):
    owner = TestClient(api.app, base_url='https://example.test')
    other = TestClient(api.app, base_url='https://example.test')
    owner.get('/'); other.get('/')
    import hashlib
    owner_hash = hashlib.sha256(owner.cookies.get(browser_identity.COOKIE).encode('ascii')).hexdigest()
    with psycopg.connect(test_db_url) as conn:
        dashboard_id = conn.execute("INSERT INTO dashboards (issue_title, owner_hash) VALUES ('private test', %s) RETURNING id", (owner_hash,)).fetchone()[0]
        component_id = conn.execute("""INSERT INTO dashboard_components (dashboard_id, position, kind, title, spec, layout)
            VALUES (%s, 0, 'prompt', 'private', '{}'::jsonb, '{}'::jsonb) RETURNING id""", (dashboard_id,)).fetchone()[0]
    try:
        assert owner.get('/api/dashboards/' + dashboard_id).status_code == 200
        assert dashboard_id not in [d['id'] for d in other.get('/api/dashboards').json()]
        assert other.get('/api/dashboards/' + dashboard_id).status_code == 404
        assert other.delete('/api/dashboards/' + dashboard_id).status_code == 404
        assert other.post(f'/api/components/{component_id}/refresh').status_code == 404
    finally:
        with psycopg.connect(test_db_url) as conn:
            conn.execute('DELETE FROM dashboards WHERE id = %s', (dashboard_id,))
