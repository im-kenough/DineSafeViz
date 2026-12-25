#!/usr/bin/env bash
# Keeps Grafana's database role within its limits: ends dashboard queries that
# didn't stop in time, and puts the role's stored settings back if they changed.
# They hold the time limit for dashboard queries. dsv-grafana-role-reset.timer
# runs this every 5 minutes.
#
# Usage: scripts/reset-grafana-role.sh
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
cd "$REPO_DIR"

# A session this old is a query that kept running after nginx stopped waiting for
# it (30 seconds). It holds one of the few connections that all visitors share.
# Other sessions are never this old: Grafana replaces them after 1 second.
ended=$(db_psql -tA <<'SQL'
SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity
WHERE usename = 'dinesafe_grafana' AND backend_start < now() - interval '1 minute'
SQL
)
[[ $ended == 0 ]] || warn "ended $ended dashboard queries that didn't stop in time"

stored=$(db_psql -tA <<'SQL'
SELECT setdatabase, setconfig FROM pg_db_role_setting
WHERE setrole = 'dinesafe_grafana'::regrole
SQL
)
# What migration 004 sets: one setting, for every database (0).
[[ $stored != '0|{statement_timeout=10s}' ]] || exit 0

warn "the settings of dinesafe_grafana changed; putting them back"
# The lock is apply_migrations' (lib.sh), so a deploy or load takes turns.
db_psql -1 -c "SELECT pg_advisory_xact_lock(293455937613)" -f - \
  <src/dsv-db/migrations/004_grafana_role.sql >/dev/null
