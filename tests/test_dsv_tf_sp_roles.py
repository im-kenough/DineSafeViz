"""infra/scripts/bootstrap/dsv-tf-sp-roles.sh with a fake az (tests/fakes)."""
import pytest

from helpers import ROOT, calls, run

SCRIPT = ROOT / "infra" / "scripts" / "bootstrap" / "dsv-tf-sp-roles.sh"
SUB = "00000000-0000-0000-0000-00000000000b"
APP = "00000000-0000-0000-0000-00000000000c"


@pytest.mark.parametrize("args", [(), (SUB,), ("sub-dsv-stg01", APP), (SUB, "my-app")])
def test_rejects_bad_arguments(fake_env, args):
    env, log = fake_env
    assert run([SCRIPT, *args], env).returncode == 2
    assert calls(log) == []


def test_adds_only_the_missing_role_with_its_condition(fake_env):
    env, log = fake_env
    env["FAKE_AZ_MISSING_ROLE"] = "Role Based Access Control Administrator"
    result = run([SCRIPT, SUB, APP], env)
    assert result.returncode == 0, result.stderr
    creates = [line for line in calls(log) if line.startswith("az role assignment create")]
    assert len(creates) == 1
    line = creates[0]
    assert "--role Role Based Access Control Administrator" in line
    assert f"--scope /subscriptions/{SUB}" in line
    assert "--assignee-principal-type ServicePrincipal" in line
    assert "--condition-version 2.0" in line
    # The condition covers both adding and removing assignments.
    assert "roleAssignments/write" in line and "@Request[" in line
    assert "roleAssignments/delete" in line and "@Resource[" in line


def test_condition_lists_every_allowed_role(fake_env):
    env, log = fake_env
    assert run([SCRIPT, SUB, APP], env).returncode == 0
    looked_up = [line for line in calls(log) if line.startswith("az role definition list")]
    for role in ["Key Vault Secrets User", "Key Vault Secrets Officer", "Storage Blob Data Contributor",
                 "Storage Blob Data Reader", "Virtual Machine Contributor"]:
        assert any(f"--name {role} " in line for line in looked_up), role
