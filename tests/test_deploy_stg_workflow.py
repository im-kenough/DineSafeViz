"""Structural checks of the deploy-stg job in ci.yml (deploy main to stg).

Reads the file as plain text (no YAML library in CI), matching lines by regex.
"""
import re

from helpers import ROOT

CI = (ROOT / ".github/workflows/ci.yml").read_text()
VM_POWER = (ROOT / ".github/workflows/vm-power.yml").read_text()

# The deploy-stg job runs from its header to the next top-level job (or EOF).
_match = re.search(r"^  deploy-stg:\n((?:(?:    .*)?\n)+)", CI, re.MULTILINE)
JOB = _match.group(1) if _match else ""


def has_line(pattern):
    return re.search(pattern, JOB, re.MULTILINE) is not None


def run_blocks():
    return re.findall(r"^        run: \|\n((?:(?:          .*)?\n)+)", JOB, re.MULTILINE)


# --- Trigger, permissions, environment ----------------------------------------

def test_job_runs_after_publish_on_main_push():
    assert JOB
    assert has_line(r"^    needs: publish-images$")
    assert has_line(r"^    if: github\.event_name == 'push' && github\.ref == 'refs/heads/main'$")


def test_environment_permissions_and_concurrency():
    assert has_line(r"^    environment: \$\{\{ vars\.CD_TARGET_ENV \}\}$")
    assert has_line(r"^    permissions:\n      id-token: write\n      contents: read\n    \S")
    assert has_line(r"^    concurrency:\n      group: deploy-stg\n      cancel-in-progress: false$")


def test_azure_login_pinned_like_vm_power():
    sha = re.search(r"uses: azure/login@([0-9a-f]{40})", VM_POWER).group(1)
    assert has_line(rf"uses: azure/login@{sha} # v\d")
    for key, var in [("client-id", "CLIENT_ID"), ("tenant-id", "TENANT_ID"), ("subscription-id", "SUBSCRIPTION_ID")]:
        assert has_line(rf"^          {key}: \$\{{\{{ secrets\.AZURE_{var} \}}\}}$")


# --- Skip steps ---------------------------------------------------------------

def test_stale_run_check_skips_when_main_moved_on():
    assert has_line(r"^          GH_TOKEN: \$\{\{ github\.token \}\}$")
    assert has_line(r"^          COMMIT_SHA: \$\{\{ github\.sha \}\}$")
    assert has_line(r"^          REPO: \$\{\{ github\.repository \}\}$")
    assert 'gh api "repos/${REPO}/commits/main" --jq .sha' in JOB
    assert re.search(r"newer commit on main.*skipped.*GITHUB_STEP_SUMMARY", JOB)
    assert has_line(r"^        if: steps\.fresh\.outputs\.current == 'true'")


def test_power_state_check_skips_when_vm_off():
    assert "az vm get-instance-view" in JOB
    assert 'az vm get-instance-view --name "${VM}" --resource-group "${RG}"' in JOB
    assert "PowerState/running" in JOB
    assert re.search(r"VM off, deploy skipped.*GITHUB_STEP_SUMMARY", JOB)
    assert has_line(r"^        if: steps\.power\.outputs\.running == 'true'$")


def test_vm_names_come_from_the_envs_naming_file():
    assert has_line(r"^          sparse-checkout: infra/terraform/dsv/envs$")
    assert 'source "infra/terraform/dsv/envs/${DSV_ENV}/naming.conf"' in JOB
    assert 'prefix="${DSV_WORKLOAD}-${DSV_ENV}-${DSV_REGION_CODE}"' in JOB
    assert 'echo "vm=vm-${prefix}-001"' in JOB
    assert 'echo "rg=rg-${prefix}-${DSV_INSTANCE}"' in JOB
    assert "cac-001" not in JOB


def test_target_env_must_be_stg():
    assert has_line(r"^          DSV_ENV: \$\{\{ vars\.CD_TARGET_ENV \}\}$")
    assert '[[ "${DSV_ENV}" =~ ^stg[0-9]*$ ]]' in JOB
    assert re.search(r"not a stg environment.*\n\s+exit 1", JOB)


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
    blocks = run_blocks()
    assert len(blocks) == 5
    for body in blocks:
        assert "${{" not in body
        assert body.lstrip().startswith("set -euo pipefail")
