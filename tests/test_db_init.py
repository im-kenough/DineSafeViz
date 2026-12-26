"""init.sql, the migrations, and set-passwords.sh in the real Postgres image."""
import os
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import psycopg2
import pytest
import yaml

from db_helpers import (
    APP_PW, DB_DIR, GRAFANA_PW, MIGRATOR_PW, ROLE_PASSWORDS, SET_PASSWORDS, connect, container_ip, docker, migrate, migrated_db, psql, replace_inspections, run_migration, set_passwords,
    start_db, wait_ready,
)
from helpers import ROOT, host_env, run
from pipeline import LOAD_LOCK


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
def test_set_passwords_fails_when_one_is_empty(own_db, missing):
    result = set_passwords(own_db, {missing: ""})
    assert result.returncode != 0
    assert missing in result.stderr


# Every user on the VM can read a process's arguments (ps, /proc/<pid>/cmdline).
def test_set_passwords_keeps_them_off_the_command_line(tmp_path):
    fake = tmp_path / "psql"
    fake.write_text('#!/bin/sh\necho "$*" >"$FAKE_LOG"\n')
    fake.chmod(0o755)
    log = tmp_path / "log"
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "FAKE_LOG": str(log),
           "POSTGRES_USER": "test_superuser", "POSTGRES_DB": "dinesafe", "POSTGRES_PASSWORD": "superpw"}
    result = run(["bash", "-s"], env | ROLE_PASSWORDS, input=SET_PASSWORDS.read_text())
    assert result.returncode == 0, result.stderr
    args = log.read_text()
    assert "--dbname dinesafe" in args
    for password in ("superpw", *ROLE_PASSWORDS.values()):
        assert password not in args


# The image creates an empty database and runs no init scripts. init.sql and the
# migrations build it, and nobody can log in before set-passwords.sh.
def test_new_roles_cannot_log_in_without_a_password(db):
    name = db(ROLE_PASSWORDS)
    assert wait_ready(name), docker("logs", name).stderr
    assert migrate(name).returncode == 0
    assert login(name, "dinesafe_migrator", MIGRATOR_PW).returncode != 0
    assert set_passwords(name).returncode == 0
    result = login(name, "dinesafe_migrator", MIGRATOR_PW, "SELECT count(*) FROM load_log")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "0"


def test_migration_runs_again_without_errors(own_db):
    for _ in range(2):
        result = migrate(own_db)
        assert result.returncode == 0, result.stderr


def search_rows(name):
    """Every establishment_search row. xmin changes when a row is written again."""
    result = psql(name, "SELECT xmin, s.* FROM establishment_search s ORDER BY s::text")
    assert result.returncode == 0, result.stderr
    return result.stdout.splitlines()


# The first deploy of 007 has data to search but no load to fill the table.
def test_migration_fills_an_empty_search_table_once(own_db):
    replace_inspections(
        own_db, ["establishment_id", "establishment_name", "inspection_date"],
        [("001Vo000013QCELIA4", "PIZZA PIZZA", "2026-10-03"), ("001Vo000013QltRIAS", "DOMINO'S PIZZA", "2026-01-05")],
    )
    assert psql(own_db, "DELETE FROM establishment_search").returncode == 0
    assert migrate(own_db).returncode == 0
    filled = search_rows(own_db)
    assert len(filled) == 2
    assert migrate(own_db).returncode == 0
    assert search_rows(own_db) == filled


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
    "TRUNCATE establishment_search",
    "DROP TABLE establishment_search",
    "UPDATE establishment_search SET latest_status = 'x'",
])
def test_migrator_can_do_nothing_else(own_db, sql):
    result = login(own_db, "dinesafe_migrator", MIGRATOR_PW, sql)
    assert result.returncode != 0
    assert "permission denied" in result.stderr or "must be owner" in result.stderr


def test_app_can_read_load_log_but_not_write(ready_db):
    assert login(ready_db, "dinesafe_app", APP_PW, "SELECT count(*) FROM load_log").returncode == 0
    result = login(ready_db, "dinesafe_app", APP_PW, "DELETE FROM load_log")
    assert "permission denied" in result.stderr


def test_only_the_migrator_can_rebuild_the_search_table(ready_db):
    rebuild = "SELECT rebuild_establishment_search()"
    result = login(ready_db, "dinesafe_migrator", MIGRATOR_PW, rebuild)
    assert result.returncode == 0, result.stderr
    assert login(ready_db, "dinesafe_app", APP_PW, "SELECT count(*) FROM establishment_search").returncode == 0
    for sql in (rebuild, "DELETE FROM establishment_search",
                "INSERT INTO establishment_search (establishment_id) VALUES ('x')"):
        result = login(ready_db, "dinesafe_app", APP_PW, sql)
        assert "permission denied" in result.stderr


def test_pg_trgm_is_installed(ready_db):
    result = psql(ready_db, "SELECT extname FROM pg_extension WHERE extname = 'pg_trgm'")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "pg_trgm"


# The test table is tiny, so sequential scans are turned off to see that the
# planner can use the index.
def test_restaurant_page_uses_the_id_index(ready_db):
    sql = ("SET enable_seqscan = off; EXPLAIN SELECT id FROM inspections"
           " WHERE establishment_id = '001Vo000013QjdPIAS'")
    result = login(ready_db, "dinesafe_app", APP_PW, sql)
    assert result.returncode == 0, result.stderr
    assert "inspections_establishment_id_idx" in result.stdout


# What older versions of 002, 006 and 007 left in production's database.
OLD_SCHEMA = """
    CREATE INDEX inspections_establishment_name_trgm_idx
        ON inspections USING gin (establishment_name gin_trgm_ops);
    CREATE INDEX inspections_establishment_address_trgm_idx
        ON inspections USING gin (establishment_address gin_trgm_ops);
    CREATE INDEX inspections_date_establishment_status_idx
        ON inspections (inspection_date, establishment_id, establishment_status);
    DROP INDEX inspections_dashboard_idx;
    UPDATE establishment_search SET establishment_address = '1641 Bayview Ave None M4G 3C1';
"""


def test_migrations_upgrade_an_older_database(own_db):
    replace_inspections(
        own_db, ["establishment_id", "establishment_address", "street", "postal_code", "inspection_date"],
        [("id-1", "1641 Bayview Ave None M4G 3C1", "1641 Bayview Ave", "M4G 3C1", "2026-10-03")],
    )
    result = psql(own_db, OLD_SCHEMA)
    assert result.returncode == 0, result.stderr
    result = migrate(own_db)
    assert result.returncode == 0, result.stderr

    indexes = psql(own_db, "SELECT indexname FROM pg_indexes WHERE tablename = 'inspections' ORDER BY 1")
    assert indexes.stdout.split() == [
        "inspections_dashboard_idx", "inspections_establishment_id_idx",
        "inspections_inspection_date_idx", "inspections_pkey",
    ]
    address = psql(own_db, "SELECT establishment_address FROM establishment_search")
    assert address.stdout.strip() == "1641 Bayview Ave M4G 3C1"


# A load reads inspections, downloads for a while, then deletes rows. An upgrade
# that starts during the download must not deadlock with it or hold up readers.
def test_upgrade_waits_for_a_running_load(own_db):
    result = psql(own_db, OLD_SCHEMA)
    assert result.returncode == 0, result.stderr
    waiting = "SELECT count(*) FROM pg_locks WHERE NOT granted"
    with ThreadPoolExecutor(max_workers=1) as pool, \
            closing(connect(own_db, "dinesafe_migrator", MIGRATOR_PW)) as load, load.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (LOAD_LOCK,))
        cur.execute("SELECT count(*) FROM inspections")
        upgrade = pool.submit(migrate, own_db)
        deadline = time.time() + 30
        while psql(own_db, waiting).stdout.strip() == "0" and time.time() < deadline:
            time.sleep(0.1)
        assert psql(own_db, waiting).stdout.strip() != "0", "the upgrade didn't wait for the load"

        reader = login(own_db, "dinesafe_app", APP_PW,
                       "SET statement_timeout = '2s'; SELECT count(*) FROM inspections")
        assert reader.returncode == 0, reader.stderr
        cur.execute("DELETE FROM inspections")
        load.commit()
        result = upgrade.result()
    assert result.returncode == 0, result.stderr


# Anonymous visitors can keep a dashboard query open. It must not block the
# upgrade, which would make the app's readers queue behind it.
def test_upgrade_ends_an_open_dashboard_query(own_db):
    result = psql(own_db, OLD_SCHEMA)
    assert result.returncode == 0, result.stderr
    with closing(connect(own_db, "dinesafe_grafana", GRAFANA_PW)) as grafana, grafana.cursor() as cur:
        cur.execute("SELECT count(*) FROM inspections")  # its transaction stays open
        # Only 006: 004 ends dashboard sessions too, so a full run would hide a bug here.
        result = run_migration(own_db, (DB_DIR / "migrations/006_dashboard_index.sql").read_text())
        assert result.returncode == 0, result.stderr
        with pytest.raises(psycopg2.OperationalError):
            cur.execute("SELECT 1")


# Every column the dashboard's top four panels and type charts read is in the index, so
# Postgres never opens the table. Only VACUUM lets it skip the table.
@pytest.mark.parametrize("query", [
    "SELECT DISTINCT establishment_id, inspection_date FROM inspections WHERE {dates}",
    "SELECT bool_or(establishment_status = 'Pass') FROM inspections WHERE {dates}"
    " GROUP BY establishment_id, inspection_date",
    "SELECT DISTINCT establishment_type, establishment_id, inspection_date FROM inspections"
    " WHERE establishment_status = 'Pass' AND establishment_type IS NOT NULL AND {dates}",
])
def test_dashboard_queries_read_only_the_index(own_db, query):
    replace_inspections(
        own_db, ["establishment_id", "inspection_date", "establishment_status"],
        [(f"id-{n}", f"20{n:02}-06-01", "Pass") for n in range(10, 26)],
    )
    assert psql(own_db, "VACUUM (ANALYZE) inspections").returncode == 0
    query = query.format(dates="inspection_date BETWEEN '2011-01-01' AND '2025-12-31'")
    sql = f"SET enable_seqscan = off; SET enable_bitmapscan = off; EXPLAIN {query}"
    result = login(own_db, "dinesafe_grafana", GRAFANA_PW, sql)
    assert result.returncode == 0, result.stderr
    assert "Index Only Scan using inspections_dashboard_idx" in result.stdout


# Grafana's anonymous viewers query as dinesafe_grafana, not dinesafe_app.
@pytest.mark.parametrize("table", ["inspections", "load_log"])
def test_grafana_role_can_read(ready_db, table):
    result = login(ready_db, "dinesafe_grafana", GRAFANA_PW, f"SELECT count(*) FROM {table}")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("sql", [
    "INSERT INTO inspections (establishment_name) VALUES ('x')",
    "UPDATE inspections SET severity = 'x'",
    "DELETE FROM load_log",
    "SELECT count(*) FROM establishment_search",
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
    assert result.stdout.strip() == "{statement_timeout=10s}|10"


# Grafana opens new connections before Postgres has finished closing the old
# ones, so the role needs room for both.
def test_grafana_role_allows_twice_grafanas_connections(ready_db):
    datasource = (ROOT / "src/dsv-analytics/provisioning/datasources/datasource.yml").read_text()
    connections = yaml.safe_load(datasource)["datasources"][0]["jsonData"]["maxOpenConns"]
    result = psql(ready_db, "SELECT rolconnlimit FROM pg_roles WHERE rolname = 'dinesafe_grafana'")
    assert int(result.stdout) >= 2 * connections


# Its right to read comes from PUBLIC (every role), so nothing done as this role
# can take it away. Older databases granted it to the role itself.
def test_grafana_role_has_no_rights_of_its_own_to_lose(own_db):
    old_grants = ("GRANT CONNECT ON DATABASE dinesafe TO dinesafe_grafana; GRANT USAGE ON SCHEMA public TO dinesafe_grafana;"
                  "GRANT SELECT ON TABLE inspections, load_log TO dinesafe_grafana")
    assert psql(own_db, old_grants).returncode == 0
    assert migrate(own_db).returncode == 0
    result = psql(own_db, "SELECT count(*) FROM pg_shdepend WHERE refobjid = 'dinesafe_grafana'::regrole")
    assert result.stdout.strip() == "0"
    for sql in ("DROP OWNED BY dinesafe_grafana", "SELECT count(*) FROM inspections, load_log"):
        result = login(own_db, "dinesafe_grafana", GRAFANA_PW, sql)
        assert result.returncode == 0, result.stderr


# A role can change its own stored settings, for every database or just one.
def test_migrations_clear_settings_the_grafana_role_stored(own_db):
    for sql in (
        "ALTER ROLE dinesafe_grafana SET search_path = 'nowhere'",
        "ALTER ROLE dinesafe_grafana SET statement_timeout = 0",
        "ALTER ROLE dinesafe_grafana IN DATABASE dinesafe SET statement_timeout = 0",
        "ALTER ROLE dinesafe_grafana IN DATABASE postgres SET statement_timeout = 0",
    ):
        result = login(own_db, "dinesafe_grafana", GRAFANA_PW, sql)
        assert result.returncode == 0, result.stderr
    assert migrate(own_db).returncode == 0
    result = psql(own_db, "SELECT setconfig FROM pg_db_role_setting WHERE setrole = 'dinesafe_grafana'::regrole")
    assert result.stdout.strip() == "{statement_timeout=10s}"


# Another open change to the role must not block a deploy or load.
@pytest.mark.parametrize("change", [
    "ALTER ROLE dinesafe_grafana PASSWORD 'x'",
    "ALTER ROLE dinesafe_grafana SET search_path = 'nowhere'",
    "DROP OWNED BY dinesafe_grafana",
])
def test_an_open_change_to_the_grafana_role_blocks_nothing(own_db, change):
    for step in (migrate, set_passwords):
        visitor = connect(own_db, "dinesafe_grafana", GRAFANA_PW)
        try:
            with visitor.cursor() as cur:
                cur.execute(change)  # never committed
            result = step(own_db)
        finally:
            visitor.close()
        assert result.returncode == 0, result.stderr
    assert login(own_db, "dinesafe_grafana", GRAFANA_PW).returncode == 0


# A deploy or load that dies halfway must not lock Grafana out.
def test_failed_grafana_migration_leaves_the_role_working(own_db):
    migration = (DB_DIR / "migrations/004_grafana_role.sql").read_text()
    assert run_migration(own_db, migration + "SELECT 1/0;").returncode != 0
    result = login(own_db, "dinesafe_grafana", GRAFANA_PW, "SELECT count(*) FROM inspections, load_log")
    assert result.returncode == 0, result.stderr


def reset_grafana_role(name, tmp_path, script=ROOT / "scripts/reset-grafana-role.sh"):
    """Run scripts/reset-grafana-role.sh against container name. The fake docker
    turns its "docker compose exec -T dsv-db" into "docker exec -i <name>"."""
    fake = tmp_path / "docker"
    fake.write_text(f'#!/bin/sh\nshift 4\nexec {shutil.which("docker")} exec -i {name} "$@"\n')
    fake.chmod(0o755)
    env = host_env()
    return run([script], env | {"PATH": f"{tmp_path}:{env['PATH']}"})


@pytest.mark.parametrize("where", ["", "IN DATABASE dinesafe ", "IN DATABASE postgres "])
def test_reset_script_puts_the_grafana_role_back(own_db, tmp_path, where):
    change = f"ALTER ROLE dinesafe_grafana {where}SET statement_timeout = '1min'"
    assert login(own_db, "dinesafe_grafana", GRAFANA_PW, change).returncode == 0
    result = reset_grafana_role(own_db, tmp_path)
    assert result.returncode == 0, result.stderr
    assert "warning" in result.stderr
    result = login(own_db, "dinesafe_grafana", GRAFANA_PW, "SHOW statement_timeout")
    assert result.stdout.strip() == "10s"
    result = reset_grafana_role(own_db, tmp_path)
    assert (result.returncode, result.stderr) == (0, "")  # nothing left to put back


# The real limit is 1 minute. A copy of the script with 3 seconds keeps this fast,
# and leaves a busy machine time to run it before dashboard's session is that old.
def test_reset_script_ends_only_old_sessions(own_db, tmp_path):
    shutil.copytree(ROOT / "scripts", tmp_path / "scripts")
    script = tmp_path / "scripts/reset-grafana-role.sh"
    text = script.read_text()
    assert "interval '1 minute'" in text
    script.write_text(text.replace("interval '1 minute'", "interval '3 seconds'"))
    stuck = connect(own_db, "dinesafe_grafana", GRAFANA_PW)
    app = connect(own_db, "dinesafe_app", APP_PW)
    time.sleep(3.5)
    dashboard = connect(own_db, "dinesafe_grafana", GRAFANA_PW)
    try:
        result = reset_grafana_role(own_db, tmp_path, script)
        assert result.returncode == 0, result.stderr
        assert "ended 1 " in result.stderr
        for session in (app, dashboard):
            with session.cursor() as cur:
                cur.execute("SELECT 1")  # still connected
        with pytest.raises(psycopg2.OperationalError), stuck.cursor() as cur:
            cur.execute("SELECT 1")
    finally:
        for session in (stuck, app, dashboard):
            session.close()


def test_reset_script_leaves_an_unchanged_role_alone(own_db, tmp_path):
    dashboard = connect(own_db, "dinesafe_grafana", GRAFANA_PW)
    try:
        result = reset_grafana_role(own_db, tmp_path)
        assert (result.returncode, result.stderr) == (0, "")
        with dashboard.cursor() as cur:
            cur.execute("SELECT 1")  # still connected
    finally:
        dashboard.close()


# A role can also change its own password. pg_hba.conf lets Grafana's address
# in without one, so that can't break the dashboard.
def test_vm_pg_hba_needs_no_password_from_grafana_only():
    with migrated_db() as name:
        # psql() connects from the container's own address: use it as Grafana's.
        hba = (DB_DIR / "pg_hba.conf").read_text()
        assert "172.30.10.30/32" in hba
        hba = hba.replace("172.30.10.30/32", f"{container_ip(name)}/32")
        write = run(["docker", "exec", "-i", name, "sh", "-c", 'cat >"$PGDATA/pg_hba.conf"'], host_env(), input=hba)
        assert write.returncode == 0, write.stderr
        # Reload, not restart: a restart can give the container another address.
        assert psql(name, "SELECT pg_reload_conf()").stdout.strip() == "t"
        deadline = time.monotonic() + 10
        while (result := login(name, "dinesafe_grafana", "not-the-password")).returncode != 0:
            assert time.monotonic() < deadline, result.stderr
            time.sleep(0.1)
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


def test_set_passwords_rotates_them_on_a_running_database(own_db):
    """deploy.sh pipes the script in on every deploy, so a password changed in
    Key Vault replaces the old one, the superuser's included."""
    new = {"POSTGRES_PASSWORD": "new-super", "DSV_DB_APP_PASSWORD": "new'app$",
           "DSV_DB_MIGRATOR_PASSWORD": "new-migrator", "DSV_DB_GRAFANA_PASSWORD": "new-grafana"}
    try:
        result = set_passwords(own_db, new)
        assert result.returncode == 0, result.stderr
        for role, old, key in [("test_superuser", "superpw", "POSTGRES_PASSWORD"),
                               ("dinesafe_app", APP_PW, "DSV_DB_APP_PASSWORD"),
                               ("dinesafe_migrator", MIGRATOR_PW, "DSV_DB_MIGRATOR_PASSWORD"),
                               ("dinesafe_grafana", GRAFANA_PW, "DSV_DB_GRAFANA_PASSWORD")]:
            assert login(own_db, role, new[key]).returncode == 0, role
            assert login(own_db, role, old).returncode != 0, role
    finally:
        set_passwords(own_db)  # back to the container's own, for the other tests
