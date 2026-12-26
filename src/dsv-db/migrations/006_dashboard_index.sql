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

-- The index above replaces this older one. Keep the drop last, as in 002.
DROP INDEX IF EXISTS inspections_date_establishment_status_idx;
