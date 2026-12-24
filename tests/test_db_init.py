"""init.sql, the migrations, and set-passwords.sh in the real Postgres image."""
import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from db_helpers import (
    APP_PW, DB_DIR, GRAFANA_PW, MIGRATOR_PW, ROLE_PASSWORDS, connect, container_ip, docker, migrate, migrated_db, psql, run_migration, start_db,
    wait_ready,
)
from helpers import host_env, run

SET_PASSWORDS = DB_DIR / "set-passwords.sh"


def login(name, user, password, sql="SELECT 1"):
    return psql(name, sql, user=user, password=password)


@pytest.fixture
def db():
    names = []

    def _start(env):
        name = start_db(env)
        names.append(name)
        return name

    yield _start
    for name in names:
        docker("rm", "-f", "-v", name, check=False)  # -v: and its data volume


@pytest.fixture(scope="module")
def own_db():
    """A migrated container for the tests that change roles, grants or the
    schema, so a regression they catch can't break other modules' tests on
    the shared ready_db."""
    with migrated_db() as name:
        yield name


def test_set_passwords_is_executable():
    # The Postgres entrypoint sources non-executable .sh files, which would
    # leak this script's `set -u` into the entrypoint.
    assert os.access(SET_PASSWORDS, os.X_OK)


def test_roles_get_passwords_from_environment(ready_db):
    assert login(ready_db, "dinesafe_app", APP_PW).returncode == 0
    assert login(ready_db, "dinesafe_migrator", MIGRATOR_PW).returncode == 0


def test_old_hardcoded_passwords_no_longer_work(ready_db):
    assert login(ready_db, "dinesafe_app", "dinesafe_app").returncode != 0
    assert login(ready_db, "dinesafe_migrator", "dinesafe_migrator").returncode != 0


def test_app_role_has_statement_timeout(ready_db):
    result = login(ready_db, "dinesafe_app", APP_PW, "SHOW statement_timeout")
    assert result.stdout.strip() == "10s"


def test_app_role_is_still_read_only(ready_db):
    result = login(
        ready_db, "dinesafe_app", APP_PW,
        "INSERT INTO inspections (establishment_name) VALUES ('x')",
    )
    assert result.returncode != 0
    assert "permission denied" in result.stderr


@pytest.mark.parametrize("missing", [
    "DSV_DB_APP_PASSWORD", "DSV_DB_MIGRATOR_PASSWORD", "DSV_DB_GRAFANA_PASSWORD",
])
def test_init_fails_when_a_password_is_unset(db, missing):
    env = dict(ROLE_PASSWORDS)
    del env[missing]
    name = db(env)
    assert wait_ready(name) is False
    logs = docker("logs", name)
    assert missing in logs.stdout + logs.stderr


# The image's init runs init.sql and set-passwords.sh only. Migrations come
# from apply_migrations in scripts/lib.sh, which deploy.sh and every
# pipeline.sh load run first.
def test_new_volume_waits_for_a_migration(db):
    name = db(ROLE_PASSWORDS)
    assert wait_ready(name), docker("logs", name).stderr
    assert "load_log" in psql(name, "SELECT count(*) FROM load_log").stderr
    assert migrate(name).returncode == 0
    result = login(name, "dinesafe_migrator", MIGRATOR_PW, "SELECT count(*) FROM load_log")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "0"


def test_migration_runs_again_without_errors(own_db):
    for _ in range(2):
        result = migrate(own_db)
        assert result.returncode == 0, result.stderr


# Each file is one transaction: a failure part-way leaves no REVOKE without
# its GRANT, so a load running alongside sees the old grants or the new ones.
def test_failed_migration_rolls_back_the_whole_file(own_db):
    result = run_migration(
        own_db, "REVOKE ALL ON TABLE load_log FROM dinesafe_migrator; SELECT 1/0;"
    )
    assert result.returncode != 0
    result = login(own_db, "dinesafe_migrator", MIGRATOR_PW, "SELECT count(*) FROM load_log")
    assert result.returncode == 0, result.stderr


# A deploy and the pipeline timer can migrate at once. Without a lock, two
# concurrent GRANTs on one table fail with "tuple concurrently updated".
def test_concurrent_migrations_all_succeed(own_db):
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: migrate(own_db), range(12)))
    assert [r.stderr for r in results if r.returncode != 0] == []


def test_migrator_can_load(ready_db):
    sql = (
        "BEGIN;"
        "INSERT INTO inspections (establishment_name) VALUES ('x');"
        "DELETE FROM inspections WHERE establishment_name = 'x';"
        "INSERT INTO load_log (kind, recent_path, rows_deleted, rows_inserted)"
        " VALUES ('seed', 'recent/t/Dinesafe.csv', 0, 1);"
        "ROLLBACK;"
    )
    result = login(ready_db, "dinesafe_migrator", MIGRATOR_PW, sql)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("sql", [
    "CREATE TABLE sneaky (id int)",
    "TRUNCATE inspections",
    "DROP TABLE load_log",
    "UPDATE inspections SET severity = 'x'",
])
def test_migrator_can_do_nothing_else(own_db, sql):
    result = login(own_db, "dinesafe_migrator", MIGRATOR_PW, sql)
    assert result.returncode != 0
    assert "permission denied" in result.stderr or "must be owner" in result.stderr


def test_app_can_read_load_log_but_not_write(ready_db):
    assert login(ready_db, "dinesafe_app", APP_PW, "SELECT count(*) FROM load_log").returncode == 0
    result = login(ready_db, "dinesafe_app", APP_PW, "DELETE FROM load_log")
    assert "permission denied" in result.stderr


def test_pg_trgm_is_installed(ready_db):
    result = psql(ready_db, "SELECT extname FROM pg_extension WHERE extname = 'pg_trgm'")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "pg_trgm"


# The test table is tiny, so sequential scans are turned off to see which
# index the planner picks for each of the app's lookups.
@pytest.mark.parametrize("where, index", [
    ("establishment_name ILIKE '%pizza%'", "inspections_establishment_name_trgm_idx"),
    ("establishment_address ILIKE '%queen%'", "inspections_establishment_address_trgm_idx"),
    ("establishment_id = '001Vo000013QjdPIAS'", "inspections_establishment_id_idx"),
])
def test_app_role_lookups_use_search_indexes(ready_db, where, index):
    sql = f"SET enable_seqscan = off; EXPLAIN SELECT id FROM inspections WHERE {where}"
    result = login(ready_db, "dinesafe_app", APP_PW, sql)
    assert result.returncode == 0, result.stderr
    assert index in result.stdout


# Grafana's anonymous viewers query as dinesafe_grafana, not dinesafe_app.
@pytest.mark.parametrize("table", ["inspections", "load_log"])
def test_grafana_role_can_read(ready_db, table):
    result = login(ready_db, "dinesafe_grafana", GRAFANA_PW, f"SELECT count(*) FROM {table}")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("sql", [
    "INSERT INTO inspections (establishment_name) VALUES ('x')",
    "UPDATE inspections SET severity = 'x'",
    "DELETE FROM load_log",
    "CREATE TABLE sneaky (id int)",
    # Postgres lets every role do these unless migrations/005 takes them away.
    "CREATE TEMP TABLE inspections (id int)",
    "SELECT pg_advisory_lock(1)",
    "SELECT pg_try_advisory_xact_lock_shared(1)",
    "SELECT lo_create(0)",
    "SELECT lo_from_bytea(0, 'x')",
])
def test_grafana_role_can_do_nothing_else(ready_db, sql):
    result = login(ready_db, "dinesafe_grafana", GRAFANA_PW, sql)
    assert result.returncode != 0
    assert "permission denied" in result.stderr


def test_grafana_role_limits(ready_db):
    result = psql(
        ready_db,
        "SELECT rolconfig, rolconnlimit FROM pg_roles WHERE rolname = 'dinesafe_grafana'",
    )
    assert result.stdout.strip() == "{statement_timeout=10s}|5"


# A role can change its own stored settings, for every database or just this one.
def test_migrations_clear_settings_the_grafana_role_stored(own_db):
    for sql in (
        "ALTER ROLE dinesafe_grafana SET search_path = 'nowhere'",
        "ALTER ROLE dinesafe_grafana SET statement_timeout = 0",
        "ALTER ROLE dinesafe_grafana IN DATABASE dinesafe SET statement_timeout = 0",
    ):
        result = login(own_db, "dinesafe_grafana", GRAFANA_PW, sql)
        assert result.returncode == 0, result.stderr
    assert migrate(own_db).returncode == 0
    result = psql(own_db, "SELECT setconfig FROM pg_db_role_setting WHERE setrole = 'dinesafe_grafana'::regrole")
    assert result.stdout.strip() == "{statement_timeout=10s}"


# A role can also change its own password. pg_hba.conf lets Grafana's address
# in without one, so that can't break the dashboard.
def test_vm_pg_hba_needs_no_password_from_grafana_only(db):
    name = db(ROLE_PASSWORDS)
    assert wait_ready(name), docker("logs", name).stderr
    # psql() connects from the container's own address: use it as Grafana's.
    hba = (DB_DIR / "pg_hba.conf").read_text()
    assert "172.30.10.30/32" in hba
    hba = hba.replace("172.30.10.30/32", f"{container_ip(name)}/32")
    write = run(["docker", "exec", "-i", name, "sh", "-c", 'cat >"$PGDATA/pg_hba.conf"'], host_env(), input=hba)
    assert write.returncode == 0, write.stderr
    docker("restart", name)
    container_ip.cache_clear()  # a restart can change the address
    assert wait_ready(name), docker("logs", name).stderr
    assert login(name, "dinesafe_grafana", "not-the-password").returncode == 0
    for role in ("dinesafe_app", "dinesafe_migrator", "test_superuser"):
        assert login(name, role, "not-the-password").returncode != 0
    assert login(name, "dinesafe_app", APP_PW).returncode == 0


# Visitors' search terms are in the app's query text.
def test_grafana_role_cannot_see_app_query_text(ready_db):
    app = connect(ready_db, "dinesafe_app", APP_PW)
    try:
        with app.cursor() as cur:
            cur.execute("SELECT pg_backend_pid()")
            pid = cur.fetchone()[0]
            cur.execute("SELECT 'secret-search-term'")
        result = login(
            ready_db, "dinesafe_grafana", GRAFANA_PW,
            f"SELECT coalesce(query, 'NULL') FROM pg_stat_activity WHERE pid = {pid}",
        )
    finally:
        app.close()
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() in ("<insufficient privilege>", "NULL")


# Existing volumes: init.sql made no grafana role, and 004 runs on every deploy.
def test_grafana_migration_creates_role_on_old_db(own_db):
    assert psql(own_db, "DROP OWNED BY dinesafe_grafana; DROP ROLE dinesafe_grafana").returncode == 0
    for _ in range(2):
        result = migrate(own_db)
        assert result.returncode == 0, result.stderr
    result = psql(own_db, "ALTER ROLE dinesafe_grafana PASSWORD 'new-pw'")
    assert result.returncode == 0, result.stderr
    result = login(own_db, "dinesafe_grafana", "new-pw", "SELECT count(*) FROM load_log")
    assert result.returncode == 0, result.stderr


def test_set_passwords_rotates_them_on_a_running_database(db):
    """deploy.sh pipes the script in on every deploy, so a password changed in
    Key Vault replaces the old one, the superuser's included."""
    name = db(ROLE_PASSWORDS)
    wait_ready(name)
    new = {"POSTGRES_PASSWORD": "new-super", "DSV_DB_APP_PASSWORD": "new'app$",
           "DSV_DB_MIGRATOR_PASSWORD": "new-migrator", "DSV_DB_GRAFANA_PASSWORD": "new-grafana"}
    flags = [flag for key, value in new.items() for flag in ("-e", f"{key}={value}")]
    result = run(["docker", "exec", "-i", *flags, name, "bash", "-s"], host_env(), input=SET_PASSWORDS.read_text())
    assert result.returncode == 0, result.stderr
    for role, old, key in [("test_superuser", "superpw", "POSTGRES_PASSWORD"),
                           ("dinesafe_app", APP_PW, "DSV_DB_APP_PASSWORD"),
                           ("dinesafe_migrator", MIGRATOR_PW, "DSV_DB_MIGRATOR_PASSWORD"),
                           ("dinesafe_grafana", GRAFANA_PW, "DSV_DB_GRAFANA_PASSWORD")]:
        assert login(name, role, new[key]).returncode == 0, role
        assert login(name, role, old).returncode != 0, role
