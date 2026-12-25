#!/usr/bin/env bash
# Sets the superuser, app, migrator and Grafana role passwords from the
# environment.
#
# set_db_passwords (scripts/lib.sh) runs this inside dsv-db after the
# migrations, on every deploy and load, so a password changed in Key Vault
# replaces the old one.
set -euo pipefail

: "${POSTGRES_PASSWORD:?POSTGRES_PASSWORD must be set}"
: "${DSV_DB_APP_PASSWORD:?DSV_DB_APP_PASSWORD must be set}"
: "${DSV_DB_MIGRATOR_PASSWORD:?DSV_DB_MIGRATOR_PASSWORD must be set}"
: "${DSV_DB_GRAFANA_PASSWORD:?DSV_DB_GRAFANA_PASSWORD must be set}"

# \getenv reads each password from the environment, so none is in psql's
# arguments, which every user on the VM can see (ps).
# psql variables (:'name') quote the values, so any character is safe.
# The lock is apply_migrations' (scripts/lib.sh): a migration also alters
# dinesafe_grafana, and two changes to one role at once fail.
psql -q -1 -f - -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v superuser="$POSTGRES_USER" >/dev/null <<'EOSQL'
\getenv superuser_pw POSTGRES_PASSWORD
\getenv app_pw       DSV_DB_APP_PASSWORD
\getenv migrator_pw  DSV_DB_MIGRATOR_PASSWORD
\getenv grafana_pw   DSV_DB_GRAFANA_PASSWORD
SELECT pg_advisory_xact_lock(293455937613);
-- End the dashboard's queries and lock the role tables, so none of them can
-- change dinesafe_grafana at the same time. See migrations/004.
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
ALTER ROLE :"superuser"      PASSWORD :'superuser_pw';
ALTER ROLE dinesafe_app      PASSWORD :'app_pw';
ALTER ROLE dinesafe_migrator PASSWORD :'migrator_pw';
ALTER ROLE dinesafe_grafana  PASSWORD :'grafana_pw';
EOSQL
