"""infra/scripts/dsv-state-check.sh with fake terraform and az (tests/fakes)."""
import json
import shutil
import subprocess

import pytest

from helpers import ROOT, SECRETS, calls

STACKS = ["10-infra", "15-cloudflare", "20-vms"]
RG = {"resources": [{"type": "azurerm_resource_group", "name": "this",
                     "instances": [{"attributes": {"name": "rg-dsv-stg02"}}]}]}
EMPTY = {"resources": []}


@pytest.fixture
def check_repo(tmp_path, fake_env):
    """infra/scripts, empty stacks and stg02 settings in a temp repo, with a
    fake Key Vault holding SECRETS and a state dir for the fake terraform."""
    repo = tmp_path / "repo"
    shutil.copytree(ROOT / "infra" / "scripts", repo / "infra" / "scripts")
    dsv = repo / "infra" / "terraform" / "dsv"
    envs = dsv / "envs" / "stg02"
    envs.mkdir(parents=True)
    (envs / "backend.hcl").write_text('resource_group_name = "rg-dsv-tf-x"\n')
    for stack in STACKS:
        (dsv / stack).mkdir()
        (envs / f"{stack}.tfvars").write_text("")
    states, vault, tmp = tmp_path / "states", tmp_path / "kv", tmp_path / "tmp"
    for d in (states, vault, tmp):
        d.mkdir()
    for name, value in SECRETS.items():
        (vault / name).write_text(value)
    env, log = fake_env
    env.update({
        "DSV_ENV": "stg02", "ARM_CLIENT_ID": "sp-app-id", "ARM_TENANT_ID": "tenant",
        "ARM_CLIENT_SECRET": "sp-secret", "ARM_SUBSCRIPTION_ID": "sub",
        "FAKE_AZ_USER": "sp-app-id",  # already signed in, so az_login skips login
        "AZURE_CONFIG_DIR": str(tmp_path / "az"),
        "FAKE_TF_STATE_DIR": str(states), "FAKE_AZ_KV_SECRETS_DIR": str(vault),
        "FAKE_AZ_GROUP_EXISTS": "false", "TMPDIR": str(tmp),
    })
    return repo, env, log, states


def write_states(states, **by_stack):
    for stack, state in by_stack.items():
        (states / f"{stack.replace('_', '-')}.json").write_text(json.dumps(state))


def check(repo, env, *args):
    return subprocess.run([str(repo / "infra" / "scripts" / "dsv-state-check.sh"), *args],
                          env=env, capture_output=True, text=True, timeout=60)


@pytest.mark.parametrize("args", [(), ("full",), ("empty", "extra")])
def test_rejects_bad_arguments(check_repo, args):
    repo, env, log, _ = check_repo
    result = check(repo, env, *args)
    assert result.returncode == 2
    assert "usage" in result.stderr
    assert calls(log) == []


def test_must_run_through_dsv_env(check_repo):
    repo, env, log, _ = check_repo
    del env["DSV_ENV"]
    result = check(repo, env, "empty")
    assert result.returncode == 1
    assert "dsv-env.sh" in result.stderr


def test_empty_passes_for_a_never_applied_env(check_repo):
    repo, env, _, _ = check_repo
    result = check(repo, env, "empty")
    assert result.returncode == 0, result.stderr
    assert "no resources" in result.stdout


def test_empty_names_the_stack_that_still_has_resources(check_repo):
    repo, env, _, states = check_repo
    write_states(states, **{"10_infra": RG, "15_cloudflare": EMPTY})
    result = check(repo, env, "empty")
    assert result.returncode == 1
    assert "10-infra in stg02 still has 1 resources" in result.stdout
    assert "15-cloudflare" not in result.stdout


def test_gone_fails_while_the_resource_group_exists(check_repo):
    repo, env, log, _ = check_repo
    env["FAKE_AZ_GROUP_EXISTS"] = "true"
    result = check(repo, env, "gone")
    assert result.returncode == 1
    assert "rg-dsv-stg02 still exists" in result.stdout
    assert any(line.startswith("az group exists -n rg-dsv-stg02") for line in calls(log))


def test_gone_passes_when_state_and_group_are_gone(check_repo):
    repo, env, _, _ = check_repo
    result = check(repo, env, "gone")
    assert result.returncode == 0, result.stderr
    assert "rg-dsv-stg02 is gone" in result.stdout


def test_gone_with_resources_left_fails_before_asking_azure(check_repo):
    repo, env, log, states = check_repo
    write_states(states, **{"20_vms": RG})
    assert check(repo, env, "gone").returncode == 1
    assert not any(line.startswith("az group exists") for line in calls(log))


def test_secrets_passes_on_clean_state(check_repo):
    repo, env, log, states = check_repo
    write_states(states, **{"10_infra": RG})
    result = check(repo, env, "secrets")
    assert result.returncode == 0, result.stderr
    for name in SECRETS:
        assert f"clean: {name}" in result.stdout
    assert "storage keys in state: 0" in result.stdout
    assert any("--vault-name kv-dsv-stg02" in line for line in calls(log))


def test_secrets_names_a_leak_without_printing_it(check_repo):
    """Review focus 3."""
    repo, env, log, states = check_repo
    leaked = SECRETS["dsv-db-app-password"]
    write_states(states, **{"10_infra": {"resources": [{"instances": [{"attributes": {"value": leaked}}]}]}})
    result = check(repo, env, "secrets")
    assert result.returncode == 1
    assert "LEAK: dsv-db-app-password" in result.stdout
    assert leaked not in result.stdout + result.stderr
    assert leaked not in log.read_text()


def test_secrets_counts_storage_keys(check_repo):
    repo, env, _, states = check_repo
    write_states(states, **{"10_infra": {"resources": [{"instances": [{"attributes": {"primary_access_key": "k1"}}]}]}})
    result = check(repo, env, "secrets")
    assert result.returncode == 1
    assert "storage keys in state: 1" in result.stdout


def test_an_empty_secret_is_an_error_not_a_leak(check_repo, tmp_path):
    """Review focus 4: grep -f with an empty pattern matches every line."""
    repo, env, _, states = check_repo
    (tmp_path / "kv" / "dsv-tunnel-token").write_text("")
    write_states(states, **{"10_infra": RG})
    result = check(repo, env, "secrets")
    assert result.returncode == 1
    assert "dsv-tunnel-token is empty" in result.stderr
    assert "LEAK" not in result.stdout


def test_a_blank_line_in_a_secret_is_not_a_leak(check_repo, tmp_path):
    """A blank line inside a secret must not become an empty grep pattern."""
    repo, env, _, states = check_repo
    (tmp_path / "kv" / "dsv-tunnel-token").write_text("line-one\n\nline-two")
    write_states(states, **{"10_infra": RG})
    result = check(repo, env, "secrets")
    assert result.returncode == 0, result.stderr
    assert "clean: dsv-tunnel-token" in result.stdout


def test_state_copies_are_deleted(check_repo, tmp_path):
    repo, env, _, states = check_repo
    write_states(states, **{"10_infra": RG})
    check(repo, env, "secrets")
    assert list((tmp_path / "tmp").iterdir()) == []
