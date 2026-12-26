-- 002: the trigram extension for restaurant search (/search), and the index for
-- the restaurant page (/establishment/<id>). Like 001, scripts/deploy.sh and
-- scripts/pipeline.sh apply this on every run, so every statement must be idempotent.
--
-- apply_migrations runs each file in one transaction, so CREATE INDEX can't be
-- CONCURRENTLY. The first run takes a few seconds and blocks writes, not
-- reads. Later runs are no-ops.

-- Ships with the postgres image. Trigram indexes let ILIKE '%word%' skip the
-- full-table scan.
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- The restaurant page reads all of a restaurant's rows by ID.
CREATE INDEX IF NOT EXISTS inspections_establishment_id_idx
    ON inspections (establishment_id);
