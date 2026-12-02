-- Civ Memory core schema. Loaded automatically by docker compose on first start.
-- Source tables keep only the latest version of each record (docs/adr/0001).
-- Source tables hold values as published; normalization (e.g. community district)
-- lives in the Cube model, so the same model works on a customer's read-only warehouse.

CREATE EXTENSION IF NOT EXISTS vector;

-- ---------------------------------------------------------------- sync
CREATE TABLE sync_state (
    dataset                 TEXT PRIMARY KEY,
    last_source_updated_at  TEXT,         -- max Socrata :updated_at seen (ISO string, used as a cursor)
    last_synced_at          TIMESTAMPTZ,  -- data-as-of shown with every number
    rows_upserted           BIGINT
);

-- ---------------------------------------------------------------- reference
-- PLUTO-style community district code: borough digit * 100 + district (Queens CD 1 = 401).
CREATE TABLE community_districts (
    cd       SMALLINT PRIMARY KEY,
    borough  TEXT NOT NULL,
    number   SMALLINT NOT NULL,
    name     TEXT NOT NULL
);

INSERT INTO community_districts (cd, borough, number, name) VALUES
    (401, 'Queens', 1,  'Astoria, Long Island City'),
    (402, 'Queens', 2,  'Sunnyside, Woodside'),
    (403, 'Queens', 3,  'Jackson Heights, East Elmhurst'),
    (404, 'Queens', 4,  'Elmhurst, Corona'),
    (405, 'Queens', 5,  'Ridgewood, Maspeth, Middle Village'),
    (406, 'Queens', 6,  'Forest Hills, Rego Park'),
    (407, 'Queens', 7,  'Flushing, Whitestone, College Point'),
    (408, 'Queens', 8,  'Fresh Meadows, Briarwood, Hillcrest'),
    (409, 'Queens', 9,  'Kew Gardens, Richmond Hill, Woodhaven'),
    (410, 'Queens', 10, 'Ozone Park, Howard Beach'),
    (411, 'Queens', 11, 'Bayside, Douglaston, Little Neck'),
    (412, 'Queens', 12, 'Jamaica, Hollis, St. Albans'),
    (413, 'Queens', 13, 'Queens Village, Cambria Heights, Rosedale'),
    (414, 'Queens', 14, 'The Rockaways');

-- ---------------------------------------------------------------- 311 (erm2-nwe9)
-- One table for the whole 311 dataset, as the city holds it; Cube cubes slice it by
-- complaint_type. Rows kept: Queens, the complaint types listed in civ/sync.py.
CREATE TABLE src_311 (
    unique_key              TEXT PRIMARY KEY,
    created_date            TIMESTAMP,
    closed_date             TIMESTAMP,
    agency                  TEXT,      -- e.g. HPD, DSNY, DOB
    complaint_type          TEXT,      -- e.g. HEAT/HOT WATER, Dirty Condition, Scaffold Safety
    status                  TEXT,
    descriptor              TEXT,      -- heat: where (ENTIRE BUILDING / APARTMENT ONLY)
    descriptor_2            TEXT,      -- heat: what (NO HEAT / NO HOT WATER / NO HEAT AND NO HOT WATER)
    location_type           TEXT,
    resolution_description  TEXT,
    community_board_raw     TEXT,      -- as published, e.g. '01 QUEENS'
    bbl                     VARCHAR(10),
    incident_address        TEXT,
    incident_zip            TEXT,
    council_district        TEXT,
    source_updated_at       TIMESTAMPTZ NOT NULL,  -- Socrata :updated_at
    synced_at               TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Every cube over this table filters on complaint_type. (No index on community_board_raw:
-- Cube's community_district dimension wraps it in an expression, so one would go unused.)
CREATE INDEX ON src_311 (complaint_type, created_date);
CREATE INDEX ON src_311 (bbl);

-- ---------------------------------------------------------------- HPD violations (wvxf-dwi5)
CREATE TABLE src_hpd_violations (
    violation_id            TEXT PRIMARY KEY,
    bbl                     VARCHAR(10),
    bin                     TEXT,
    inspection_date         TIMESTAMP,
    nov_issued_date         TIMESTAMP,
    class                   TEXT,      -- A non-hazardous, B hazardous, C immediately hazardous, I info
    nov_description         TEXT,
    current_status          TEXT,
    current_status_date     TIMESTAMP,
    violation_status        TEXT,      -- 'Open' / 'Close'
    community_board_raw     TEXT,      -- as published, e.g. '1'
    council_district        TEXT,
    address                 TEXT,
    zip                     TEXT,
    nta                     TEXT,
    source_updated_at       TIMESTAMPTZ NOT NULL,
    synced_at               TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ON src_hpd_violations (community_board_raw, inspection_date);
CREATE INDEX ON src_hpd_violations (bbl);

-- ---------------------------------------------------------------- PLUTO (64uk-42ks), Queens tax lots
CREATE TABLE src_pluto (
    bbl_raw            TEXT PRIMARY KEY,   -- as published, e.g. '4087860042.00000000'
    cd_raw             TEXT,               -- PLUTO-style community district, e.g. '401'
    units_res          TEXT,               -- residential units (numeric text as published)
    units_total        TEXT,
    address            TEXT,
    year_built         TEXT,
    num_floors         TEXT,
    source_updated_at  TIMESTAMPTZ NOT NULL,
    synced_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------- Census population (civ/census.py)
CREATE TABLE src_census_tract_pop (
    geoid       TEXT NOT NULL,           -- state + county + tract, e.g. '36081009500'
    source      TEXT NOT NULL,           -- dataset:variable, e.g. '2024/acs/acs5:B01003_001E', '2020/dec/pl:P1_001N'
    name        TEXT,
    population  INT NOT NULL,
    moe         INT,                     -- 90% margin of error (ACS only; NULL for decennial counts)
    synced_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (geoid, source)
);

-- NYC Planning tract -> NTA -> CDTA equivalency (hm78-6dwm)
CREATE TABLE src_tract_cdta (
    geoid              TEXT PRIMARY KEY,
    nta_code           TEXT,
    cdta_code          TEXT,
    cdta_type          TEXT,
    cdta_name          TEXT,
    source_updated_at  TIMESTAMPTZ NOT NULL,
    synced_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------- documents (docs/adr/0002)
CREATE TABLE documents (
    id           SERIAL PRIMARY KEY,
    slug         TEXT UNIQUE NOT NULL,   -- corpus id, e.g. 'hpd_15'; originals are 'hpd_15.source'
    kind         TEXT NOT NULL DEFAULT 'summary',  -- 'summary' (curated corpus) | 'source' (original)
    title        TEXT NOT NULL,
    category     TEXT,                   -- corpus folder ("lane" in the index)
    agency       TEXT,
    doc_type     TEXT,
    published_date DATE,
    publisher    TEXT,
    url          TEXT,                   -- original public source
    pdf_path     TEXT NOT NULL,          -- storage key; local path now, blob key later (issue #2)
    page_count   INT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'legacy' CHECK (review_status IN ('legacy', 'pending', 'approved')),
    reviewed_by TEXT,
    reviewed_at TIMESTAMPTZ,
    owner_hash TEXT,
    ingested_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Extracted text per page. Chunk offsets index into this text, so
-- chunks.text = substring(document_pages.text from char_start+1 for char_end-char_start).
CREATE TABLE document_pages (
    document_id  INT REFERENCES documents(id) ON DELETE CASCADE,
    page_no      INT,                    -- 1-based
    text         TEXT NOT NULL,
    PRIMARY KEY (document_id, page_no)
);

CREATE TABLE chunks (
    id           BIGSERIAL PRIMARY KEY,
    document_id  INT NOT NULL,
    page_no      INT NOT NULL,
    char_start   INT NOT NULL,
    char_end     INT NOT NULL,
    text         TEXT NOT NULL,
    embedding    vector(384) NOT NULL,   -- BAAI/bge-small-en-v1.5
    FOREIGN KEY (document_id, page_no) REFERENCES document_pages ON DELETE CASCADE,
    UNIQUE (document_id, page_no, char_start)
);
CREATE INDEX ON chunks USING hnsw (embedding vector_cosine_ops);

-- ---------------------------------------------------------------- model cost log
CREATE TABLE llm_calls (
    id                     BIGSERIAL PRIMARY KEY,
    at                     TIMESTAMPTZ NOT NULL DEFAULT now(),
    question_id            TEXT,
    model                  TEXT NOT NULL,
    input_tokens           INT,
    output_tokens          INT,
    provider_cost_usd      NUMERIC,     -- what OpenRouter reports (0 for free models)
    claude_equiv_cost_usd  NUMERIC      -- same tokens priced at the Claude reference model
);

-- One row per agent tool call; use it to tune agent.MAX_TOOL_CALLS.
-- A row with tool = 'circuit_breaker' means a question hit the limit.
CREATE TABLE tool_calls (
    id           BIGSERIAL PRIMARY KEY,
    at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    question_id  TEXT NOT NULL,
    seq          INT NOT NULL,          -- 1-based order within the question
    tool         TEXT NOT NULL,
    args         JSONB,
    ok           BOOLEAN NOT NULL,
    error        TEXT
);
CREATE INDEX ON tool_calls (question_id);

-- ---------------------------------------------------------------- conversations
-- Saved chats for the UI. No users yet: every conversation is visible to everyone who can
-- reach the app (auth is a tracked issue). An assistant message keeps the agent's full
-- result (metrics, passages, trace, cost) so citations still open when a chat is reloaded.
CREATE TABLE conversations (
    id          TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
    title       TEXT NOT NULL,
    owner_hash  TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ON conversations (updated_at DESC);

CREATE TABLE messages (
    id               BIGSERIAL PRIMARY KEY,
    conversation_id  TEXT NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    role             TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content          TEXT NOT NULL,
    question_id      TEXT,      -- assistant only: joins to llm_calls / tool_calls
    result           JSONB,     -- assistant only: the agent's full response
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ON messages (conversation_id, id);
