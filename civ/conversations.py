"""Saved conversations (tables `conversations` and `messages`).

Functions take an open connection and never commit; the caller owns the transaction.
There are no users yet, so every conversation is visible to everyone (auth: tracked issue).
"""
import json
from typing import List, Optional

from psycopg.types.json import Jsonb

TITLE_CHARS = 60


def _jsonb(value) -> Jsonb:
    return Jsonb(value, dumps=lambda v: json.dumps(v, default=str))  # datetimes, Decimals


def title_from(question: str) -> str:
    """First line of the first question, cut at a word boundary."""
    line = " ".join(question.split())
    if len(line) <= TITLE_CHARS:
        return line or "New conversation"
    cut = line[:TITLE_CHARS].rsplit(" ", 1)[0] or line[:TITLE_CHARS]
    return cut + "…"


def create(conn, first_question: str, owner_hash: Optional[str] = None) -> str:
    return conn.execute("INSERT INTO conversations (title, owner_hash) VALUES (%s, %s) RETURNING id",
                        (title_from(first_question), owner_hash)).fetchone()[0]


def exists(conn, conversation_id: str) -> bool:
    return conn.execute("SELECT 1 FROM conversations WHERE id = %s",
                        (conversation_id,)).fetchone() is not None


def list_all(conn, owner_hash: Optional[str] = None) -> List[dict]:
    rows = conn.execute("""
        SELECT id, title, created_at, updated_at FROM conversations
        WHERE owner_hash IS NULL OR owner_hash = %s ORDER BY updated_at DESC, id
    """, (owner_hash,)).fetchall()
    return [dict(zip(["id", "title", "created_at", "updated_at"], r)) for r in rows]


def get(conn, conversation_id: str) -> Optional[dict]:
    row = conn.execute("SELECT id, title, created_at, updated_at FROM conversations WHERE id = %s",
                       (conversation_id,)).fetchone()
    if not row:
        return None
    msgs = conn.execute("""
        SELECT role, content, result FROM messages WHERE conversation_id = %s ORDER BY id
    """, (conversation_id,)).fetchall()
    return {**dict(zip(["id", "title", "created_at", "updated_at"], row)),
            "messages": [{"role": r, "content": c, "result": res} for r, c, res in msgs]}


def history(conn, conversation_id: str) -> List[dict]:
    """Earlier turns as the agent expects them: [{"role", "content"}], oldest first."""
    rows = conn.execute("SELECT role, content FROM messages WHERE conversation_id = %s ORDER BY id",
                        (conversation_id,)).fetchall()
    return [{"role": r, "content": c} for r, c in rows]


def append_turn(conn, conversation_id: str, question: str, result: dict) -> None:
    """Save a question and its answer together, so a failed answer saves nothing.
    Locks the conversation row first: two turns answered at once (e.g. two tabs) are saved
    one after the other, so their messages can't interleave as user, user, assistant, assistant."""
    conn.execute("SELECT 1 FROM conversations WHERE id = %s FOR UPDATE", (conversation_id,))
    conn.execute("INSERT INTO messages (conversation_id, role, content) VALUES (%s, 'user', %s)",
                 (conversation_id, question))
    conn.execute("""
        INSERT INTO messages (conversation_id, role, content, question_id, result)
        VALUES (%s, 'assistant', %s, %s, %s)
    """, (conversation_id, result.get("answer") or "", result.get("question_id"), _jsonb(result)))
    conn.execute("UPDATE conversations SET updated_at = now() WHERE id = %s", (conversation_id,))


def rename(conn, conversation_id: str, title: str) -> bool:
    title = " ".join(title.split())[:200] or "New conversation"
    return conn.execute("UPDATE conversations SET title = %s WHERE id = %s",
                        (title, conversation_id)).rowcount == 1


def delete(conn, conversation_id: str) -> bool:
    return conn.execute("DELETE FROM conversations WHERE id = %s", (conversation_id,)).rowcount == 1


def find_offer(conn, conversation_id: str, offer_id: str) -> Optional[dict]:
    """A dashboard offer the agent made in this conversation (an assistant message's
    result.offers), or None. Building a dashboard requires one, so the button can't be forged
    for a conversation that never offered it."""
    row = conn.execute("""
        SELECT o FROM messages m, jsonb_array_elements(m.result -> 'offers') o
        WHERE m.conversation_id = %s AND m.role = 'assistant' AND o ->> 'offer_id' = %s
        LIMIT 1
    """, (conversation_id, offer_id)).fetchone()
    return row[0] if row else None
