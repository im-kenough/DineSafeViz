"""infra/scripts/dsv-kv-allow-home-ip.sh with a fake az (tests/fakes).

Terraform refreshes Key Vault secrets through the vault's data plane, which
its firewall blocks for any IP it doesn't allow. So after your home IP
changes, make dsv-infra lets the new IP in through the control plane first.
"""
import pytest

from helpers import ROOT, calls, run

SCRIPT = ROOT / "infra" / "scripts" / "dsv-kv-allow-home-ip.sh"


@pytest.fixture
def kv_env(tmp_path, fake_env):
    env, log = fake_env
    env |= {
        "DSV_ENV": "stg02",
        "TF_VAR_home_ip": "198.51.100.23",
        "ARM_CLIENT_ID": "app-id-1",
        "ARM_CLIENT_SECRET": "sp-secret",
        "ARM_TENANT_ID": "tenant-1",
        "ARM_SUBSCRIPTION_ID": "sub-1",
        "AZURE_CONFIG_DIR": str(tmp_path / "az"),
        "FAKE_AZ_USER": "app-id-1",
        "FAKE_AZ_KV_NAME": "kv-dsv-stg02",
        "FAKE_AZ_KV_IP_RULES": "203.0.113.7/32",
    }
    return env, log


def adds(log):
    return [line for line in calls(log) if line.startswith("az keyvault network-rule add")]


def test_new_home_ip_is_let_in_before_terraform_runs(kv_env):
    env, log = kv_env
    result = run([SCRIPT], env)
    assert result.returncode == 0, result.stderr
    assert adds(log) == ["az keyvault network-rule add -n kv-dsv-stg02 --ip-address 198.51.100.23/32 -o none"]


@pytest.mark.parametrize("rules", ["198.51.100.23/32", "198.51.100.23", "203.0.113.7/32\n198.51.100.23/32"])
def test_ip_already_allowed_changes_nothing(kv_env, rules):
    env, log = kv_env
    result = run([SCRIPT], env | {"FAKE_AZ_KV_IP_RULES": rules})
    assert result.returncode == 0, result.stderr
    assert "already allows" in result.stdout
    assert adds(log) == []


def test_first_build_has_no_vault_yet(kv_env):
    env, log = kv_env
    result = run([SCRIPT], env | {"FAKE_AZ_KV_NAME": ""})
    assert result.returncode == 0, result.stderr
    assert adds(log) == []
    assert not any(line.startswith("az keyvault show") for line in calls(log))


def test_failed_vault_lookup_is_not_taken_for_no_vault(kv_env):
    env, log = kv_env
    result = run([SCRIPT], env | {"FAKE_AZ_FAIL": "keyvault list"})
    assert result.returncode == 1
    assert "can't list the Key Vaults" in result.stderr
    assert "doesn't exist yet" not in result.stdout
    assert adds(log) == []


def test_must_run_through_dsv_env(kv_env):
    env, log = kv_env
    del env["DSV_ENV"]
    result = run([SCRIPT], env)
    assert result.returncode == 1
    assert "dsv-env.sh" in result.stderr
    assert calls(log) == []


def test_signs_out_at_the_end(kv_env):
    env, log = kv_env
    assert run([SCRIPT], env).returncode == 0
    assert calls(log)[-1] == "az logout"
