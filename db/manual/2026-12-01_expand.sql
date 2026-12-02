-- 2026-12-01 expand: for a database created before src_311 and db/init/003 existed.
-- Fresh databases get the same tables from db/init. Apply this, then db/init/003_more_sources.sql:
--   cat db/manual/2026-12-01_expand.sql db/init/003_more_sources.sql | psql "$URL" -1 -v ON_ERROR_STOP=1
-- Then backfill: uv run python -m civ.sync 311 oath_hearings dob_now_permits dob_bis_permits
--   hpd_registrations hpd_registration_contacts
-- and only after Cube serves heat_complaints from src_311, run 2026-12-01_contract.sql.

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
