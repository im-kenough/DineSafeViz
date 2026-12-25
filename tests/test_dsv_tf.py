"""infra/scripts/dsv-tf.sh with a fake terraform (tests/fakes)."""
import re
import stat
from pathlib import Path

import pytest

from helpers import calls, first, make_infra_repo, ran, run


@pytest.fixture
def tf_repo(tmp_path, fake_env):
    """infra/scripts plus empty stacks and stg02/stg01 settings, in a temp repo."""
    repo = make_infra_repo(tmp_path, ("stg02", "stg01"))
    env, log = fake_env
    env["DSV_ENV"] = "stg02"
    return repo, env, log


def dsv_tf(repo, env, *args, answer=None):
    return run([repo / "infra" / "scripts" / "dsv-tf.sh", *args], env, input=answer)


@pytest.mark.parametrize("args", [(), ("10-infra",), ("30-db", "apply"), ("10-infra", "import"), ("10-infra", "state"), ("../x", "plan")])
def test_rejects_bad_arguments(tf_repo, args):
    repo, env, log = tf_repo
    result = dsv_tf(repo, env, *args)
    assert result.returncode == 2
    assert "usage" in result.stderr
    assert calls(log) == []


def test_must_run_through_dsv_env(tf_repo):
    repo, env, log = tf_repo
    del env["DSV_ENV"]
    result = dsv_tf(repo, env, "10-infra", "plan")
    assert result.returncode == 1
    assert "dsv-env.sh" in result.stderr
    assert calls(log) == []


def test_missing_backend_file_names_the_example(tf_repo):
    repo, env, log = tf_repo
    (repo / "infra/terraform/dsv/envs/stg02/backend.hcl").unlink()
    result = dsv_tf(repo, env, "10-infra", "plan")
    assert result.returncode == 1
    assert "backend.hcl.example" in result.stderr
    assert calls(log) == []


def test_init_uses_the_env_backend_and_stack_key(tf_repo):
    repo, env, log = tf_repo
    assert dsv_tf(repo, env, "10-infra", "plan").returncode == 0
    init = next(line for line in calls(log) if " init " in line)
    dsv = repo / "infra" / "terraform" / "dsv"
    assert f"-chdir={dsv}/10-infra" in init
    assert "-reconfigure" in init
    assert f"-backend-config={dsv}/envs/stg02/backend.hcl" in init
    assert "-backend-config=key=dsv/stg02/10-infra.tfstate" in init


def test_each_env_has_its_own_terraform_data_dir(tf_repo):
    """Review focus 1: env=stg01 after env=stg02 must never reuse stg02's backend."""
    repo, env, log = tf_repo
    assert dsv_tf(repo, env, "10-infra", "plan").returncode == 0
    assert dsv_tf(repo, env | {"DSV_ENV": "stg01"}, "10-infra", "plan").returncode == 0
    dirs = [line.rsplit("TF_DATA_DIR=", 1)[1] for line in calls(log) if " init " in line]
    assert dirs == [f"{env['HOME']}/.cache/dsv/tf/stg02/10-infra",
                    f"{env['HOME']}/.cache/dsv/tf/stg01/10-infra"]


def test_only_you_can_read_the_data_dir_and_plan(tf_repo):
    repo, env, _ = tf_repo
    assert dsv_tf(repo, env, "10-infra", "plan").returncode == 0
    data_dir = Path(env["HOME"]) / ".cache/dsv/tf/stg02/10-infra"
    assert stat.S_IMODE(data_dir.stat().st_mode) == 0o700


def test_apply_shows_the_plan_then_applies_exactly_that_plan(tf_repo):
    repo, env, log = tf_repo
    result = dsv_tf(repo, env, "20-vms", "apply", answer="yes\n")
    assert result.returncode == 0, result.stderr
    lines = calls(log)
    plan = lines[first(lines, "terraform") + 1]
    assert " plan " in plan
    # Each run has its own plan file, so two runs can't swap plans.
    plan_file = re.search(r"-out=(\S+)", plan)[1]
    assert re.fullmatch(re.escape(f"{env['HOME']}/.cache/dsv/tf/stg02/20-vms/plan.") + r"\w{6}", plan_file)
    assert "-var-file=" in plan and "envs/stg02/20-vms.tfvars" in plan
    assert "-detailed-exitcode" in plan
    assert f"apply -input=false {plan_file}" in lines[-1]


@pytest.mark.parametrize("action", ["plan", "apply", "destroy"])
def test_20_vms_plan_gets_the_backend_var_file(tf_repo, action):
    """20-vms reads 10-infra's state, so its plan needs the backend's account."""
    repo, env, log = tf_repo
    assert dsv_tf(repo, env, "20-vms", action, answer="yes\n").returncode == 0
    plan = next(line for line in calls(log) if " plan " in line)
    assert "-var-file=" in plan and "envs/stg02/20-vms.tfvars" in plan
    assert "envs/stg02/backend.hcl" in plan


@pytest.mark.parametrize("stack", ["10-infra", "15-cloudflare"])
def test_other_stacks_plan_without_the_backend_var_file(tf_repo, stack):
    repo, env, log = tf_repo
    assert dsv_tf(repo, env, stack, "plan").returncode == 0
    plan = next(line for line in calls(log) if " plan " in line)
    assert "backend.hcl" not in plan


@pytest.mark.parametrize("answer", ["no\n", "", "y\n"])
def test_anything_but_yes_applies_nothing(tf_repo, answer):
    repo, env, log = tf_repo
    result = dsv_tf(repo, env, "10-infra", "apply", answer=answer)
    assert result.returncode == 1
    assert "nothing applied" in result.stderr
    assert not any(" apply " in line for line in calls(log))


def test_auto_approve_applies_without_asking(tf_repo):
    repo, env, log = tf_repo
    result = dsv_tf(repo, env | {"AUTO_APPROVE": "1"}, "10-infra", "apply", answer="")
    assert result.returncode == 0, result.stderr
    assert any(" apply " in line for line in calls(log))


def test_no_changes_asks_nothing_and_applies_nothing(tf_repo):
    repo, env, log = tf_repo
    result = dsv_tf(repo, env | {"FAKE_TF_PLAN_EXIT": "0"}, "10-infra", "apply", answer="")
    assert result.returncode == 0, result.stderr
    assert "up to date" in result.stdout
    assert not any(" apply " in line for line in calls(log))


def test_failed_plan_applies_nothing(tf_repo):
    repo, env, log = tf_repo
    result = dsv_tf(repo, env | {"FAKE_TF_PLAN_EXIT": "1"}, "10-infra", "apply", answer="yes\n")
    assert result.returncode == 1
    assert not any(" apply " in line for line in calls(log))


def test_destroy_plans_a_destroy(tf_repo):
    repo, env, log = tf_repo
    assert dsv_tf(repo, env, "15-cloudflare", "destroy", answer="yes\n").returncode == 0
    plan = next(line for line in calls(log) if " plan " in line)
    assert "-destroy" in plan


def test_plan_only_plans(tf_repo):
    repo, env, log = tf_repo
    assert dsv_tf(repo, env, "10-infra", "plan").returncode == 0
    assert ran(calls(log), "terraform")
    assert not any(" apply " in line for line in calls(log))


def test_pull_prints_the_state_and_changes_nothing(tf_repo, tmp_path):
    repo, env, log = tf_repo
    states = tmp_path / "states"
    states.mkdir()
    (states / "20-vms.json").write_text('{"resources": []}\n')
    env["FAKE_TF_STATE_DIR"] = str(states)
    result = dsv_tf(repo, env, "20-vms", "pull")
    assert result.returncode == 0, result.stderr
    assert result.stdout == '{"resources": []}\n'
    lines = calls(log)
    assert " state pull " in lines[-1]
    assert not any(" plan " in line or " apply " in line for line in lines)
