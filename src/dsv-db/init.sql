-- Creates the roles and the inspections table in an empty database.
-- apply_migrations (scripts/lib.sh) runs this before the migrations, every
-- time, so it stops here if the database is already set up.
SELECT EXISTS (SELECT FROM pg_roles WHERE rolname = 'dinesafe_app') AS already_set_up \gset
\if :already_set_up
\quit
\endif

-- Passwords are set by set-passwords.sh, which runs after the migrations.
CREATE ROLE dinesafe_migrator WITH LOGIN;
CREATE ROLE dinesafe_app      WITH LOGIN;
-- Grafana's read-only role. Its grants are in migrations/004.
CREATE ROLE dinesafe_grafana  WITH LOGIN;

CREATE TABLE inspections (
    id                          SERIAL PRIMARY KEY,
    establishment_id            TEXT,
    inspection_id               TEXT,
    establishment_name          TEXT,
    establishment_type          TEXT,
    establishment_address       TEXT,
    infraction_details          TEXT,
    infraction_category         TEXT,
    inspection_date             DATE,
    severity                    TEXT,
    action                      TEXT,
    outcome                     TEXT,
    outcome_date                TEXT,
    amount_fined                TEXT,
    latitude                    DOUBLE PRECISION,
    longitude                   DOUBLE PRECISION,
    unique_id                   TEXT,
    establishment_status        TEXT,
    min_inspections_per_year    TEXT,
    -- Split from establishment_address at load by loader.py
    street                      TEXT,
    unit                        TEXT,
    postal_code                 TEXT
);

-- Every app, refresh, and Grafana query filters on inspection_date.
CREATE INDEX inspections_inspection_date_idx ON inspections (inspection_date);

-- apply_migrations runs this file through psql connected to $POSTGRES_DB, so
-- :"DBNAME" is that database, whatever DSV_DB_NAME is.
GRANT CONNECT ON DATABASE :"DBNAME" TO dinesafe_app;
GRANT USAGE   ON SCHEMA public       TO dinesafe_app;
GRANT SELECT ON TABLE inspections TO dinesafe_app; -- SELECT only: Flask app is read-only; dsv-pipeline writes as dinesafe_migrator

-- Caps every app and Grafana query, including anonymous Grafana API queries.
ALTER ROLE dinesafe_app SET statement_timeout = '10s';

-- Table and sequence grants for dinesafe_migrator are in migrations/001,
-- which deploy.sh and pipeline.sh apply before every load.
GRANT CONNECT ON DATABASE :"DBNAME" TO dinesafe_migrator;
GRANT USAGE   ON SCHEMA public       TO dinesafe_migrator;

-- Default privs must cover every role that creates tables: only the
-- bootstrap superuser, which runs init.sql and the migrations.
ALTER DEFAULT PRIVILEGES FOR ROLE CURRENT_USER
    IN SCHEMA public
    GRANT SELECT ON TABLES TO dinesafe_app;
