"""scripts/e2e.sh with a fake docker (tests/fakes): each checkout gets its
own dsv-e2e-<id> stack, it is the only stack a run touches, and a run
always removes it."""
import gzip
import hashlib
import os
import shutil
import sys
import time

import pytest

from helpers import MIGRATE, ROOT, calls, first, ran, run, write_fake_venv_python


@pytest.fixture
def e2e_repo(vm_repo):
    """vm_repo plus the e2e files, a snapshot, and a fake test venv python
    that logs its arguments and DSV_E2E_URL, then exits FAKE_PYTEST_EXIT.

    Returns (repo, env, log, cache, project)."""
    repo, env, log = vm_repo
    (repo / "tests" / "e2e").mkdir(parents=True)
    for name in ("compose.e2e.yml", "e2e.env-test"):
        shutil.copy(ROOT / "tests" / "e2e" / name, repo / "tests" / "e2e" / name)
    cache = repo.parent / ".cache" / "dsv-e2e"  # HOME is tmp_path
    write_fake_venv_python(cache / "venv")
    (cache / "dinesafe.dump").write_text("fake dump")
    (repo / "tests" / "e2e" / "ci-dataset").mkdir()
    shutil.copy(ROOT / CI_DATASET, repo / CI_DATASET)
    return repo, env, log, cache, project_for(repo)


CI_DATASET = "tests/e2e/ci-dataset/inspections.csv.gz"


def project_for(repo):
    return "dsv-e2e-" + hashlib.sha256(str(repo).encode()).hexdigest()[:8]


def e2e_sh(repo, env, *args):
    return run([repo / "scripts" / "e2e.sh", *args], env, cwd=repo)


def compose(project, command):
    return f"docker compose -p {project} {command}"


# ---- Arguments ----------------------------------------------------------------

@pytest.mark.parametrize("args", [(), ("bogus",), ("run", "extra"), ("run", "--bogus"),
                                  ("run", "--ci-dataset", "extra"), ("ci-dataset", "extra"),
                                  ("images", "extra")])
def test_rejects_bad_arguments(e2e_repo, args):
    repo, env, log, _, _ = e2e_repo
    assert e2e_sh(repo, env, *args).returncode == 2
    assert calls(log) == []


# ---- run -------------------------------------------------------------------------

def test_run_order_cleanup_start_restore_migrate_test_teardown(e2e_repo):
    repo, env, log, _, project = e2e_repo
    result = e2e_sh(repo, env, "run")
    assert result.returncode == 0, result.stderr
    lines = calls(log)
    down = compose(project, "down -v --rmi local --remove-orphans")
    assert lines[0].startswith(down)  # a leftover stack from a crashed run
    steps = [
        compose(project, "build"),
        compose(project, "up -d --wait"),
        compose(project, "port dsv-nginx 80"),
        MIGRATE,
        "docker compose exec -T dsv-db bash -s",
        # The new table's indexes would stop pg_restore --clean from dropping pg_trgm.
        "psql stdin: DROP TABLE IF EXISTS establishment_search",
        compose(project, "exec -T dsv-db sh -c pg_restore"),
        "python -m pytest tests/e2e",
    ]
    order = [first(lines, step) for step in steps]
    assert order == sorted(order)
    # The snapshot can be older than this checkout, so it migrates again.
    assert ran(lines[order[-2]:], MIGRATE)
    assert lines[-1].startswith(down)
    assert "--output tests/e2e/.artifacts" in lines[first(lines, "python")]
    assert "[artifacts=tests/e2e/.artifacts]" in lines[first(lines, "python")]


def test_run_uses_the_venv_make_sets(e2e_repo, tmp_path):
    repo, env, log, _, _ = e2e_repo
    other = tmp_path / "other-venv"
    write_fake_venv_python(other)
    env["E2E_VENV"] = str(other)
    (other / "bin" / "python").write_text('#!/usr/bin/env bash\necho "other python" >> "$FAKE_LOG"\n')
    assert e2e_sh(repo, env, "run").returncode == 0
    assert "other python" in calls(log)


def test_run_tests_the_port_docker_picked(e2e_repo):
    repo, env, log, _, _ = e2e_repo
    env["FAKE_PORT"] = "49999"
    result = e2e_sh(repo, env, "run")
    assert result.returncode == 0, result.stderr
    assert "[url=http://localhost:49999]" in calls(log)[first(calls(log), "python")]
    assert "http://localhost:49999" in result.stdout


def test_every_compose_call_targets_this_checkouts_stack(e2e_repo):
    repo, env, log, _, project = e2e_repo
    e2e_sh(repo, env, "run")
    for line in calls(log):
        if line.startswith("docker compose"):
            assert f"-p {project} " in line or line.endswith(f"[project={project}]"), line


def test_two_checkouts_get_different_stacks(e2e_repo):
    repo, env, log, _, project = e2e_repo
    other = repo.parent / "other-checkout"
    shutil.copytree(repo, other)
    assert e2e_sh(other, env, "run").returncode == 0
    assert project_for(other) != project
    assert any(f"-p {project_for(other)} up" in line for line in calls(log))
    assert not any(f"-p {project} " in line for line in calls(log))


@pytest.mark.parametrize("option", [(), ("--ci-dataset",)])
@pytest.mark.parametrize("fake", [
    "FAKE_PULL_EXIT", "FAKE_BUILD_EXIT", "FAKE_UP_EXIT", "FAKE_RESTORE_EXIT", "FAKE_MIGRATE_EXIT", "FAKE_PYTEST_EXIT",
])
def test_any_failure_still_removes_the_stack(e2e_repo, fake, option):
    repo, env, log, _, project = e2e_repo
    env[fake] = "1"
    assert e2e_sh(repo, env, "run", *option).returncode != 0
    assert calls(log)[-1].startswith(compose(project, "down -v"))


def test_run_without_snapshot_says_how_to_make_one(e2e_repo):
    repo, env, log, cache, _ = e2e_repo
    (cache / "dinesafe.dump").unlink()
    result = e2e_sh(repo, env, "run")
    assert result.returncode == 1
    assert "make dsv-snapshot" in result.stderr
    assert calls(log) == []


def test_old_snapshot_warns_and_keeps_going(e2e_repo):
    repo, env, log, cache, _ = e2e_repo
    old = time.time() - 31 * 86400
    os.utime(cache / "dinesafe.dump", (old, old))
    result = e2e_sh(repo, env, "run")
    assert result.returncode == 0, result.stderr
    assert "over 30 days old" in result.stderr


# ---- run --ci-dataset ---------------------------------------------------------

def test_run_ci_dataset_loads_the_committed_sample_not_the_snapshot(e2e_repo):
    repo, env, log, cache, project = e2e_repo
    (cache / "dinesafe.dump").unlink()  # not needed with --ci-dataset
    result = e2e_sh(repo, env, "run", "--ci-dataset")
    assert result.returncode == 0, result.stderr
    lines = calls(log)
    down = compose(project, "down -v --rmi local --remove-orphans")
    assert lines[0].startswith(down)
    steps = [
        compose(project, "build"),
        compose(project, "up -d --wait"),
        compose(project, "port dsv-nginx 80"),
        MIGRATE,
        compose(project, "exec -T dsv-db sh -c"),
        "python -m pytest tests/e2e",
    ]
    order = [first(lines, step) for step in steps]
    assert order == sorted(order)
    load = lines[order[4]]
    assert "COPY inspections" in load and "FROM STDIN" in load
    assert lines[-1].startswith(down)
    assert not any("pg_restore" in line for line in lines)


def test_run_ci_dataset_without_the_file_says_how_to_make_it(e2e_repo):
    repo, env, log, _, _ = e2e_repo
    (repo / CI_DATASET).unlink()
    result = e2e_sh(repo, env, "run", "--ci-dataset")
    assert result.returncode == 1
    assert "make dsv-ci-dataset" in result.stderr
    assert calls(log) == []


# ---- images ----------------------------------------------------------------------

def test_images_pulls_and_builds_without_starting_a_stack(e2e_repo):
    repo, env, log, _, project = e2e_repo
    result = e2e_sh(repo, env, "images")
    assert result.returncode == 0, result.stderr
    lines = calls(log)
    assert len(lines) == 2
    assert ran(lines, compose(project, "pull"))
    assert ran(lines, compose(project, "build"))


@pytest.mark.parametrize("fake", ["FAKE_PULL_EXIT", "FAKE_BUILD_EXIT"])
def test_images_fails_when_the_pull_or_build_fails(e2e_repo, fake):
    repo, env, _, _, _ = e2e_repo
    env[fake] = "1"
    assert e2e_sh(repo, env, "images").returncode == 1


# ---- ci-dataset ------------------------------------------------------------------

def test_ci_dataset_writes_the_gzipped_sample(e2e_repo):
    repo, env, log, _, _ = e2e_repo
    (repo / CI_DATASET).unlink()
    result = e2e_sh(repo, env, "ci-dataset")
    assert result.returncode == 0, result.stderr
    assert gzip.decompress((repo / CI_DATASET).read_bytes()) == b"fake dump\n"
    dump = next(line for line in calls(log) if line.startswith("docker exec dsv-dsv-db-1"))
    for sql in ("COPY (SELECT", "TO STDOUT WITH CSV HEADER", "ORDER BY establishment_id, inspection_date, id",
                "hashtext(establishment_id)", "ILIKE '%pizza%'"):
        assert sql in dump


def test_ci_dataset_over_the_size_limit_keeps_the_old_file(e2e_repo):
    repo, env, log, _, _ = e2e_repo
    old = (repo / CI_DATASET).read_bytes()
    env["FAKE_DUMP_BYTES"] = str(2097152 + 1000)  # random bytes: gzip can't shrink them
    result = e2e_sh(repo, env, "ci-dataset")
    assert result.returncode == 1
    assert "2097152" in result.stderr
    assert (repo / CI_DATASET).read_bytes() == old
    assert not (repo / (CI_DATASET + ".tmp")).exists()


def test_failed_ci_dataset_dump_keeps_the_old_file(e2e_repo):
    repo, env, log, _, _ = e2e_repo
    old = (repo / CI_DATASET).read_bytes()
    env["FAKE_DUMP_EXIT"] = "1"
    assert e2e_sh(repo, env, "ci-dataset").returncode == 1
    assert (repo / CI_DATASET).read_bytes() == old
    assert not (repo / (CI_DATASET + ".tmp")).exists()


def test_ci_dataset_needs_the_dev_database(e2e_repo):
    repo, env, log, _, _ = e2e_repo
    env["FAKE_DEV_DB_RUNNING"] = "false"
    result = e2e_sh(repo, env, "ci-dataset")
    assert result.returncode == 1
    assert "scripts/deploy.sh dev" in result.stderr


# ---- clean -----------------------------------------------------------------------

def test_clean_removes_only_e2e_stacks(e2e_repo):
    repo, env, log, _, _ = e2e_repo
    env["FAKE_PROJECTS"] = "dsv dsv-e2e-aaaa1111 dsv-e2e-bbbb2222 dsv-other"
    assert e2e_sh(repo, env, "clean").returncode == 0
    downs = [line for line in calls(log) if " down " in line]
    assert len(downs) == 2
    assert downs[0].startswith(compose("dsv-e2e-aaaa1111", "down -v"))
    assert downs[1].startswith(compose("dsv-e2e-bbbb2222", "down -v"))


# ---- snapshot --------------------------------------------------------------------

def test_snapshot_writes_the_dump(e2e_repo):
    repo, env, log, cache, _ = e2e_repo
    (cache / "dinesafe.dump").unlink()
    result = e2e_sh(repo, env, "snapshot")
    assert result.returncode == 0, result.stderr
    assert (cache / "dinesafe.dump").read_text() == "fake dump\n"
    assert any("pg_dump -Fc" in line for line in calls(log))


def test_failed_dump_keeps_the_old_snapshot(e2e_repo):
    repo, env, log, cache, _ = e2e_repo
    env["FAKE_DUMP_EXIT"] = "1"
    assert e2e_sh(repo, env, "snapshot").returncode == 1
    assert (cache / "dinesafe.dump").read_text() == "fake dump"
    assert not (cache / "dinesafe.dump.tmp").exists()


def test_snapshot_needs_the_dev_database(e2e_repo):
    repo, env, log, _, _ = e2e_repo
    env["FAKE_DEV_DB_RUNNING"] = "false"
    result = e2e_sh(repo, env, "snapshot")
    assert result.returncode == 1
    assert "scripts/deploy.sh dev" in result.stderr


def test_plain_pytest_skips_the_browser_tests():
    env = {k: v for k, v in os.environ.items() if k != "DSV_E2E_URL"}
    result = run([sys.executable, "-m", "pytest", "--collect-only", "-q", "tests"], env, cwd=ROOT)
    assert result.returncode == 0, result.stdout + result.stderr
    node_ids = [line for line in result.stdout.splitlines() if line.startswith("tests/")]
    assert node_ids, "collected no tests"
    # Match node ids only: test_gitignore.py has a parameter naming tests/e2e/.
    assert not [line for line in node_ids if line.startswith("tests/e2e/")]
