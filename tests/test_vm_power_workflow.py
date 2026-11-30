"""Structural checks of the manual VM start/deallocate workflow (vm-power.yml)."""
import re

import yaml

from helpers import ROOT

WORKFLOW = ROOT / ".github/workflows/vm-power.yml"
RUNBOOK = ROOT / "docs/how-to/deploy/vm-power.md"
SHA_PIN = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")


def load():
    return yaml.safe_load(WORKFLOW.read_text())


def job():
    (only,) = load()["jobs"].values()
    return only


# --- Trigger and inputs ------------------------------------------------------

def test_starts_with_comment_and_only_manual_trigger():
    assert WORKFLOW.read_text().startswith("# ")
    # PyYAML reads the bare key "on" as boolean True.
    triggers = load()[True]
    assert list(triggers) == ["workflow_dispatch"]


def test_inputs_are_required_choices():
    inputs = load()[True]["workflow_dispatch"]["inputs"]
    assert inputs["environment"]["type"] == "choice"
    assert inputs["environment"]["options"] == ["stg01", "stg02", "prod01"]
    assert inputs["action"]["type"] == "choice"
    assert inputs["action"]["options"] == ["start", "deallocate"]
    assert inputs["environment"]["required"] is True
    assert inputs["action"]["required"] is True


# --- Permissions and environment ---------------------------------------------

def test_permissions_and_environment():
    assert load()["permissions"] in ({}, {"contents": "read"})
    assert job()["permissions"] == {"id-token": "write", "contents": "read"}
    assert job()["environment"] == "${{ inputs.environment }}"
    assert "inputs.environment" in load()["concurrency"]


# --- Steps -------------------------------------------------------------------

def test_every_action_is_sha_pinned_with_version_comment():
    text = WORKFLOW.read_text()
    uses = [s["uses"] for s in job()["steps"] if "uses" in s]
    assert uses
    for ref in uses:
        assert SHA_PIN.match(ref), ref
        assert re.search(re.escape(ref) + r" # v\d", text), ref


def test_azure_login_uses_environment_vars():
    (login,) = [s for s in job()["steps"] if s.get("uses", "").startswith("azure/login@")]
    assert login["with"] == {
        "client-id": "${{ vars.AZURE_CLIENT_ID }}",
        "tenant-id": "${{ vars.AZURE_TENANT_ID }}",
        "subscription-id": "${{ vars.AZURE_SUBSCRIPTION_ID }}",
    }


def test_run_step_uses_env_vars_and_never_stops():
    (step,) = [s for s in job()["steps"] if "run" in s]
    script = step["run"]
    assert "${{" not in script
    assert step["env"]["DSV_ENV"] == "${{ inputs.environment }}"
    assert step["env"]["VM_ACTION"] == "${{ inputs.action }}"
    assert "az vm stop" not in script
    assert 'vm01-dsv-${DSV_ENV}' in script
    assert 'rg-dsv-${DSV_ENV}' in script


# --- Runbook -----------------------------------------------------------------

def test_runbook_exists():
    assert RUNBOOK.is_file()
