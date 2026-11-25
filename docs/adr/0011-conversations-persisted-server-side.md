---
status: accepted
---

# Store conversations in Postgres; the server owns chat history

Conversations and messages are stored in Postgres, not in the browser. `/api/ask` loads earlier turns from the database by `conversation_id` instead of trusting history sent by the client. We're mocking up a real user workflow, and users won't accept losing a conversation because they cleared their browser or switched machines. Keeping history on the server also means each answer's cost (`messages.question_id` → `llm_calls`) can be added up per conversation. We considered browser storage (no backend work) and rejected it for those reasons.

## Consequences

- A question and its answer are saved together, after the answer succeeds, so a failed answer saves nothing. The conversation row is locked while a turn is saved, so turns answered at the same time can't interleave.
- Each assistant message stores the agent's full result (metric rows, passages, trace, cost) so citations still open after a reload. This uses more storage than text alone.
- **There are no users or authentication yet:** everyone who can reach the app can see, rename and delete every conversation. That's acceptable for team testing and must be fixed before any real user data is stored.
