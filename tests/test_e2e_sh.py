"""scripts/e2e.sh with a fake docker (tests/fakes): each checkout gets its
own dsv-e2e-<id> stack, it is the only stack a run touches, and a run
always removes it."""
import hashlib
import os
import shutil
import sys
import time

import pytest

from helpers import MIGRATE, ROOT, calls, first, run, write_fake_venv_python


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
    return repo, env, log, cache, project_for(repo)


def project_for(repo):
    return "dsv-e2e-" + hashlib.sha256(str(repo).encode()).hexdigest()[:8]


def e2e_sh(repo, env, *args):
    return run([repo / "scripts" / "e2e.sh", *args], env, cwd=repo)


def compose(project, command):
    return f"docker compose -p {project} {command}"


# ---- Arguments ----------------------------------------------------------------

@pytest.mark.parametrize("args", [(), ("bogus",), ("run", "extra")])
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
        compose(project, "up -d --build --wait"),
        compose(project, "port dsv-nginx 80"),
        compose(project, "exec -T dsv-db sh -c pg_restore"),
        MIGRATE,
        "python -m pytest tests/e2e",
    ]
    order = [first(lines, step) for step in steps]
    assert order == sorted(order)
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


@pytest.mark.parametrize("fake", [
    "FAKE_UP_EXIT", "FAKE_RESTORE_EXIT", "FAKE_MIGRATE_EXIT", "FAKE_PYTEST_EXIT",
])
def test_any_failure_still_removes_the_stack(e2e_repo, fake):
    repo, env, log, _, project = e2e_repo
    env[fake] = "1"
    assert e2e_sh(repo, env, "run").returncode != 0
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
