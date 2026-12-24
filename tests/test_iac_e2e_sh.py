"""infra/scripts/iac-e2e.sh with fake make (tests/fakes) and a stand-in
dsv-env.sh, so nothing reaches Azure."""
import fcntl
import os
import signal
import subprocess
import time

import pytest

from helpers import calls, first, make_infra_repo, run, write_fake_venv_python

# Writes nothing to Azure: logs the call, and answers dsv-state-check.sh
# <check> with exit $FAKE_CHECK_<check> (default 0). For `gone`, a line
# popped from $FAKE_GONE_RESULTS wins, so a test can script a sequence.
DSV_ENV_STAND_IN = """#!/usr/bin/env bash
echo "dsv-env.sh $*" >> "$FAKE_LOG"
check=${3:-}
if [[ $check == gone && -s ${FAKE_GONE_RESULTS:-} ]]; then
  rc=$(head -n1 "$FAKE_GONE_RESULTS")
  sed -i 1d "$FAKE_GONE_RESULTS"
  exit "$rc"
fi
var=FAKE_CHECK_$check
exit "${!var:-0}"
"""

# The state's firewall must let this machine in before the first state check.
START = ["allow-home-ip", "check:gone"]
BUILD = ["dsv-infra", "dsv-vms", "deploy-dsv-app", "dsv-vms", "deploy-dsv-app"]
DESTROY = ["destroy-dsv-vms", "destroy-dsv-infra", "check:gone"]


@pytest.fixture
def e2e(tmp_path, fake_env):
    repo = make_infra_repo(tmp_path)
    stand_in = repo / "infra" / "scripts" / "dsv-env.sh"
    stand_in.write_text(DSV_ENV_STAND_IN)
    stand_in.chmod(0o755)
    env, log = fake_env
    venv = tmp_path / ".cache" / "dsv-e2e" / "venv"
    write_fake_venv_python(venv)
    cache = tmp_path / "cache"
    env.update({"E2E_VENV": str(venv), "XDG_CACHE_HOME": str(cache), "DSV_IAC_E2E_LOCK_WAIT": "1",
                "FAKE_GONE_RESULTS": str(tmp_path / "gone")})
    return repo, env, log, cache


def gone_results(env, *codes):
    with open(env["FAKE_GONE_RESULTS"], "w") as f:
        f.write("".join(f"{c}\n" for c in codes))


def iac_e2e(repo, env, *args):
    return run([repo / "infra" / "scripts" / "iac-e2e.sh", *args], env)


def events(log):
    """make targets, state checks, the home IP update and browser tests, in the order they ran."""
    out = []
    for line in calls(log):
        if line.startswith("make "):
            out.append(line.split()[1])
        elif line.startswith("python "):
            out.append("browser")
        elif line.endswith("/infra/scripts/dsv-state-allow-home-ip.sh"):
            out.append("allow-home-ip")
        elif line.startswith("dsv-env.sh "):
            out.append("check:" + line.split()[-1])
    return out


@pytest.mark.parametrize("args", [(), ("deploy",), ("run", "stg01")])
def test_rejects_bad_arguments(e2e, args):
    repo, env, log, _ = e2e
    result = iac_e2e(repo, env, *args)
    assert result.returncode == 2
    assert "usage" in result.stderr
    assert calls(log) == []


def test_run_needs_the_venv_from_make_before_building(e2e):
    """Without make's E2E_VENV, run stops before it touches stg02."""
    repo, env, log, _ = e2e
    env["E2E_VENV"] = ""  # empty must not fall back to /bin/python
    result = iac_e2e(repo, env, "run")
    assert result.returncode != 0
    assert "make dsv-iac-e2e" in result.stderr
    assert calls(log) == []


def test_run_builds_checks_and_destroys_in_order(e2e):
    repo, env, log, _ = e2e
    result = iac_e2e(repo, env, "run")
    assert result.returncode == 0, result.stderr
    assert events(log) == [*START, *BUILD, "check:secrets", "browser", *DESTROY]
    assert result.stdout.rstrip().endswith("iac e2e: stg02 built, tested and destroyed")


def test_only_ever_stg02(e2e):
    """Review focus 1."""
    repo, env, log, _ = e2e
    env.update({"env": "stg01", "DSV_ENV": "prod01"})
    assert iac_e2e(repo, env, "run").returncode == 0
    for line in calls(log):
        if line.startswith("python "):
            pass
        elif line.startswith("make "):
            assert "env=stg02" in line and line.endswith("AUTO_APPROVE=1")
        else:
            assert line.startswith("dsv-env.sh stg02 ")
        assert "stg01" not in line and "prod01" not in line


@pytest.mark.parametrize("failing", ["dsv-infra", "dsv-vms", "deploy-dsv-app"])
def test_a_failed_build_step_keeps_stg02(e2e, failing):
    """Review focus 2."""
    repo, env, log, cache = e2e
    env["FAKE_MAKE_FAIL"] = failing
    result = iac_e2e(repo, env, "run")
    assert result.returncode == 1
    assert not any(e.startswith("destroy-") for e in events(log))
    assert "make dsv-iac-e2e-clean" in result.stderr
    (log_dir,) = (cache / "dsv-iac-e2e" / "logs").iterdir()
    assert str(log_dir) in result.stderr
    (step_log,) = log_dir.glob(f"*-{failing}.log")
    assert "Error 1" in step_log.read_text()


def test_changes_on_the_second_run_fail(e2e):
    repo, env, log, _ = e2e
    env["FAKE_MAKE_CHANGED"] = "1"
    result = iac_e2e(repo, env, "run")
    assert result.returncode == 1
    assert events(log) == [*START, "dsv-infra", "dsv-vms", "deploy-dsv-app", "dsv-vms"]
    assert "second run" in result.stdout


def test_a_secret_in_state_fails_and_keeps_stg02(e2e):
    repo, env, log, _ = e2e
    env["FAKE_CHECK_secrets"] = "10"
    assert iac_e2e(repo, env, "run").returncode == 1
    assert events(log)[-1] == "check:secrets"


def test_leftovers_are_destroyed_before_the_build(e2e):
    repo, env, log, _ = e2e
    gone_results(env, 10, 0, 0)
    assert iac_e2e(repo, env, "run").returncode == 0
    assert events(log) == [*START, *DESTROY, *BUILD, "check:secrets", "browser", *DESTROY]


def sleeps(log):
    """Seconds of each sleep the script asked for."""
    return [int(line.split()[1]) for line in calls(log) if line.startswith("sleep ")]


def test_waits_5_min_after_destroying_leftovers(e2e):
    """Azure still deletes some resources after Terraform says they're gone."""
    repo, env, log, _ = e2e
    gone_results(env, 10, 0, 0)
    assert iac_e2e(repo, env, "run").returncode == 0
    lines = calls(log)
    (wait,) = sleeps(log)
    assert 295 <= wait <= 300
    assert first(lines, "sleep ") < first(lines, "make dsv-infra ")


def test_the_wait_can_be_changed(e2e):
    repo, env, log, _ = e2e
    gone_results(env, 10, 0, 0)
    env["DSV_IAC_E2E_RECREATE_WAIT"] = "60"
    assert iac_e2e(repo, env, "run").returncode == 0
    (wait,) = sleeps(log)
    assert 55 <= wait <= 60


def test_a_run_right_after_a_passed_run_waits(e2e):
    repo, env, log, _ = e2e
    assert iac_e2e(repo, env, "run").returncode == 0
    log.write_text("")
    assert iac_e2e(repo, env, "run").returncode == 0
    (wait,) = sleeps(log)
    assert 295 <= wait <= 300


def test_a_run_right_after_clean_waits(e2e):
    repo, env, log, _ = e2e
    gone_results(env, 10, 0)
    assert iac_e2e(repo, env, "clean").returncode == 0
    assert iac_e2e(repo, env, "run").returncode == 0
    (wait,) = sleeps(log)
    assert 295 <= wait <= 300


def test_no_wait_on_a_first_run(e2e):
    repo, env, log, _ = e2e
    assert iac_e2e(repo, env, "run").returncode == 0
    assert sleeps(log) == []


@pytest.mark.parametrize("command", ["run", "clean"])
def test_a_check_error_stops_without_destroying(e2e, command):
    """A setup error (exit 1) in the first check is not leftovers."""
    repo, env, log, _ = e2e
    gone_results(env, 1)
    assert iac_e2e(repo, env, command).returncode == 1
    assert events(log) == START


def test_browser_tests_run_against_stg02(e2e):
    """Review focus 1: the URL is always stg02, never prod."""
    repo, env, log, cache = e2e
    env["DSV_E2E_URL"] = "https://dinesafeviz.com"
    assert iac_e2e(repo, env, "run").returncode == 0
    (log_dir,) = (cache / "dsv-iac-e2e" / "logs").iterdir()
    (line,) = [c for c in calls(log) if c.startswith("python ")]
    assert "-m pytest tests/e2e --browser chromium" in line
    assert "[url=https://stg02.dinesafeviz.com]" in line
    assert f"--output {log_dir}/browser" in line
    assert f"[artifacts={log_dir}/browser]" in line
    assert "[url=https://dinesafeviz.com]" not in line


def test_search_tests_are_skipped_on_stg02_for_now(e2e):
    """Search times out on stg02's 1 GiB VM right after a deploy. Skipped
    until the VM memory is tuned; remove this test when they're back on."""
    repo, env, log, _ = e2e
    assert iac_e2e(repo, env, "run").returncode == 0
    (line,) = [c for c in calls(log) if c.startswith("python ")]
    assert "-k not search and not establishment" in line


def test_failed_browser_tests_keep_stg02(e2e):
    repo, env, log, _ = e2e
    env["FAKE_PYTEST_EXIT"] = "1"
    assert iac_e2e(repo, env, "run").returncode == 1
    assert events(log)[-1] == "browser"
    assert not any(e.startswith("destroy-") for e in events(log))


def test_clean_on_a_gone_env_does_nothing(e2e):
    repo, env, log, _ = e2e
    result = iac_e2e(repo, env, "clean")
    assert result.returncode == 0
    assert "stg02 is already gone" in result.stdout
    assert events(log) == START


def test_clean_destroys_a_kept_env(e2e):
    repo, env, log, _ = e2e
    gone_results(env, 10, 0)
    assert iac_e2e(repo, env, "clean").returncode == 0
    assert events(log) == [*START, *DESTROY]


def test_clean_fails_if_stg02_is_still_there_after(e2e):
    repo, env, _, _ = e2e
    gone_results(env, 10, 10)
    result = iac_e2e(repo, env, "clean")
    assert result.returncode == 1
    assert "make dsv-iac-e2e-clean" in result.stderr


def test_a_held_lock_runs_nothing(e2e):
    """Review focus 5."""
    repo, env, log, cache = e2e
    lock = cache / "dsv-iac-e2e" / "lock"
    lock.parent.mkdir(parents=True)
    # Hold the lock from this test, as another run would: no timing involved.
    with open(lock, "w") as holder:
        fcntl.flock(holder, fcntl.LOCK_EX)
        result = iac_e2e(repo, env, "run")
    assert result.returncode == 4
    assert "another stg02 run" in result.stderr
    assert calls(log) == []


def test_a_stray_process_does_not_keep_the_lock(e2e, tmp_path):
    """A process left running by a step (like a stray Terraform provider)
    must not hold the lock and block the next run."""
    repo, env, log, _ = e2e
    pid_file = tmp_path / "orphan.pid"
    env.update({"FAKE_MAKE_ORPHAN": "dsv-infra", "FAKE_MAKE_FAIL": "dsv-infra",
                "FAKE_MAKE_ORPHAN_PID": str(pid_file)})
    try:
        assert iac_e2e(repo, env, "run").returncode == 1
        env.pop("FAKE_MAKE_FAIL")
        result = iac_e2e(repo, env, "clean")
        assert result.returncode == 0, result.stderr
    finally:
        os.kill(int(pid_file.read_text()), signal.SIGKILL)


def test_ctrl_c_keeps_stg02(e2e, tmp_path):
    """Review focus 2: Ctrl-C mid-build exits 130 and destroys nothing."""
    repo, env, log, _ = e2e
    started = tmp_path / "make-started"
    env.update({"FAKE_MAKE_HANG": "dsv-vms", "FAKE_MAKE_STARTED": str(started)})
    proc = subprocess.Popen([str(repo / "infra" / "scripts" / "iac-e2e.sh"), "run"],
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, start_new_session=True)
    try:
        # Wait for the fake make to say it is blocked, then interrupt it.
        deadline = time.monotonic() + 30
        while not started.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert started.exists(), "the fake make never reached dsv-vms"
        os.killpg(proc.pid, signal.SIGINT)  # what Ctrl-C sends: the whole group
        _, stderr = proc.communicate(timeout=30)
    finally:
        # Never leave the script or the fake make running if the test fails.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.communicate()  # reap it and close its pipes
    assert proc.returncode == 130
    assert "make dsv-iac-e2e-clean" in stderr
    assert not any(e.startswith("destroy-") for e in events(log))


def test_logs_are_private_to_the_owner(e2e):
    repo, env, _, cache = e2e
    assert iac_e2e(repo, env, "run").returncode == 0
    (log_dir,) = (cache / "dsv-iac-e2e" / "logs").iterdir()
    for path in [cache / "dsv-iac-e2e", log_dir, *log_dir.iterdir()]:
        assert path.stat().st_mode & 0o077 == 0, path
