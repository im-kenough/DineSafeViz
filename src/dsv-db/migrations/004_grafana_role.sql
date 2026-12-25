-- 004: dinesafe_grafana, a read-only role for Grafana's anonymous viewers, so
-- they no longer share dinesafe_app: they can't see the app's query text
-- (visitors' search terms) in pg_stat_activity or use up its connections.
-- Applied on every run like 001 to 003, so it must be idempotent.
--
-- New volumes: init.sql creates the role and set-passwords.sh sets its
-- password. Older volumes: this creates it with no password; set one once
-- with ALTER ROLE (see docs/ref/3-3-database.md).
-- Never grant it pg_read_all_stats or pg_monitor: they show other roles' queries.

-- Keeps any other change to the role from blocking the ALTER ROLEs below: ends
-- the dashboard's queries, and locks the two role tables until this transaction
-- ends. A dashboard that is loading right now needs a reload. set-passwords.sh
-- has the same block.
DO $$
BEGIN
    SET LOCAL lock_timeout = '1s';
    FOR attempt IN 1..30 LOOP
        PERFORM pg_stat_clear_snapshot();  -- see sessions opened since the last try
        PERFORM pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename = 'dinesafe_grafana';
        BEGIN
            LOCK TABLE pg_authid, pg_db_role_setting IN SHARE ROW EXCLUSIVE MODE;
            SET LOCAL lock_timeout = 0;
            RETURN;
        EXCEPTION WHEN lock_not_available OR deadlock_detected THEN
            NULL;  -- a new query got in first: try again
        END;
    END LOOP;
    RAISE EXCEPTION 'dinesafe_grafana is still being changed by a dashboard query';
END
$$;

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'dinesafe_grafana') THEN
        CREATE ROLE dinesafe_grafana WITH LOGIN;
    END IF;
END
$$;

-- A role can change its own stored settings, so clear them all first: those
-- for every database, then those for a single one. The SELECT writes one
-- ALTER ROLE per database that has any, and \gexec runs them.
ALTER ROLE dinesafe_grafana RESET ALL;
SELECT format('ALTER ROLE dinesafe_grafana IN DATABASE %I RESET ALL', datname)
FROM pg_db_role_setting JOIN pg_database ON pg_database.oid = setdatabase
WHERE setrole = 'dinesafe_grafana'::regrole \gexec

-- Limits the connections Grafana can hold: twice maxOpenConns in its
-- datasource.yml, because it opens new ones before the old ones have closed.
ALTER ROLE dinesafe_grafana CONNECTION LIMIT 10;
-- The default time limit for dashboard queries. nginx.conf and
-- scripts/reset-grafana-role.sh stop the ones that take longer.
ALTER ROLE dinesafe_grafana SET statement_timeout = '10s';

-- Let every role (PUBLIC) read the two tables, and give this role no rights of
-- its own. Then no change to its rights can break the dashboard, or block a
-- deploy or load. No other role gains anything: the app and the pipeline
-- already read both tables. Postgres lets PUBLIC connect to the database and use
-- the public schema by default.
GRANT SELECT ON TABLE inspections, load_log TO PUBLIC;
-- Older versions of this file granted these to the role itself.
REVOKE ALL ON TABLE inspections, load_log FROM dinesafe_grafana;
REVOKE ALL ON SCHEMA public FROM dinesafe_grafana;
DO $$
BEGIN
    -- Migrations don't get :"DBNAME", so name the database this way.
    EXECUTE format('REVOKE ALL ON DATABASE %I FROM dinesafe_grafana', current_database());
END
$$;
