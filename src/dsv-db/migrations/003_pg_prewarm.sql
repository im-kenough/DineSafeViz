-- 003: pg_prewarm, so scripts/deploy.sh can load the search data into memory
-- right after a load. Without it, the first searches on a small VM read from
-- disk and hit the app's statement timeout (HTTP 500).
-- Applied on every run like 001 and 002, so it must be idempotent.

-- Ships with the postgres image.
CREATE EXTENSION IF NOT EXISTS pg_prewarm;
