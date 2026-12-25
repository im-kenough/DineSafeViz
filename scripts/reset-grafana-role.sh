#!/usr/bin/env bash
# Puts the stored settings of Grafana's database role back if they changed.
# They hold the time limit for dashboard queries. dsv-grafana-role-reset.timer
# runs this every 5 minutes.
#
# Usage: scripts/reset-grafana-role.sh
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
cd "$REPO_DIR"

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
