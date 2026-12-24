-- 004: dinesafe_grafana, a read-only role for Grafana's anonymous viewers, so
-- they no longer share dinesafe_app: they can't see the app's query text
-- (visitors' search terms) in pg_stat_activity or use up its connections.
-- Applied on every run like 001 to 003, so it must be idempotent.
--
-- New volumes: init.sql creates the role and set-passwords.sh sets its
-- password. Older volumes: this creates it with no password; set one once
-- with ALTER ROLE (see docs/ref/3-3-database.md).
-- Never grant it pg_read_all_stats or pg_monitor: they show other roles' queries.

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'dinesafe_grafana') THEN
        CREATE ROLE dinesafe_grafana WITH LOGIN;
    END IF;
    -- Migrations don't get :"DBNAME", so name the database this way.
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO dinesafe_grafana', current_database());
END
$$;

-- A role can change its own stored settings, so clear them all first: those
-- for every database, and those for this one, which take priority.
ALTER ROLE dinesafe_grafana RESET ALL;
DO $$
BEGIN
    EXECUTE format('ALTER ROLE dinesafe_grafana IN DATABASE %I RESET ALL', current_database());
END
$$;

-- Caps every dashboard query and the connections Grafana can hold.
ALTER ROLE dinesafe_grafana CONNECTION LIMIT 5;
ALTER ROLE dinesafe_grafana SET statement_timeout = '10s';

GRANT USAGE  ON SCHEMA public                  TO dinesafe_grafana;
GRANT SELECT ON TABLE inspections, load_log    TO dinesafe_grafana;
