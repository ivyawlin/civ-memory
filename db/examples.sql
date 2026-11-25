
-- ============================================================
-- Civ Memory - Example queries (schema lives in db/schema.sql)
-- Team 718 | Queens NYC Data Integration
-- ============================================================

-- Load order: db/schema.sql, then import data/civ_memory_properties_sql.csv
-- into properties, then data/civ_memory_events_sql.csv into events
-- (skip the events.id column).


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
