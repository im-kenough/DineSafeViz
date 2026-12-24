-- 005: take away rights that Postgres gives every role by default, so the
-- read-only roles can't create temporary tables, store large objects, or hold
-- the advisory locks that deploys and loads wait for.
-- Applied on every run like 001 to 004, so it must be idempotent.

DO $$
DECLARE
    func regprocedure;
BEGIN
    EXECUTE format('REVOKE TEMPORARY ON DATABASE %I FROM PUBLIC', current_database());
    FOR func IN
        SELECT oid::regprocedure FROM pg_proc
        WHERE pronamespace = 'pg_catalog'::regnamespace
          AND proname ~ '^(pg_(try_)?advisory_|lo_|lowrite$|loread$)'
    LOOP
        EXECUTE format('REVOKE EXECUTE ON FUNCTION %s FROM PUBLIC', func);
    END LOOP;
END
$$;

-- pipeline.py's load() takes LOAD_LOCK with the first one. The other two let
-- tests/test_pipeline_load.py hold that lock.
GRANT EXECUTE ON FUNCTION pg_advisory_xact_lock(bigint), pg_advisory_lock(bigint),
    pg_advisory_unlock(bigint) TO dinesafe_migrator;
