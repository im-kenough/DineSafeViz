-- 007: establishment_search, a small copy of the data that search (/search)
-- needs. Search used to read inspections, one row per infraction, and on a small
-- VM with a cold cache that took longer than the 10s statement_timeout. Like
-- 001 to 006, this is applied on every run, so it must be idempotent.
--
-- The first run also fills the table, which takes a few seconds.

-- One row for each name and address an establishment has had, so an old one still
-- finds it and words from two different rows don't match together. The columns
-- after postal_code sum up the whole establishment, the same on each of its rows.
CREATE TABLE IF NOT EXISTS establishment_search (
    establishment_id       TEXT NOT NULL,
    -- What search matches
    establishment_name     TEXT,
    establishment_address  TEXT,
    street                 TEXT,
    unit                   TEXT,
    postal_code            TEXT,
    -- What the results show
    latest_name            TEXT,
    latest_street          TEXT,
    latest_unit            TEXT,
    latest_status          TEXT,
    last_inspected         DATE NOT NULL,
    first_inspected        DATE NOT NULL,
    inspection_count       INTEGER NOT NULL,
    establishment_type     TEXT,
    latitude               DOUBLE PRECISION,  -- NULL if it has no usable coordinates
    longitude              DOUBLE PRECISION
);

-- Trigram indexes, as in 002.
CREATE INDEX IF NOT EXISTS establishment_search_name_trgm_idx
    ON establishment_search USING gin (establishment_name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS establishment_search_address_trgm_idx
    ON establishment_search USING gin (establishment_address gin_trgm_ops);

-- Fills the table from inspections. pipeline.py calls this in each load's
-- transaction, so searches see the old rows until the load commits.
-- plpgsql on purpose: Postgres doesn't tie it to inspections, so
-- pg_restore --clean (scripts/e2e.sh) can still drop that table.
CREATE OR REPLACE FUNCTION rebuild_establishment_search() RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    -- Two rebuilds take turns. Searches can still read.
    LOCK TABLE establishment_search IN SHARE ROW EXCLUSIVE MODE;
    DELETE FROM establishment_search;
    INSERT INTO establishment_search (
        establishment_id, establishment_name, establishment_address, street, unit, postal_code,
        latest_name, latest_street, latest_unit, latest_status, last_inspected,
        first_inspected, inspection_count, establishment_type, latitude, longitude
    )
    -- Rows with no inspection_date are skipped: they can't be the latest
    -- inspection, and the results can't show a missing date.
    WITH names AS (
        -- Inspections' own address holds "None" for each missing part. Join the
        -- real parts instead, so a search for "none" doesn't match them all.
        SELECT DISTINCT establishment_id, establishment_name,
               CONCAT_WS(' ', street, unit, postal_code) AS establishment_address,
               street, unit, postal_code
        FROM inspections
        WHERE inspection_date IS NOT NULL
    ),
    latest AS (
        SELECT DISTINCT ON (establishment_id)
               establishment_id, establishment_name, street, unit,
               establishment_status, inspection_date
        FROM inspections
        WHERE inspection_date IS NOT NULL
        ORDER BY establishment_id, inspection_date DESC, id DESC
    ),
    totals AS (
        SELECT establishment_id,
               MIN(inspection_date) AS first_inspected,
               COUNT(DISTINCT inspection_date) AS inspection_count,
               MAX(establishment_type) AS establishment_type
        FROM inspections
        GROUP BY establishment_id
    ),
    -- The newest row with coordinates. Postgres can store NaN and infinity, but
    -- the map can't show them.
    located AS (
        SELECT DISTINCT ON (establishment_id) establishment_id, latitude, longitude
        FROM inspections
        WHERE inspection_date IS NOT NULL
          AND latitude <> ALL ('{NaN,Infinity,-Infinity}'::float8[])
          AND longitude <> ALL ('{NaN,Infinity,-Infinity}'::float8[])
        ORDER BY establishment_id, inspection_date DESC, id DESC
    )
    SELECT names.*,
           latest.establishment_name, latest.street, latest.unit,
           latest.establishment_status, latest.inspection_date,
           totals.first_inspected, totals.inspection_count, totals.establishment_type,
           located.latitude, located.longitude
    FROM names
    JOIN latest USING (establishment_id)
    JOIN totals USING (establishment_id)
    LEFT JOIN located USING (establishment_id);
END
$$;

-- The same rights as in 001: the pipeline reads, inserts and deletes; the app reads.
REVOKE ALL ON TABLE establishment_search FROM dinesafe_migrator;
GRANT SELECT, INSERT, DELETE ON TABLE establishment_search TO dinesafe_migrator;
GRANT SELECT ON TABLE establishment_search TO dinesafe_app;

-- On the first run, fill the table from the data already loaded. Refill it once
-- if an older version of the function left "None" in its addresses.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM establishment_search) OR EXISTS (
        SELECT FROM establishment_search
        WHERE establishment_address IS DISTINCT FROM CONCAT_WS(' ', street, unit, postal_code)
    ) THEN
        PERFORM rebuild_establishment_search();
    END IF;
END
$$;
