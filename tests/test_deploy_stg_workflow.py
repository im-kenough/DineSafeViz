"""Structural checks of the deploy-stg job in ci.yml (deploy main to stg).

Reads the file as plain text (no YAML library in CI), matching lines by regex.
"""
import os
import re

import pytest

from helpers import ROOT, has_line, run, run_scripts

CI = (ROOT / ".github/workflows/ci.yml").read_text()
VM_POWER = (ROOT / ".github/workflows/vm-power.yml").read_text()

# The deploy-stg job runs from its header to the next top-level job (or EOF).
_match = re.search(r"^  deploy-stg:\n((?:(?:    .*)?\n)+)", CI, re.MULTILINE)
JOB = _match.group(1) if _match else ""


# --- Trigger, permissions, environment ----------------------------------------

def test_job_runs_after_publish_on_main_push():
    assert JOB
    assert has_line(JOB, r"^    needs: publish-images$")
    assert has_line(JOB, r"^    if: github\.event_name == 'push' && github\.ref == 'refs/heads/main'$")


def test_environment_permissions_and_concurrency():
    assert has_line(JOB, r"^    environment: \$\{\{ vars\.CD_TARGET_ENV \}\}$")
    assert has_line(JOB, r"^    permissions:\n      id-token: write\n      contents: read\n    \S")
    assert has_line(JOB, r"^    concurrency:\n      group: deploy-stg\n      cancel-in-progress: false$")


def test_azure_login_pinned_like_vm_power():
    sha = re.search(r"uses: azure/login@([0-9a-f]{40})", VM_POWER).group(1)
    assert has_line(JOB, rf"uses: azure/login@{sha} # v\d")
    for key, var in [("client-id", "CLIENT_ID"), ("tenant-id", "TENANT_ID"), ("subscription-id", "SUBSCRIPTION_ID")]:
        assert has_line(JOB, rf"^          {key}: \$\{{\{{ secrets\.AZURE_{var} \}}\}}$")


# --- Skip steps ---------------------------------------------------------------

def test_stale_run_check_skips_when_main_moved_on():
    assert has_line(JOB, r"^          GH_TOKEN: \$\{\{ github\.token \}\}$")
    assert has_line(JOB, r"^          COMMIT_SHA: \$\{\{ github\.sha \}\}$")
    assert has_line(JOB, r"^          REPO: \$\{\{ github\.repository \}\}$")
    assert 'gh api "repos/${REPO}/commits/main" --jq .sha' in JOB
    assert re.search(r"newer commit on main.*skipped.*GITHUB_STEP_SUMMARY", JOB)
    assert has_line(JOB, r"^        if: steps\.fresh\.outputs\.current == 'true'")


def test_power_state_check_skips_when_vm_off():
    assert 'az vm get-instance-view --name "${VM}" --resource-group "${RG}"' in JOB
    assert "PowerState/running" in JOB
    assert re.search(r"VM off, deploy skipped.*GITHUB_STEP_SUMMARY", JOB)
    assert has_line(JOB, r"^        if: steps\.power\.outputs\.running == 'true'$")


def step_script(word):
    """The one deploy-stg run script that contains word."""
    [body] = [b for b in run_scripts(JOB) if word in b]
    return body


def run_step(word, env_name, tmp_path):
    """Runs the step's script in bash from the repo root, like the runner does."""
    output = tmp_path / "github_output"
    output.write_text("")
    env = {"PATH": os.environ["PATH"], "DSV_ENV": env_name, "GITHUB_OUTPUT": str(output)}
    result = run(["bash", "-c", step_script(word)], env, cwd=ROOT)
    return result, output.read_text()


def test_checkout_fetches_naming_and_libs_first():
    assert has_line(JOB, r"^          sparse-checkout: \|\n            infra/terraform/dsv/envs\n            infra/scripts\n            scripts\n")
    # The stg check needs the lib, so the checkout runs first, on every run.
    assert JOB.index("actions/checkout@") < JOB.index("Check CD_TARGET_ENV is a stg environment")
    checkout = re.search(r"- name: [^\n]*\n((?:        .*\n)*?)        uses: actions/checkout@", JOB)
    assert checkout and "if:" not in checkout.group(1)
    assert has_line(JOB, r"^          persist-credentials: false$")


def test_vm_names_come_from_lib():
    body = step_script("load_naming")
    assert "source infra/scripts/lib.sh" in body
    assert 'load_naming "${DSV_ENV}"' in body
    assert 'echo "rg=rg-$(dsv_name)"' in body
    assert 'echo "vm=vm-${DSV_WORKLOAD}-${DSV_ENV}-${DSV_REGION_CODE}-001"' in body
    assert "naming.conf" not in body
    assert "cac-001" not in JOB


@pytest.mark.parametrize("env_name", ["stg01", "prod01"])
def test_vm_names_step_prints_caf_names(env_name, tmp_path):
    result, output = run_step("load_naming", env_name, tmp_path)
    assert result.returncode == 0, result.stderr
    assert output.splitlines() == [f"rg=rg-dsv-{env_name}-cac-001", f"vm=vm-dsv-{env_name}-cac-001"]


def test_target_env_must_be_stg():
    assert has_line(JOB, r"^          DSV_ENV: \$\{\{ vars\.CD_TARGET_ENV \}\}$")
    body = step_script("env_type_of")
    assert "source infra/scripts/lib.sh" in body
    assert '[[ $(env_type_of "${DSV_ENV}") == stg ]]' in body
    assert "^stg[0-9]*$" not in JOB
    assert re.search(r"not a stg environment.*\n\s+exit 1", JOB)


@pytest.mark.parametrize("env_name, ok", [("stg01", True), ("stg02", True), ("prod01", False), ("dev", False), ("bogus", False)])
def test_stg_check_step_accepts_only_stg(env_name, ok, tmp_path):
    result, _ = run_step("env_type_of", env_name, tmp_path)
    assert (result.returncode == 0) == ok, result.stderr
    if not ok:
        assert "not a stg environment" in result.stderr


# --- Deploy -------------------------------------------------------------------

def test_deploy_runs_command_and_fails_unless_exit_zero():
    assert "az vm run-command invoke" in JOB
    assert "--command-id RunShellScript" in JOB
    assert r"""runuser -l dsv-vm-admin -c 'cd ~/DineSafeViz && scripts/deploy.sh ${DSV_ENV} main'; echo \"DSV_DEPLOY_EXIT=\$?\"""" in JOB
    assert '--query "value[0].message" -o tsv' in JOB
    assert "DSV_DEPLOY_EXIT=" in JOB
    assert re.search(r'if \[ "\$\{deploy_exit\}" != "0" \]; then', JOB)
    assert re.search(r"Deploy .*GITHUB_STEP_SUMMARY", JOB)


def test_missing_app_fails_with_install_hint():
    assert "if [ -d /home/dsv-vm-admin/DineSafeViz ]; then" in JOB
    assert "else echo DSV_APP_NOT_INSTALLED; fi" in JOB
    assert '[[ "${message}" == *DSV_APP_NOT_INSTALLED* ]]' in JOB
    assert "make deploy-dsv-app env=${DSV_ENV}" in JOB
    assert re.search(r'echo "::error::\$\{hint\}"', JOB)
    assert re.search(r"hint.*GITHUB_STEP_SUMMARY", JOB)


def test_run_blocks_use_env_not_expressions():
    blocks = run_scripts(JOB)
    assert blocks
    for body in blocks:
        assert body.lstrip().startswith("set -euo pipefail")
