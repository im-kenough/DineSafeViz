"""scripts/pipeline.sh with fake curl, az, and docker (tests/fakes)."""
import re
import signal

import pytest

from helpers import MIGRATE, calls, first, ran, run, stop_midway, write_settings


def pipeline_sh(repo, env, *args):
    return run([repo / "scripts" / "pipeline.sh", *args], env, cwd=repo)


RUN = "docker compose --profile pipeline run --rm "


@pytest.fixture(autouse=True)
def dotenv(vm_repo):
    """The .env that scripts/deploy.sh (via fetch-secrets.sh) writes first."""
    repo, env, log = vm_repo
    (repo / ".env").write_text("COMPOSE_FILE=docker-compose.yml\nDSV_VERSION=1.2.3\n")
    return repo / ".env"


def run_calls(log):
    return [line for line in calls(log) if line.startswith(RUN)]


@pytest.mark.parametrize("args", [
    (), ("stg",), ("local", "load"), ("stg", "fetch"), ("stg", "load", "--historical"),
    ("dev", "run"), ("dev", "ingest"), ("stg", "run", "--bogus"),
])
def test_rejects_bad_arguments(vm_repo, args):
    repo, env, log = vm_repo
    assert pipeline_sh(repo, env, *args).returncode == 2
    assert not ran(calls(log), "docker ")


@pytest.mark.parametrize("command", ["run", "ingest", "load"])
def test_vm_runs_the_subcommand_with_a_storage_token(vm_repo, command):
    repo, env, log = vm_repo
    result = pipeline_sh(repo, env, "stg", command)
    assert result.returncode == 0, result.stderr
    imds = next(line for line in calls(log) if "169.254.169.254" in line)
    assert "resource=https%3A%2F%2Fstorage.azure.com%2F" in imds
    runs = run_calls(log)
    assert len(runs) == 1
    line = runs[0]
    assert line.endswith(f"dsv-pipeline {command}")
    assert "-e DSV_STORAGE_ACCOUNT=stdsvstg01cac001 " in line
    assert ":/run/secrets/storage-token:ro" in line
    assert "fake-token" not in line  # passed as a file, never on the command line
    assert "--build" not in line  # the VMs run the pulled image


def test_flags_are_passed_through(vm_repo):
    repo, env, log = vm_repo
    assert pipeline_sh(repo, env, "prod", "run", "--force", "--historical").returncode == 0
    line = run_calls(log)[0]
    assert line.endswith("dsv-pipeline run --force --historical")
    assert "-e DSV_STORAGE_ACCOUNT=stdsvprod01cac001 " in line


# Review focus 4: the image's nonroot user (UID 65532) can't read the operator's mode-600 token.
def test_runs_as_calling_user(vm_repo):
    repo, env, log = vm_repo
    assert pipeline_sh(repo, env, "stg", "load").returncode == 0
    assert "--user 1234:5678" in run_calls(log)[0]


# Without --no-deps, Compose recreates dsv-db when its settings changed since the
# last deploy: a new image, volume or password, under an app that has the old ones.
@pytest.mark.parametrize("env_name, command", [("stg", "run"), ("stg", "ingest"), ("dev", "load")])
def test_never_recreates_the_database_container(vm_repo, env_name, command):
    repo, env, log = vm_repo
    assert pipeline_sh(repo, env, env_name, command).returncode == 0
    assert " --no-deps " in run_calls(log)[0]


def test_token_file_is_removed_afterwards(vm_repo, tmp_path):
    repo, env, log = vm_repo
    env = {**env, "TMPDIR": str(tmp_path / "tmp")}
    (tmp_path / "tmp").mkdir()
    assert pipeline_sh(repo, env, "stg", "run").returncode == 0
    assert list((tmp_path / "tmp").iterdir()) == []


def test_pipeline_failure_is_exit_1_and_still_removes_the_token(vm_repo, tmp_path):
    repo, env, log = vm_repo
    env = {**env, "TMPDIR": str(tmp_path / "tmp"), "FAKE_PIPELINE_EXIT": "1"}
    (tmp_path / "tmp").mkdir()
    assert pipeline_sh(repo, env, "stg", "run").returncode == 1
    assert list((tmp_path / "tmp").iterdir()) == []


# systemd's 30-minute limit, a stopped deploy, Ctrl-C and a dropped SSH session.
# Docker keeps the container running, so the script must remove it.
@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_a_stopped_run_removes_its_own_container(vm_repo, tmp_path, sig):
    repo, env, log = vm_repo
    started = tmp_path / "pipeline-started"
    exit_code = stop_midway([repo / "scripts" / "pipeline.sh", "stg", "run"],
                            env | {"FAKE_PIPELINE_HANG": str(started)}, started, sig)
    assert exit_code != 0
    [name] = re.findall(r"--name (\S+)", run_calls(log)[0])
    assert ran(calls(log), f"docker rm -f {name}")


def test_imds_failure_runs_nothing(vm_repo):
    repo, env, log = vm_repo
    result = pipeline_sh(repo, {**env, "FAKE_IMDS_DOWN": "1"}, "stg", "run")
    assert result.returncode == 1
    assert "IMDS" in result.stderr
    assert not ran(calls(log), "docker ")


def test_dev_loads_with_az_token_and_builds(vm_repo):
    repo, env, log = vm_repo
    result = pipeline_sh(repo, env, "dev", "load", "--force")
    assert result.returncode == 0, result.stderr
    assert ran(calls(log), "az account get-access-token --resource https://storage.azure.com/")
    line = run_calls(log)[0]
    assert "--build" in line  # dev runs the working tree
    assert line.endswith("dsv-pipeline load --force")
    assert "-e DSV_STORAGE_ACCOUNT=stdsvstg01cac001 " in line


def test_dev_without_az_login_explains(vm_repo):
    repo, env, log = vm_repo
    result = pipeline_sh(repo, {**env, "FAKE_AZ_LOGGED_OUT": "1"}, "dev", "load")
    assert result.returncode == 1
    assert "az login" in result.stderr


def test_dev_without_settings_file_names_the_example(vm_repo):
    repo, env, log = vm_repo
    (repo / "deploy" / "dev.env").unlink()
    result = pipeline_sh(repo, env, "dev", "load")
    assert result.returncode == 1
    assert "deploy/dev.env-example" in result.stderr
    assert calls(log) == []


# A fresh VM has no .env until a deploy or fetch-secrets.sh writes one; without
# it Compose starts dsv-db with a blank password.
@pytest.mark.parametrize("env_name, command, hint", [
    ("prod", "ingest", "DSV_VERSION=<image tag"), ("stg", "load", "scripts/deploy.sh stg"),
    ("dev", "load", "scripts/deploy.sh dev"),
])
def test_missing_dotenv_explains_and_runs_nothing(vm_repo, dotenv, env_name, command, hint):
    repo, env, log = vm_repo
    dotenv.unlink()
    result = pipeline_sh(repo, env, env_name, command)
    assert result.returncode == 1
    assert ".env is missing" in result.stderr
    assert hint in result.stderr
    assert calls(log) == []


def test_vm_dotenv_without_version_explains_and_runs_nothing(vm_repo, dotenv):
    repo, env, log = vm_repo
    dotenv.write_text("COMPOSE_FILE=docker-compose.yml\n")
    result = pipeline_sh(repo, env, "prod", "ingest")
    assert result.returncode == 1
    assert "no DSV_VERSION" in result.stderr
    assert calls(log) == []


def test_dev_dotenv_needs_no_version(vm_repo, dotenv):
    repo, env, log = vm_repo
    dotenv.write_text("COMPOSE_FILE=docker-compose.yml\n")
    assert pipeline_sh(repo, env, "dev", "load").returncode == 0


def test_invalid_account_name_is_rejected(vm_repo):
    repo, env, log = vm_repo
    with open(repo / "deploy" / "stg.env", "a") as f:
        f.write("DSV_STORAGE_ACCOUNT=Not_Valid\n")
    result = pipeline_sh(repo, env, "stg", "load")
    assert result.returncode == 1
    assert "isn't a valid storage account name" in result.stderr


# A fresh volume has no load_log, and dinesafe_migrator has no grants or password,
# so every load sets the database up first, not only deploy.sh.
@pytest.mark.parametrize("env_name, command", [("stg", "load"), ("stg", "run"), ("dev", "load")])
def test_loads_apply_every_migration_first(vm_repo, env_name, command):
    repo, env, log = vm_repo
    assert pipeline_sh(repo, env, env_name, command).returncode == 0
    lines = calls(log)
    migrations = [repo / "src" / "dsv-db" / "init.sql", *(repo / "src" / "dsv-db" / "migrations").glob("*.sql")]
    # The command line itself is exercised against real Postgres in test_db_init.py.
    assert len([line for line in lines if line.startswith(MIGRATE)]) == len(migrations)
    assert max(i for i, line in enumerate(lines) if line.startswith(MIGRATE)) \
        < first(lines, "docker compose exec -T dsv-db bash -s") < first(lines, RUN)


def test_ingest_never_touches_the_database(vm_repo):
    repo, env, log = vm_repo
    assert pipeline_sh(repo, env, "stg", "ingest").returncode == 0
    assert not ran(calls(log), MIGRATE)


def test_failed_migration_stops_before_the_load(vm_repo):
    repo, env, log = vm_repo
    result = pipeline_sh(repo, {**env, "FAKE_MIGRATE_EXIT": "1"}, "stg", "load")
    assert result.returncode == 1
    assert "migrations" in result.stderr
    assert run_calls(log) == []


def test_stg02_runs_against_its_own_account(vm_repo):
    repo, env, log = vm_repo
    write_settings(repo, "stg02", "kv-dsv-stg02-cac-001", "stdsvstg02cac001", "stg02.dinesafeviz.com")
    result = pipeline_sh(repo, env, "stg02", "run")
    assert result.returncode == 0, result.stderr
    assert "-e DSV_STORAGE_ACCOUNT=stdsvstg02cac001 " in run_calls(log)[0]


@pytest.mark.parametrize("args", [("stg02", "fetch"), ("dev01", "load"), ("stg2", "load")])
def test_numbered_envs_reject_bad_arguments(vm_repo, args):
    repo, env, log = vm_repo
    assert pipeline_sh(repo, env, *args).returncode == 2
    assert not ran(calls(log), "docker ")
