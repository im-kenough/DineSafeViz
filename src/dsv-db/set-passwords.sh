#!/usr/bin/env bash
# Sets the superuser, app, migrator and Grafana role passwords from the
# environment.
#
# The Postgres image runs this once, after init.sql, when the data volume is
# empty. scripts/deploy.sh runs it again on every deploy, so a password changed
# in Key Vault replaces the old one.
set -euo pipefail

: "${POSTGRES_PASSWORD:?POSTGRES_PASSWORD must be set}"
: "${DSV_DB_APP_PASSWORD:?DSV_DB_APP_PASSWORD must be set}"
: "${DSV_DB_MIGRATOR_PASSWORD:?DSV_DB_MIGRATOR_PASSWORD must be set}"
: "${DSV_DB_GRAFANA_PASSWORD:?DSV_DB_GRAFANA_PASSWORD must be set}"

# psql variables (:'name') quote the values, so any character is safe.
# The lock is apply_migrations' (scripts/lib.sh): a migration also alters
# dinesafe_grafana, and two changes to one role at once fail.
psql -q -1 -f - -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v superuser="$POSTGRES_USER" \
  -v superuser_pw="$POSTGRES_PASSWORD" \
  -v app_pw="$DSV_DB_APP_PASSWORD" \
  -v migrator_pw="$DSV_DB_MIGRATOR_PASSWORD" \
  -v grafana_pw="$DSV_DB_GRAFANA_PASSWORD" >/dev/null <<'EOSQL'
SELECT pg_advisory_xact_lock(293455937613);
ALTER ROLE :"superuser"      PASSWORD :'superuser_pw';
ALTER ROLE dinesafe_app      PASSWORD :'app_pw';
ALTER ROLE dinesafe_migrator PASSWORD :'migrator_pw';
ALTER ROLE dinesafe_grafana  PASSWORD :'grafana_pw';
EOSQL
