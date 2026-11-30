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
    # Only groups and service principals may get the roles, never a user.
    for source in ("Request", "Resource"):
        assert (f"@{source}[Microsoft.Authorization/roleAssignments:PrincipalType] "
                "ForAnyOfAnyValues:StringEqualsIgnoreCase {'Group', 'ServicePrincipal'}") in line


def test_condition_lists_every_allowed_role(fake_env):
    env, log = fake_env
    assert run([SCRIPT, SUB, APP], env).returncode == 0
    looked_up = [line for line in calls(log) if line.startswith("az role definition list")]
    for role in ["Key Vault Secrets User", "Key Vault Secrets Officer", "Storage Blob Data Contributor",
                 "Storage Blob Data Reader", "Virtual Machine Contributor"]:
        assert any(f"--name {role} " in line for line in looked_up), role


ROLE = "dsv Terraform Contributor"


def role_def_json(log):
    """The role JSON the fake az logged for role definition create or update."""
    return "\n".join(line for line in log.read_text().splitlines() if line.startswith("role-definition: "))


def test_creates_the_custom_role_when_missing(fake_env):
    env, log = fake_env
    env["FAKE_AZ_MISSING_ROLE_DEF"] = ROLE
    assert run([SCRIPT, SUB, APP], env).returncode == 0
    lines = calls(log)
    assert any(line.startswith("az role definition list --name Contributor") for line in lines)
    assert any(line.startswith("az role definition create") for line in lines)
    assert not any(line.startswith("az role definition update") for line in lines)
    role_json = role_def_json(log)
    assert "Microsoft.Storage/storageAccounts/listKeys/action" in role_json
    assert "Microsoft.Storage/storageAccounts/regeneratekey/action" in role_json
    assert "Microsoft.Authorization/*/Delete" in role_json
    assert ROLE in role_json and f"/subscriptions/{SUB}" in role_json


def test_updates_the_custom_role_when_present(fake_env):
    env, log = fake_env
    assert run([SCRIPT, SUB, APP], env).returncode == 0
    lines = calls(log)
    assert any(line.startswith("az role definition update") for line in lines)
    assert not any(line.startswith("az role definition create") for line in lines)
    assert "Microsoft.Storage/storageAccounts/listKeys/action" in role_def_json(log)


def test_assigns_the_custom_role_not_contributor(fake_env):
    env, log = fake_env
    env["FAKE_AZ_MISSING_ROLE"] = ROLE
    assert run([SCRIPT, SUB, APP], env).returncode == 0
    creates = [line for line in calls(log) if line.startswith("az role assignment create")]
    assert len(creates) == 1
    assert f"--role {ROLE} --scope /subscriptions/{SUB}" in creates[0]


def test_removes_contributor_when_present(fake_env):
    env, log = fake_env
    assert run([SCRIPT, SUB, APP], env).returncode == 0
    deletes = [line for line in calls(log) if line.startswith("az role assignment delete")]
    assert len(deletes) == 1
    assert "--role Contributor " in deletes[0] and f"--scope /subscriptions/{SUB}" in deletes[0]
    assert "--assignee " in deletes[0]


def test_rerun_changes_no_assignments(fake_env):
    env, log = fake_env
    env["FAKE_AZ_MISSING_ROLE"] = "Contributor"
    assert run([SCRIPT, SUB, APP], env).returncode == 0
    lines = calls(log)
    assert not any(line.startswith(("az role assignment create", "az role assignment delete")) for line in lines)
