-- Dashboards that track an Issue (see CONTEXT.md). Apply to an existing database with
--   psql "$DATABASE_URL" -1 -v ON_ERROR_STOP=1 -f db/init/002_dashboards.sql
-- (dry-run on a throwaway Neon branch first; see CLAUDE.md).

-- No users yet: every dashboard is visible to everyone, like conversations.
CREATE TABLE dashboards (
    id               TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
    -- The agent's offer this dashboard was built from (messages.result -> 'offers').
    -- UNIQUE makes building idempotent: a double click or a retry returns the same dashboard.
    offer_id         TEXT UNIQUE,
    conversation_id  TEXT REFERENCES conversations (id) ON DELETE SET NULL,
    issue_title      TEXT NOT NULL,
    owner_hash       TEXT,
    draft_problems   JSONB NOT NULL DEFAULT '[]',  -- components the drafter proposed but failed validation
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- A Component stores its definition, never its output, so every refresh re-runs it the same way.
--   kind 'metric': spec = query_metrics arguments; a time window is stored as window_days
--                  and turned into dates at each refresh.
--   kind 'prompt': spec = {question, window_days | null, since | null}; the window is enforced
--                  on document search by the runner, not left to the model.
CREATE TABLE dashboard_components (
    id            BIGSERIAL PRIMARY KEY,
    dashboard_id  TEXT NOT NULL REFERENCES dashboards (id) ON DELETE CASCADE,
    position      INT NOT NULL,
    kind          TEXT NOT NULL CHECK (kind IN ('metric', 'prompt')),
    title         TEXT NOT NULL,
    spec          JSONB NOT NULL,
    layout        JSONB NOT NULL DEFAULT '{}',   -- e.g. {"chart": "line"}
    UNIQUE (dashboard_id, position)
);

-- One row per refresh attempt. A failed refresh is kept (ok = false) so the UI can say so while
-- still showing the last good snapshot; "what changed" compares the two latest good ones.
CREATE TABLE component_snapshots (
    id            BIGSERIAL PRIMARY KEY,
    component_id  BIGINT NOT NULL REFERENCES dashboard_components (id) ON DELETE CASCADE,
    refreshed_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    ok            BOOLEAN NOT NULL,
    result        JSONB,      -- metric: the query_metrics result; prompt: the agent's full result
    error         TEXT
);
CREATE INDEX ON component_snapshots (component_id, refreshed_at DESC);
