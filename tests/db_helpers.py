"""Start the real Postgres image and set it up like scripts/lib.sh does, for tests."""
import functools
import subprocess
import time
import uuid
from contextlib import closing, contextmanager

import psycopg2

from helpers import DB_PSQL, ROOT, compose_image, docker

IMAGE = compose_image("postgres")
DB_DIR = ROOT / "src" / "dsv-db"
SET_PASSWORDS = DB_DIR / "set-passwords.sh"
# The same files, in the same order, as apply_migrations in scripts/lib.sh.
MIGRATIONS = [DB_DIR / "init.sql", *sorted((DB_DIR / "migrations").glob("*.sql"))]
# The extra psql options apply_migrations in scripts/lib.sh passes to db_psql.
MIGRATE_ARGS = ["-1", "-c", "SELECT pg_advisory_xact_lock(293455937613)", "-f", "-"]
# The role passwords for start_db. The quote and the dollar sign prove the psql
# quoting in set-passwords.sh.
APP_PW = "app'pw$x"
MIGRATOR_PW = "migrator-pw"
GRAFANA_PW = "grafana-pw"
ROLE_PASSWORDS = {
    "DSV_DB_APP_PASSWORD": APP_PW,
    "DSV_DB_MIGRATOR_PASSWORD": MIGRATOR_PW,
    "DSV_DB_GRAFANA_PASSWORD": GRAFANA_PW,
}


# In memory: initdb and the first checkpoint sync to disk, which took most of a
# minute per container on a slow disk. UID 70 is the image's postgres user.
PGDATA = "/var/lib/postgresql/18/data"
PGDATA_TMPFS = f"{PGDATA}:uid=70,gid=70,mode=0700"


def start_db(env):
    name = f"dsv-dbtest-{uuid.uuid4().hex[:8]}"
    args = [
        "run", "-d", "--name", name,
        "--tmpfs", PGDATA_TMPFS, "-e", f"PGDATA={PGDATA}",
        "-e", "POSTGRES_USER=test_superuser",
        "-e", "POSTGRES_PASSWORD=superpw",
        "-e", "POSTGRES_DB=dinesafe",
    ]
    for key, value in env.items():
        args += ["-e", f"{key}={value}"]
    docker(*args, IMAGE)
    return name


def wait_ready(name, timeout=90):
    """True once Postgres accepts TCP connections, False if it exits.

    During init the image's temporary server listens on the Unix socket
    only, so a TCP answer means the database exists.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        state = docker("inspect", "-f", "{{.State.Status}}", name).stdout.strip()
        if state != "running":
            return False
        ready = docker(
            "exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "test_superuser",
            check=False,
        )
        if ready.returncode == 0:
            return True
        time.sleep(0.05)
    raise TimeoutError(f"{name} didn't become ready in {timeout}s")


def run_migration(name, sql):
    """Run sql through apply_migrations' own psql command line."""
    return subprocess.run(
        ["docker", "exec", "-i", name, "sh", "-c", DB_PSQL, "psql", *MIGRATE_ARGS],
        input=sql, capture_output=True, text=True, timeout=60,
    )


def migrate(name):
    """Apply every migration as the superuser, the way apply_migrations in
    scripts/lib.sh does."""
    for migration in MIGRATIONS:
        result = run_migration(name, migration.read_text())
        if result.returncode != 0:
            return result
    return result


def set_passwords(name, env=None):
    """Run set-passwords.sh the way set_db_passwords in scripts/lib.sh does.
    env overrides the container's own passwords."""
    flags = [flag for key, value in (env or {}).items() for flag in ("-e", f"{key}={value}")]
    return subprocess.run(
        ["docker", "exec", "-i", *flags, name, "bash", "-s"],
        input=SET_PASSWORDS.read_text(), capture_output=True, text=True, timeout=60,
    )


@contextmanager
def migrated_db():
    """A started, ready, fully migrated container with ROLE_PASSWORDS, removed on exit."""
    name = start_db(ROLE_PASSWORDS)
    try:
        assert wait_ready(name), docker("logs", name).stderr
        result = migrate(name)
        assert result.returncode == 0, result.stderr
        result = set_passwords(name)
        assert result.returncode == 0, result.stderr
        yield name
    finally:
        # -v also removes the container's anonymous data volume. Without it,
        # every test run left one behind.
        docker("rm", "-f", "-v", name, check=False)


@functools.cache
def container_ip(name):
    return docker(
        "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", name
    ).stdout.strip()


def psql(name, sql, user="test_superuser", password="superpw"):
    """Run SQL over TCP to the container's own address, which uses password auth."""
    return docker(
        "exec", "-e", f"PGPASSWORD={password}", name,
        "psql", "-v", "ON_ERROR_STOP=1", "-h", container_ip(name), "-U", user,
        "-d", "dinesafe", "-tAc", sql,
        check=False,
    )


def connect(name, user, password):
    """A psycopg2 connection to the container's dinesafe database."""
    return psycopg2.connect(host=container_ip(name), dbname="dinesafe", user=user,
                            password=password, connect_timeout=5)


def app_query(name, query):
    """Run one (sql, params) pair as dinesafe_app. Returns the result dicts."""
    conn = connect(name, "dinesafe_app", APP_PW)
    with closing(conn), conn.cursor() as cur:
        cur.execute(*query)
        columns = [c.name for c in cur.description]
        return [dict(zip(columns, row, strict=True)) for row in cur.fetchall()]


def replace_inspections(name, columns, rows):
    """Empty inspections, insert rows (tuples in columns' order), then rebuild
    the search table like a load does, as the superuser."""
    conn = connect(name, "test_superuser", "superpw")
    with closing(conn), conn, conn.cursor() as cur:
        cur.execute("DELETE FROM inspections")
        cur.executemany(
            f"INSERT INTO inspections ({', '.join(columns)}) VALUES ({', '.join(['%s'] * len(columns))})",
            rows,
        )
        cur.execute("SELECT rebuild_establishment_search()")
