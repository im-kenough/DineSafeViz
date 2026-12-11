"""infra/scripts/dsv-gh-vm-power-vars.sh with fake az and gh."""
import pytest

from helpers import ROOT, calls, ran, run

SCRIPT = ROOT / "infra" / "scripts" / "dsv-gh-vm-power-vars.sh"


@pytest.fixture
def gh_env(sp_env):
    env, log = sp_env
    env["FAKE_AZ_APP_ID"] = "client-9"
    return env, log


def test_sets_the_three_vars_on_the_env_github_environment(gh_env):
    env, log = gh_env
    result = run([SCRIPT], env)
    assert result.returncode == 0, result.stderr
    lines = calls(log)
    assert ran(lines, "az ad app list --display-name app-dsv-stg02-cac-001-gh-vm-power")
    assert ran(lines, "gh api -X PUT repos/{owner}/{repo}/environments/stg02")
    assert "gh secret set AZURE_CLIENT_ID --env stg02 --body client-9" in lines
    assert "gh secret set AZURE_TENANT_ID --env stg02 --body tenant-1" in lines
    assert "gh secret set AZURE_SUBSCRIPTION_ID --env stg02 --body sub-1" in lines


def test_no_app_sets_nothing(gh_env):
    env, log = gh_env
    result = run([SCRIPT], env | {"FAKE_AZ_APP_ID": ""})
    assert result.returncode != 0
    assert "Apply 10-infra first" in result.stderr
    assert not ran(calls(log), "gh variable")


def test_gh_failure_stops_before_setting_vars(gh_env):
    env, log = gh_env
    result = run([SCRIPT], env | {"FAKE_GH_EXIT": "1"})
    assert result.returncode != 0
    assert not ran(calls(log), "gh variable")
