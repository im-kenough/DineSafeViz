"""Structural checks of the manual VM start/deallocate workflow (vm-power.yml).

Reads the file as plain text (no YAML library in CI), matching lines by regex.
"""
import re

from helpers import ROOT, has_line

WORKFLOW = ROOT / ".github/workflows/vm-power.yml"
RUNBOOK = ROOT / "docs/how-to/deploy/vm-power.md"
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


def test_run_step_uses_env_vars_and_never_stops():
    assert has_line(TEXT, r"^          DSV_ENV: \$\{\{ matrix\.env \}\}$")
    assert has_line(TEXT, r"^          VM_ACTION: \$\{\{ inputs\.action \|\| 'deallocate' \}\}$")
    script = TEXT.split("        run: |\n", 1)[1]
    assert "az vm stop" not in TEXT
    assert "start|deallocate) ;;" in script
    # The names come from the env's committed naming file, not the workflow.
    assert has_line(TEXT, r"^          sparse-checkout: \|\n            infra/terraform/dsv/envs\n            infra/scripts\n            scripts\n")
    assert "source infra/scripts/lib.sh" in script
    assert 'load_naming "${DSV_ENV}"' in script
    assert 'vm=(--name "vm-${DSV_WORKLOAD}-${DSV_ENV}-${DSV_REGION_CODE}-001" --resource-group "rg-$(dsv_name)")' in script
    assert "naming.conf" not in script
    assert "prefix=" not in script
    assert "cac-001" not in TEXT


# --- Runbook -----------------------------------------------------------------

def test_runbook_exists():
    assert RUNBOOK.is_file()
