-- 002: the trigram extension for restaurant search (/search), and the index for
-- the restaurant page (/establishment/<id>). Like 001, scripts/deploy.sh and
-- scripts/pipeline.sh apply this on every run, so every statement must be idempotent.
--
-- apply_migrations runs each file in one transaction, so CREATE INDEX can't be
-- CONCURRENTLY. The first run takes a few seconds and blocks writes, and the
-- drops block reads for a moment. Later runs are no-ops.

-- Wait for a running load (pipeline.py's LOAD_LOCK). Otherwise the drop at the end
-- could deadlock with it, and make readers queue until it ends.
SELECT pg_advisory_xact_lock(293455937709);

-- Ships with the postgres image. Trigram indexes let ILIKE '%word%' skip the
-- full-table scan.
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- The restaurant page reads all of a restaurant's rows by ID.
CREATE INDEX IF NOT EXISTS inspections_establishment_id_idx
    ON inspections (establishment_id);

-- Search reads establishment_search (007) now, so nothing uses these two, and
-- they doubled the time of every load. Keep the drops last: they block readers
-- until this transaction ends.
DROP INDEX IF EXISTS inspections_establishment_name_trgm_idx;
DROP INDEX IF EXISTS inspections_establishment_address_trgm_idx;
