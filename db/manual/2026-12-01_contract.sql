-- 2026-12-01 contract: drop what nothing reads any more. Run only after 2026-12-01_expand.sql,
-- a full "311" backfill, and a check that Cube's heat_complaints counts match src_311_heat.
-- Neon backup taken first: branch backup-pre-cleanup-2026-12-01.
--   psql "$URL" -1 -v ON_ERROR_STOP=1 -f db/manual/2026-12-01_contract.sql

-- Replaced by src_311 (heat is now WHERE complaint_type = 'HEAT/HOT WATER').
DROP TABLE IF EXISTS src_311_heat;
DELETE FROM sync_state WHERE dataset = '311_heat';

-- Legacy flat model (pipeline/, db/schema.sql), replaced by the src_* tables and chunks.
-- Raw CSVs remain in the team Google Drive folder.
DROP TABLE IF EXISTS events;
DROP TABLE IF EXISTS properties;
DROP TABLE IF EXISTS document_chunks;
