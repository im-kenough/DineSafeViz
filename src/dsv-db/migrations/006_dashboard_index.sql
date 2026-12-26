-- 006: covering index for the inspections dashboard's top four panels and its
-- establishment type charts
-- (src/dsv-analytics/provisioning/dashboards/dinesafe.json). Over 15 years
-- they read most of the table and passed the 10s statement_timeout. Like 001
-- to 005, this is applied on every run, so it must be idempotent.
--
-- apply_migrations runs each file in one transaction, so CREATE INDEX can't be
-- CONCURRENTLY. The first run takes a few seconds and blocks writes, and the
-- drop blocks reads for a moment. Later runs are no-ops.

-- Wait for a running load (pipeline.py's LOAD_LOCK). Otherwise the drop at the end
-- could deadlock with it, and make readers queue until it ends.
SELECT pg_advisory_xact_lock(293455937709);

-- It holds every column those queries read, so Postgres never opens the table
-- for rows VACUUM has marked visible to everyone.
CREATE INDEX IF NOT EXISTS inspections_dashboard_idx
    ON inspections (inspection_date, establishment_id, establishment_status, establishment_type);

-- Drop the indexes that nothing uses any more, once: the one that the index above
-- replaces, and two for search, which reads establishment_search (007) now. Those
-- two doubled the time of every load.
--
-- A drop waits for every query on the table, and new readers queue behind it. So
-- end the dashboard's queries, as in 004, and wait only 1 second at a time.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT FROM pg_indexes WHERE indexname IN (
            'inspections_date_establishment_status_idx',
            'inspections_establishment_name_trgm_idx',
            'inspections_establishment_address_trgm_idx')
    ) THEN
        RETURN;
    END IF;
    SET LOCAL lock_timeout = '1s';
    FOR attempt IN 1..30 LOOP
        PERFORM pg_stat_clear_snapshot();  -- see sessions opened since the last try
        PERFORM pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename = 'dinesafe_grafana';
        BEGIN
            DROP INDEX IF EXISTS inspections_date_establishment_status_idx,
                inspections_establishment_name_trgm_idx, inspections_establishment_address_trgm_idx;
            RETURN;
        EXCEPTION WHEN lock_not_available OR deadlock_detected THEN
            NULL;  -- a query is still reading the table: try again
        END;
    END LOOP;
    RAISE EXCEPTION 'could not drop the old indexes: queries keep reading inspections';
END
$$;
