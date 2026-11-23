-- Civ Memory schema (current: flat events table; to be replaced by per-dataset
-- versioned tables). Run against an existing `civ_memory` database:
--   psql civ_memory -f db/schema.sql

CREATE TABLE IF NOT EXISTS properties (
    bbl VARCHAR(10) PRIMARY KEY,
    address TEXT,
    borough TEXT,
    land_use TEXT,
    year_built NUMERIC,
    residential_units INTEGER,
    number_of_floors NUMERIC
);

CREATE TABLE IF NOT EXISTS events (
    id BIGSERIAL PRIMARY KEY,
    bbl VARCHAR(10) REFERENCES properties(bbl),
    event_date TIMESTAMP,
    source TEXT,
    event_type TEXT,
    description TEXT,
    record_id TEXT,
    status TEXT,
    expiration_date TIMESTAMP
);
