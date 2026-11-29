-- Existing dashboards remain shared; new dashboards inherit conversation ownership.
ALTER TABLE dashboards ADD COLUMN IF NOT EXISTS owner_hash TEXT;
