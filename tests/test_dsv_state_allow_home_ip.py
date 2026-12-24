"""infra/scripts/dsv-state-allow-home-ip.sh with a fake az (tests/fakes)."""
import pytest

from helpers import calls, make_infra_repo, ran, run

BACKEND = 'resource_group_name  = "rg-iac-stg02-cac-001"\nstorage_account_name = "stiacstg02cac001"\ncontainer_name       = "tfstate"\n'
RULE = "-g rg-iac-stg02-cac-001 --account-name stiacstg02cac001 --ip-address"


@pytest.fixture
def state_env(tmp_path, sp_env):
    env, log = sp_env
    repo = make_infra_repo(tmp_path)
    (repo / "infra/terraform/dsv/envs/stg02/backend.hcl").write_text(BACKEND)
    env |= {"TF_VAR_home_ip": "198.51.100.23", "FAKE_AZ_STATE_IPS": "203.0.113.7"}
    return repo / "infra/scripts/dsv-state-allow-home-ip.sh", env, log


def test_new_home_ip_replaces_the_old_one(state_env):
    script, env, log = state_env
    result = run([script], env)
    assert result.returncode == 0, result.stderr
    lines = calls(log)
    add = lines.index(f"az storage account network-rule add {RULE} 198.51.100.23 -o none")
    remove = lines.index(f"az storage account network-rule remove {RULE} 203.0.113.7 -o none")
    # The state must be readable before Terraform starts.
    assert add < next(i for i, line in enumerate(lines) if line.startswith("az storage blob list")) < remove


def test_ip_already_allowed_changes_nothing(state_env):
    script, env, log = state_env
    result = run([script], env | {"FAKE_AZ_STATE_IPS": "198.51.100.23"})
    assert result.returncode == 0, result.stderr
    assert "already allows" in result.stdout
    assert not ran(calls(log), "az storage account network-rule add")
    assert not ran(calls(log), "az storage account network-rule remove")


def test_old_ip_is_removed_even_if_the_new_one_is_already_allowed(state_env):
    """An earlier run can stop after adding the new IP, before removing the old one."""
    script, env, log = state_env
    result = run([script], env | {"FAKE_AZ_STATE_IPS": "203.0.113.7\n198.51.100.23"})
    assert result.returncode == 0, result.stderr
    removed = [line for line in calls(log) if line.startswith("az storage account network-rule remove")]
    assert removed == [f"az storage account network-rule remove {RULE} 203.0.113.7 -o none"]


def test_account_without_a_firewall_warns_and_goes_on(state_env):
    script, env, log = state_env
    result = run([script], env | {"FAKE_AZ_STATE_ACTION": "Allow"})
    assert result.returncode == 0, result.stderr
    assert "dsv-tf-state.sh" in result.stderr
    assert not ran(calls(log), "az storage account network-rule")


def test_failed_lookup_stops(state_env):
    script, env, _ = state_env
    result = run([script], env | {"FAKE_AZ_FAIL": "storage account"})
    assert result.returncode == 1
    assert "stiacstg02cac001" in result.stderr


def test_must_run_through_dsv_env(state_env):
    script, env, log = state_env
    del env["DSV_ENV"]
    result = run([script], env)
    assert result.returncode == 1
    assert "dsv-env.sh" in result.stderr
    assert calls(log) == []
