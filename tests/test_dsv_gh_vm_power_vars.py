"""infra/scripts/dsv-gh-vm-power-vars.sh with fake az and gh."""
import pytest

from helpers import ROOT, calls, ran, run

SCRIPT = ROOT / "infra" / "scripts" / "dsv-gh-vm-power-vars.sh"


@pytest.fixture
def gh_env(sp_env):
    env, log = sp_env
    env["FAKE_AZ_APP_ID"] = "e5a1c3b7-4d92-48f6-b0a3-96c27d81f4e0"
    return env, log


def test_sets_the_three_secrets_on_the_env_github_environment(gh_env):
    env, log = gh_env
    result = run([SCRIPT], env)
    assert result.returncode == 0, result.stderr
    lines = calls(log)
    assert ran(lines, "az ad app list --display-name app-dsv-stg02-cac-001-gh-vm-power")
    assert f"gh secret set AZURE_CLIENT_ID --env stg02 --body {env['FAKE_AZ_APP_ID']}" in lines
    assert f"gh secret set AZURE_TENANT_ID --env stg02 --body {env['ARM_TENANT_ID']}" in lines
    assert f"gh secret set AZURE_SUBSCRIPTION_ID --env stg02 --body {env['ARM_SUBSCRIPTION_ID']}" in lines


def test_no_app_sets_nothing(gh_env):
    env, log = gh_env
    result = run([SCRIPT], env | {"FAKE_AZ_APP_ID": ""})
    assert result.returncode != 0
    assert "Apply 10-infra first" in result.stderr
    assert not ran(calls(log), "gh secret")


def test_gh_failure_stops_before_setting_secrets(gh_env):
    env, log = gh_env
    result = run([SCRIPT], env | {"FAKE_GH_EXIT": "1"})
    assert result.returncode != 0
    assert not ran(calls(log), "gh secret")


# A PUT without settings could clear the reviewers of an Environment that has them.
def test_existing_github_environment_is_left_alone(gh_env):
    env, log = gh_env
    assert run([SCRIPT], env).returncode == 0
    assert not ran(calls(log), "gh api -X PUT")


def test_missing_github_environment_is_created(gh_env):
    env, log = gh_env
    result = run([SCRIPT], env | {"FAKE_GH_NO_ENV": "1", "FAKE_GH_REVIEWER_RULES": "0"})
    assert result.returncode == 0, result.stderr
    assert "gh api -X PUT repos/{owner}/{repo}/environments/stg02" in calls(log)
    assert ran(calls(log), "gh secret set AZURE_CLIENT_ID")


def test_prod_without_a_required_reviewer_gets_no_secrets(gh_env):
    env, log = gh_env
    prod = env | {"DSV_ENV": "prod01"}
    result = run([SCRIPT], prod | {"FAKE_GH_REVIEWER_RULES": "0"})
    assert result.returncode != 0
    assert "Required reviewers" in result.stderr
    assert not ran(calls(log), "gh secret")
    result = run([SCRIPT], prod)
    assert result.returncode == 0, result.stderr
    assert ran(calls(log), "gh secret set AZURE_CLIENT_ID --env prod01")
