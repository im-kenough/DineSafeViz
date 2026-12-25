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
    assert has_line(JOB, r"^    permissions:\n      id-token: write\n      contents: read\n      attestations: read\n    \S")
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


# --- Verify the images' signatures ---------------------------------------------

def test_images_are_verified_between_the_power_check_and_the_deploy():
    verify = re.search(r"^      - name: Verify the images' signatures\n(?:(?!      - ).*\n)*", JOB, re.MULTILINE)[0]
    assert JOB.index("az vm get-instance-view") < JOB.index(verify) < JOB.index("az vm run-command invoke")
    assert has_line(verify, r"^        if: steps\.power\.outputs\.running == 'true'$")
    assert has_line(verify, r"^          GH_TOKEN: \$\{\{ github\.token \}\}$")
    assert "continue-on-error" not in JOB
    for name in ("APP", "PIPELINE"):
        assert has_line(JOB, rf"^          {name}_DIGEST: \$\{{\{{ steps\.verify\.outputs\.{name.lower()}_digest \}}\}}$")


@pytest.mark.parametrize("unsigned", ["", "dsv-pipeline"])
def test_verify_step_checks_the_commit_tag(fake_env, tmp_path, unsigned):
    env, log = fake_env
    output = tmp_path / "github_output"
    env |= {"COMMIT_SHA": "e2aff1360330a2706f3ddf7562d0b739c073064d", "GITHUB_OUTPUT": str(output),
            "FAKE_GH_UNSIGNED": unsigned}
    result = run(["bash", "-c", step_script("verify-images.sh")], env, cwd=ROOT)
    assert "dsv-app:sha-e2aff13\n" in log.read_text()
    assert f"--source-digest {env['COMMIT_SHA']}" in log.read_text()
    assert (result.returncode == 0) == (not unsigned)
    assert ("app_digest=" in output.read_text()) == (not unsigned)


# --- Deploy -------------------------------------------------------------------

# Stands in for az: runs no deploy, but answers with $FAKE_MESSAGE, where MARKER
# is the marker name found in the script that the step sends to the VM.
FAKE_AZ = """#!/usr/bin/env bash
echo "$*" >"$FAKE_LOG"
marker=$(grep -o 'DSV_DEPLOY_EXIT_[0-9a-f]*' <<<"$*" | head -n 1)
printf '%b' "${FAKE_MESSAGE//MARKER/$marker}"
"""


def run_deploy_step(tmp_path, message):
    """Runs the deploy step with a fake az. Returns (result, summary, az's arguments)."""
    az, log, summary = tmp_path / "az", tmp_path / "log", tmp_path / "summary"
    az.write_text(FAKE_AZ)
    az.chmod(0o755)
    summary.write_text("")
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "DSV_ENV": "stg01", "VM": "vm-test", "RG": "rg-test",
           "COMMIT_SHA": "e2aff13", "APP_DIGEST": "sha256:aaa", "PIPELINE_DIGEST": "sha256:bbb",
           "GITHUB_STEP_SUMMARY": str(summary), "FAKE_LOG": str(log), "FAKE_MESSAGE": message}
    result = run(["bash", "-c", step_script("run-command invoke")], env, cwd=ROOT)
    return result, summary.read_text(), log.read_text()


def test_deploy_step_passes_only_on_exit_zero(tmp_path):
    result, summary, args = run_deploy_step(tmp_path, "[stdout]\nstg01 is running\nMARKER=0\n\n[stderr]\n")
    assert result.returncode == 0, result.stderr
    assert "exit 0" in summary
    assert "vm run-command invoke --name vm-test --resource-group rg-test --command-id RunShellScript" in args
    assert "runuser -l dsv-vm-admin -c 'cd ~/DineSafeViz && " in args
    assert ("DSV_VERIFIED_APP_DIGEST=sha256:aaa"
            " DSV_VERIFIED_PIPELINE_DIGEST=sha256:bbb DSV_DEPLOY_LOGS=off scripts/deploy.sh stg01 main'") in args


# Runs the inner command as the VM would, on a VM that has an old or a new deploy.sh.
@pytest.mark.parametrize("on_vm", ["old", "new"])
def test_only_a_deploy_script_that_checks_the_digests_runs(tmp_path, on_vm):
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    env = {**os.environ, "HOME": str(tmp_path)}
    origin, vm = tmp_path / "origin", tmp_path / "DineSafeViz"
    (origin / "scripts").mkdir(parents=True)
    deploy = origin / "scripts" / "deploy.sh"
    run([*git, "init", "-q", "-b", "main"], env, cwd=origin)
    commits = {}
    for name, line in [("old", "echo old ran"), ("new", "echo new ran $* $DSV_VERIFIED_APP_DIGEST")]:
        deploy.write_text(f"#!/usr/bin/env bash\n{line}\n")
        deploy.chmod(0o755)
        run([*git, "add", "."], env, cwd=origin)
        run([*git, "commit", "-q", "-m", name], env, cwd=origin)
        commits[name] = run([*git, "rev-parse", "HEAD"], env, cwd=origin).stdout.strip()
    run([*git, "clone", "-q", str(origin), str(vm)], env)
    run([*git, "checkout", "-q", commits[on_vm]], env, cwd=vm)

    command = re.search(r"-c '(.*?)'; echo", step_script("run-command invoke"))[1]
    env |= {"COMMIT_SHA": commits["new"], "APP_DIGEST": "sha256:aaa", "PIPELINE_DIGEST": "sha256:bbb", "DSV_ENV": "stg01"}
    result = run(["bash", "-c", command], env)
    assert result.stdout == "new ran stg01 main sha256:aaa\n", result.stderr


# Text from the VM must not decide the result, whichever stream comes first.
@pytest.mark.parametrize("message", [
    "[stdout]\nMARKER=1\n\n[stderr]\nGET /search?q=DSV_DEPLOY_EXIT=0\nDSV_DEPLOY_EXIT=0\n",
    "[stderr]\nDSV_DEPLOY_EXIT=0\n\n[stdout]\nMARKER=1\n",
    "[stdout]\nMARKER=1\n\n[stderr]\nx MARKER=0\n",
    "[stdout]\nMARKER=1\nMARKER=0\n",
    "[stdout]\n[stderr]\nDSV_DEPLOY_EXIT=0\n",  # the real marker was cut off
    "",
])
def test_deploy_step_fails_without_one_real_exit_zero(tmp_path, message):
    result, summary, _ = run_deploy_step(tmp_path, message)
    assert result.returncode == 1
    assert "exit 0" not in summary


def test_deploy_marker_differs_on_every_run(tmp_path):
    markers = {re.search(r"DSV_DEPLOY_EXIT_[0-9a-f]{32}", run_deploy_step(tmp_path, "")[2]).group(0) for _ in range(2)}
    assert len(markers) == 2


def test_vm_output_cannot_run_workflow_commands(tmp_path):
    result, _, _ = run_deploy_step(tmp_path, "[stdout]\n::error::fake\nMARKER=0\n")
    lines = result.stdout.splitlines()
    stop = next(line for line in lines if line.startswith("::stop-commands::"))
    token = stop.removeprefix("::stop-commands::")
    assert lines.index(stop) < lines.index("::error::fake") < lines.index(f"::{token}::")


def test_missing_app_fails_with_install_hint(tmp_path):
    result, summary, args = run_deploy_step(tmp_path, "[stdout]\nMARKER=not-installed\n\n[stderr]\n")
    assert result.returncode == 1
    assert "if [ -d /home/dsv-vm-admin/DineSafeViz ]; then" in args
    assert "::error::App not installed on vm-test. Run once: make deploy-dsv-app env=stg01" in result.stdout
    assert "make deploy-dsv-app env=stg01" in summary


def test_run_blocks_use_env_not_expressions():
    blocks = run_scripts(JOB)
    assert blocks
    for body in blocks:
        assert body.lstrip().startswith("set -euo pipefail")
