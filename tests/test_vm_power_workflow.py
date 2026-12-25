"""The manual VM start/deallocate workflow (vm-power.yml). Its shell step runs for
real in bash, with the fake az. The rest is read as plain text, matching lines
by regex.
"""
import re

import pytest

from helpers import ROOT, calls, has_line, run_step

WORKFLOW = ROOT / ".github/workflows/vm-power.yml"
TEXT = WORKFLOW.read_text()


# --- Trigger and inputs ------------------------------------------------------

def test_starts_with_comment_and_manual_or_schedule_trigger():
    assert TEXT.startswith("# ")
    assert has_line(TEXT, r"^on:\n  workflow_dispatch:$")
    assert not has_line(TEXT, r"^  (push|pull_request\w*|workflow_run):")


def test_schedule_has_exactly_weeknight_and_saturday_crons():
    block = re.search(r"^  schedule:\n((?:    .*\n)+)", TEXT, re.MULTILINE)
    assert block
    crons = re.findall(r"cron: '([^']+)'", block.group(1))
    assert crons == ["0 4 * * 1-5", "30 9 * * 6"]


def test_schedule_matrix_is_stg_only():
    assert has_line(TEXT, r"^      fail-fast: false$")
    m = re.search(r"^        env: \$\{\{ github\.event_name == 'schedule' && fromJSON\('(\[.*?\])'\) \|\| fromJSON\(format\('\[\"\{0\}\"\]', inputs\.environment\)\) \}\}$", TEXT, re.MULTILINE)
    assert m
    assert m.group(1) == '["stg01"]'


def test_inputs_are_required_choices():
    for name, options in [("environment", "stg01, stg02, prod01"), ("action", "start, deallocate")]:
        block = re.search(rf"^      {name}:\n((?:        .*\n)+)", TEXT, re.MULTILINE)
        assert block, name
        body = block.group(1)
        assert "type: choice" in body
        assert f"options: [{options}]" in body
        assert "required: true" in body


# --- Permissions and environment ---------------------------------------------

def test_permissions_and_environment():
    assert has_line(TEXT, r"^permissions: (\{\}|\n  contents: read)$")
    assert has_line(TEXT, r"^    permissions:\n      id-token: write\n      contents: read$")
    assert has_line(TEXT, r"^    environment: \$\{\{ matrix\.env \}\}$")
    assert has_line(TEXT, r"^    concurrency: .*matrix\.env")
    assert has_line(TEXT, r"^    name: .*matrix\.env")


# --- Steps -------------------------------------------------------------------

def test_azure_login_uses_environment_secrets():
    assert has_line(TEXT, r"uses: azure/login@[0-9a-f]{40} # v\d")
    for key, var in [("client-id", "CLIENT_ID"), ("tenant-id", "TENANT_ID"), ("subscription-id", "SUBSCRIPTION_ID")]:
        assert has_line(TEXT, rf"^          {key}: \$\{{\{{ secrets\.AZURE_{var} \}}\}}$")


def test_run_step_gets_the_env_and_action_through_env():
    assert has_line(TEXT, r"^          DSV_ENV: \$\{\{ matrix\.env \}\}$")
    assert has_line(TEXT, r"^          VM_ACTION: \$\{\{ inputs\.action \|\| 'deallocate' \}\}$")
    # The step reads the env's naming file through these folders.
    assert has_line(TEXT, r"^          sparse-checkout: \|\n            infra/terraform/dsv/envs\n            infra/scripts\n            scripts\n")


@pytest.mark.parametrize("env_name", ["stg01", "stg02", "prod01"])
@pytest.mark.parametrize("action", ["start", "deallocate"])
def test_run_step_acts_on_the_chosen_vm_only(fake_env, env_name, action):
    env, log = fake_env
    result, _, _ = run_step(TEXT, "Start or deallocate the VM", env | {"DSV_ENV": env_name, "VM_ACTION": action})
    assert result.returncode == 0, result.stderr
    vm = f"--name vm-dsv-{env_name}-cac-001 --resource-group rg-dsv-{env_name}-cac-001"
    changes = [line for line in calls(log) if "get-instance-view" not in line]
    assert changes == [f"az vm {action} {vm}"]


# "stop" keeps the VM billed; only deallocate ends that.
@pytest.mark.parametrize("action", ["stop", "delete", ""])
def test_run_step_refuses_any_other_action(fake_env, action):
    env, log = fake_env
    result, _, _ = run_step(TEXT, "Start or deallocate the VM", env | {"DSV_ENV": "stg01", "VM_ACTION": action})
    assert result.returncode == 1
    assert calls(log) == []
