
-- ============================================================
-- Civ Memory - PostgreSQL Database Setup
-- Team 718 | Queens NYC Data Integration
-- ============================================================

-- Before running:
-- 1. Create a PostgreSQL database named civ_memory.
-- 2. Connect to that database in pgAdmin.
-- 3. Run the CREATE TABLE statements below.


-- ============================================================
-- 1. CREATE TABLES
-- ============================================================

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


-- ============================================================
-- 2. IMPORT DATA
-- ============================================================

-- Import the following CSV files using pgAdmin:
--
-- 1. civ_memory_properties_sql.csv -> properties
-- 2. civ_memory_events_sql.csv     -> events
--
-- Settings:
-- Format: CSV
-- Header: Yes
-- Encoding: UTF8
-- Delimiter: ,
--
-- IMPORTANT:
-- Import properties BEFORE events because events.bbl
-- references properties.bbl.
--
-- Do not import the auto-generated events.id column.
-- Map CSV columns to the corresponding database columns.


-- ============================================================
-- 3. VERIFY IMPORTS
-- ============================================================

SELECT COUNT(*) AS total_properties
FROM properties;

SELECT COUNT(*) AS total_events
FROM events;


-- ============================================================
-- 4. CROSS-AGENCY QUERY
-- ============================================================

-- Retrieve historical events for one property.

SELECT
    p.bbl,
    p.address,
    e.event_date,
    e.source,
    e.event_type,
    e.description,
    e.status
FROM events e
JOIN properties p
    ON e.bbl = p.bbl
WHERE e.bbl = '4000067501'
ORDER BY e.event_date ASC;


-- ============================================================
-- 5. AGENCY DISTRIBUTION
-- ============================================================

SELECT
    source,
    COUNT(*) AS event_count
FROM events
GROUP BY source
ORDER BY event_count DESC;


-- ============================================================
-- 6. CROSS-AGENCY PROPERTY OVERLAP
-- ============================================================

-- Count properties with records from multiple agencies.

SELECT
    bbl,
    COUNT(DISTINCT source) AS agency_count,
    COUNT(*) AS total_events
FROM events
WHERE bbl IS NOT NULL
GROUP BY bbl
HAVING COUNT(DISTINCT source) > 1
ORDER BY agency_count DESC, total_events DESC
LIMIT 20;
