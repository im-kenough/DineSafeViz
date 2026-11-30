"""Structural checks of the manual VM start/deallocate workflow (vm-power.yml).

Reads the file as plain text (no YAML library in CI), matching lines by regex.
"""
import re

from helpers import ROOT

WORKFLOW = ROOT / ".github/workflows/vm-power.yml"
RUNBOOK = ROOT / "docs/how-to/deploy/vm-power.md"
TEXT = WORKFLOW.read_text()


def has_line(pattern):
    return re.search(pattern, TEXT, re.MULTILINE) is not None


# --- Trigger and inputs ------------------------------------------------------

def test_starts_with_comment_and_only_manual_trigger():
    assert TEXT.startswith("# ")
    assert has_line(r"^on:\n  workflow_dispatch:$")
    assert not has_line(r"^  (schedule|push|pull_request\w*|workflow_run):")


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
    assert has_line(r"^permissions: (\{\}|\n  contents: read)$")
    assert has_line(r"^    permissions:\n      id-token: write\n      contents: read$")
    assert has_line(r"^    environment: \$\{\{ inputs\.environment \}\}$")
    assert has_line(r"^concurrency: .*inputs\.environment")


# --- Steps -------------------------------------------------------------------

def test_every_action_is_sha_pinned_with_version_comment():
    uses = re.findall(r"uses: (\S+)(.*)$", TEXT, re.MULTILINE)
    assert uses
    for ref, rest in uses:
        assert re.fullmatch(r"[^@\s]+@[0-9a-f]{40}", ref), ref
        assert re.fullmatch(r" # v\d.*", rest), ref


def test_azure_login_uses_environment_vars():
    assert has_line(r"uses: azure/login@[0-9a-f]{40} # v\d")
    for key, var in [("client-id", "CLIENT_ID"), ("tenant-id", "TENANT_ID"), ("subscription-id", "SUBSCRIPTION_ID")]:
        assert has_line(rf"^          {key}: \$\{{\{{ vars\.AZURE_{var} \}}\}}$")


def test_run_step_uses_env_vars_and_never_stops():
    assert has_line(r"^          DSV_ENV: \$\{\{ inputs\.environment \}\}$")
    assert has_line(r"^          VM_ACTION: \$\{\{ inputs\.action \}\}$")
    script = TEXT.split("        run: |\n", 1)[1]
    assert "${{" not in script
    assert "az vm stop" not in TEXT
    assert "start|deallocate) ;;" in script
    assert 'vm01-dsv-${DSV_ENV}' in script
    assert 'rg-dsv-${DSV_ENV}' in script


# --- Runbook -----------------------------------------------------------------

def test_runbook_exists():
    assert RUNBOOK.is_file()
