"""Checks of the prod deploy workflow (rel-deploy.yml). The deploy step runs for
real in bash, with a fake az.

Reads the file as plain text (no YAML library in CI), matching lines by regex.
"""
import os
import re

import pytest

from helpers import ROOT, has_line, run, run_scripts

TEXT = (ROOT / ".github/workflows/rel-deploy.yml").read_text()

# Answers with $FAKE_MESSAGE, where MARKER is the marker name found in the
# script that the step sends to the VM.
FAKE_AZ = """#!/usr/bin/env bash
echo "$*" >"$FAKE_LOG"
marker=$(grep -o 'DSV_DEPLOY_EXIT_[0-9a-f]*' <<<"$*" | head -n 1)
printf '%b' "${FAKE_MESSAGE//MARKER/$marker}"
"""


def step_script(word):
    """The one run script that contains word."""
    [body] = [b for b in run_scripts(TEXT) if word in b]
    return body


def run_deploy_step(tmp_path, message):
    """Runs the deploy step with a fake az. Returns (result, summary, az's arguments)."""
    az, log, summary = tmp_path / "az", tmp_path / "log", tmp_path / "summary"
    az.write_text(FAKE_AZ)
    az.chmod(0o755)
    summary.write_text("")
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "DSV_ENV": "prod01", "RELEASE_VERSION": "1.2.3",
           "VM": "vm-test", "RG": "rg-test", "GITHUB_STEP_SUMMARY": str(summary),
           "COMMIT": "c0ff1ce", "APP_DIGEST": "sha256:aaa", "PIPELINE_DIGEST": "sha256:bbb",
           "FAKE_LOG": str(log), "FAKE_MESSAGE": message}
    result = run(["bash", "-c", step_script("run-command invoke")], env, cwd=ROOT)
    return result, summary.read_text(), log.read_text()


# --- Trigger, approval, permissions --------------------------------------------

def test_only_manual_trigger():
    assert TEXT.startswith("# ")
    assert has_line(TEXT, r"^on:\n  workflow_dispatch:\n    inputs:\n      release_version:\n")
    assert not has_line(TEXT, r"^  (push|pull_request\w*|workflow_run|schedule):")


def test_only_the_approved_job_can_log_in():
    check, deploy = re.search(r"^  check:\n(.*)^  deploy:\n(.*)", TEXT, re.MULTILINE | re.DOTALL).groups()
    assert has_line(deploy, r"^    needs: check$")
    # The prod01 environment holds the required reviewer.
    assert has_line(deploy, r"^    environment: prod01$")
    assert "id-token: write" in deploy
    assert "id-token" not in check and "azure/login" not in check


@pytest.mark.parametrize("version, ok", [("1.2.3", True), ("v1.2.3", False), ("1.2", False), ("1.2.3; id", False)])
def test_version_format(version, ok):
    env = {"PATH": os.environ["PATH"], "RELEASE_VERSION": version}
    result = run(["bash", "-c", step_script("must look like X.Y.Z")], env)
    assert (result.returncode == 0) == ok


# Answers like GitHub: the tag's commit, then how that commit compares with main.
FAKE_GH = """#!/usr/bin/env bash
case "$2" in
  */commits/refs/tags/v1.2.3) echo c0ff1ce ;;
  */compare/main...c0ff1ce) echo "$FAKE_STATUS" ;;
  *) exit 1 ;;
esac
"""


@pytest.mark.parametrize("version, status, ok", [
    ("1.2.3", "identical", True), ("1.2.3", "behind", True),
    ("1.2.3", "ahead", False), ("1.2.3", "diverged", False), ("9.9.9", "", False),
])
def test_approval_shows_the_tags_commit_which_must_be_on_main(tmp_path, version, status, ok):
    gh, output, summary = tmp_path / "gh", tmp_path / "output", tmp_path / "summary"
    gh.write_text(FAKE_GH)
    gh.chmod(0o755)
    output.touch()
    summary.touch()
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "RELEASE_VERSION": version, "FAKE_STATUS": status,
           "GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(summary),
           "GITHUB_SERVER_URL": "https://github.com", "GH_REPO": "o/r"}
    result = run(["bash", "-c", step_script("/commits/refs/tags/")], env)
    assert (result.returncode == 0) == ok, result.stderr
    assert output.read_text() == ("commit=c0ff1ce\n" if ok else "")
    assert ("https://github.com/o/r/commit/c0ff1ce" in summary.read_text()) == ok


def test_the_deploy_uses_the_approved_commit():
    assert has_line(TEXT, r"^      commit: \$\{\{ steps\.tag\.outputs\.commit \}\}$")
    assert has_line(TEXT, r"^      COMMIT: \$\{\{ needs\.check\.outputs\.commit \}\}$")


# --- Verify the images' signatures -------------------------------------------------

def test_images_are_verified_before_the_snapshot():
    assert TEXT.index("scripts/verify-images.sh") < TEXT.index("az snapshot create")
    assert has_line(TEXT, r"^      attestations: read$")
    verify = re.search(r"^      - name: Verify the images' signatures\n(?:(?!      - ).*\n)*", TEXT, re.MULTILINE)[0]
    assert has_line(verify, r"^          GH_TOKEN: \$\{\{ github\.token \}\}$")
    for name in ("APP", "PIPELINE"):
        assert has_line(TEXT, rf"^          {name}_DIGEST: \$\{{\{{ steps\.verify\.outputs\.{name.lower()}_digest \}}\}}$")


# Images up to 0.9.0 were published before CI signed them.
@pytest.mark.parametrize("version, unsigned, ok, verified", [
    ("0.9.0", "dsv-app", True, False),
    ("0.8.0", "dsv-app", True, False),
    ("0.9.1", "", True, True),
    ("0.10.0", "", True, True),
    ("0.9.1", "dsv-app", False, False),
    ("0.10.0", "dsv-app", False, False),
])
def test_only_versions_older_than_signing_skip_verification(fake_env, tmp_path, version, unsigned, ok, verified):
    env, log = fake_env
    output = tmp_path / "github_output"
    output.touch()
    env |= {"RELEASE_VERSION": version, "COMMIT": "c0ff1ce", "GITHUB_OUTPUT": str(output), "FAKE_GH_UNSIGNED": unsigned}
    result = run(["bash", "-c", step_script("verify-images.sh")], env, cwd=ROOT)
    assert (result.returncode == 0) == ok, result.stderr
    assert ("app_digest=" in output.read_text()) == verified
    assert ("--source-digest c0ff1ce" in log.read_text()) == verified or unsigned
    assert ("::warning::" in result.stdout) == (ok and not verified)


# --- Deploy ----------------------------------------------------------------------

def test_deploys_the_version_and_passes_on_exit_zero(tmp_path):
    result, summary, args = run_deploy_step(tmp_path, "[stdout]\nMARKER=0\n\n[stderr]\n")
    assert result.returncode == 0, result.stderr
    assert "exit 0" in summary
    assert ("DSV_VERIFIED_COMMIT=c0ff1ce DSV_VERIFIED_APP_DIGEST=sha256:aaa DSV_VERIFIED_PIPELINE_DIGEST=sha256:bbb"
            " DSV_DEPLOY_LOGS=off scripts/deploy.sh prod01 v1.2.3'") in args


@pytest.mark.parametrize("message", ["[stdout]\nMARKER=1\n", "[stdout]\nMARKER=1\nMARKER=0\n", "DSV_DEPLOY_EXIT=0\n", ""])
def test_fails_without_one_real_exit_zero(tmp_path, message):
    result, summary, _ = run_deploy_step(tmp_path, message)
    assert result.returncode == 1
    assert "exit 0" not in summary


# Runs the script it was given as the VM would, minus the switch to dsv-vm-admin.
FAKE_AZ_VM = """#!/usr/bin/env bash
while [[ $1 != --scripts ]]; do shift; done
runuser() { bash -c "$4"; }
eval "$2" 2>&1
"""


def git(repo, *args):
    result = run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], dict(os.environ), cwd=repo)
    assert result.returncode == 0, result.stderr


# Each version's stand-in deploy.sh, which knows the same settings as the real one.
DEPLOY_SCRIPTS = {
    "v0.8.0": "echo v0.8.0 ran",  # would print container logs into the public job log
    "v0.9.0": "echo v0.9.0 ran $* logs=$DSV_DEPLOY_LOGS",
    "v0.10.0": "echo v0.10.0 ran $* logs=$DSV_DEPLOY_LOGS digest=$DSV_VERIFIED_APP_DIGEST",
    "v0.11.0": "echo v0.11.0 ran $* logs=$DSV_DEPLOY_LOGS digest=$DSV_VERIFIED_APP_DIGEST commit=$DSV_VERIFIED_COMMIT",
}


# on_vm is the version checked out. Its deploy.sh runs only if it knows every
# DSV_VERIFIED_* setting; otherwise the new version's does.
@pytest.mark.parametrize("on_vm, version, digest, ok, says", [
    ("v0.8.0", "0.9.0", "", True, "v0.9.0 ran prod01 v0.9.0 logs=off"),
    ("v0.9.0", "0.9.0", "", True, "v0.9.0 ran prod01 v0.9.0 logs=off"),
    ("v0.8.0", "0.8.0", "", False, "v0.8.0 is too old for this workflow"),
    ("v0.9.0", "0.8.0", "", False, "v0.8.0 is too old for this workflow"),
    ("v0.9.0", "0.11.0", "sha256:aaa", True, "v0.11.0 ran prod01 v0.11.0 logs=off digest=sha256:aaa commit=APPROVED"),
    ("v0.10.0", "0.11.0", "sha256:aaa", True, "v0.11.0 ran prod01 v0.11.0 logs=off digest=sha256:aaa commit=APPROVED"),
    ("v0.10.0", "0.9.0", "sha256:aaa", False, "v0.9.0 is too old for this workflow"),
    # Rollbacks: the newest deploy.sh starts, then hands over by itself.
    ("v0.11.0", "0.10.0", "sha256:aaa", True, "v0.11.0 ran prod01 v0.10.0 logs=off digest=sha256:aaa commit=APPROVED"),
    ("v0.11.0", "0.9.0", "", True, "v0.11.0 ran prod01 v0.9.0 logs=off digest= commit=APPROVED"),
    (None, "0.9.0", "", False, "DineSafeViz"),  # no app on the VM yet
])
def test_never_runs_a_deploy_script_that_ignores_the_settings(tmp_path, on_vm, version, digest, ok, says):
    origin, home = tmp_path / "origin", tmp_path / "home"
    (origin / "scripts").mkdir(parents=True)
    home.mkdir()
    deploy = origin / "scripts" / "deploy.sh"
    git(origin, "init", "-q")
    for tag, line in DEPLOY_SCRIPTS.items():
        deploy.write_text(f"#!/usr/bin/env bash\n{line}\n")
        deploy.chmod(0o755)
        git(origin, "add", ".")
        git(origin, "commit", "-q", "-m", tag)
        git(origin, "tag", tag)
    if on_vm:
        git(home, "clone", "-q", str(origin), "DineSafeViz")
        git(home / "DineSafeViz", "checkout", "-q", on_vm)
    approved = run(["git", "rev-parse", f"v{version}"], dict(os.environ), cwd=origin).stdout.strip()

    az = tmp_path / "az"
    az.write_text(FAKE_AZ_VM)
    az.chmod(0o755)
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "HOME": str(home), "DSV_ENV": "prod01",
           "RELEASE_VERSION": version, "VM": "vm-test", "RG": "rg-test",
           "COMMIT": approved, "APP_DIGEST": digest, "PIPELINE_DIGEST": digest,
           "GITHUB_STEP_SUMMARY": str(tmp_path / "summary")}
    result = run(["bash", "-c", step_script("run-command invoke")], env, cwd=ROOT)
    assert (result.returncode == 0) == ok, result.stdout + result.stderr
    assert says.replace("APPROVED", approved) in result.stdout
    assert "v0.8.0 ran" not in result.stdout


# --- Snapshots -------------------------------------------------------------------

# Logs every call. Prints a disk ID for `vm show` and two old snapshots for
# `snapshot list`; the command named in $FAKE_FAIL fails.
FAKE_AZ_SNAPSHOT = """#!/usr/bin/env bash
echo "$*" >>"$FAKE_LOG"
[[ "$1 $2" != "$FAKE_FAIL" ]] || exit 1
case "$1 $2" in
  "vm show") echo /disks/osdisk-test ;;
  "snapshot list") printf 'snap-1\nsnap-2\n' ;;
esac
"""


def run_snapshot_step(tmp_path, word, fail=""):
    """Runs the step whose script contains word. Returns (result, az's calls)."""
    az, log = tmp_path / "az", tmp_path / "log"
    az.write_text(FAKE_AZ_SNAPSHOT)
    az.chmod(0o755)
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "DSV_ENV": "prod01", "RELEASE_VERSION": "1.2.3",
           "VM": "vm-test", "RG": "rg-dsv-prod01-cac-001", "FAKE_LOG": str(log), "FAKE_FAIL": fail,
           "GITHUB_STEP_SUMMARY": str(tmp_path / "summary")}
    result = run(["bash", "-c", step_script(word)], env)
    return result, log.read_text().splitlines()


def test_snapshot_runs_before_the_deploy_and_prune_after():
    assert TEXT.index("az snapshot create") < TEXT.index("az vm run-command invoke") < TEXT.index("az snapshot delete")
    # No step may carry on after a failed one.
    assert not re.search(r"continue-on-error|always\(\)|cancelled\(\)|failure\(\)", TEXT)


def test_snapshot_is_named_after_the_version(tmp_path):
    result, az_calls = run_snapshot_step(tmp_path, "snapshot create")
    assert result.returncode == 0, result.stderr
    assert re.search(r"^snapshot create --name snap-dsv-prod01-cac-001-v1\.2\.3-\d{8}-\d{6} ", az_calls[1])
    assert "--source /disks/osdisk-test --incremental true" in az_calls[1]


@pytest.mark.parametrize("fail", ["vm show", "snapshot create"])
def test_failed_snapshot_stops_the_job(tmp_path, fail):
    result, _ = run_snapshot_step(tmp_path, "snapshot create", fail)
    assert result.returncode != 0


def test_prune_deletes_all_but_the_newest_three(tmp_path):
    result, az_calls = run_snapshot_step(tmp_path, "snapshot delete")
    assert result.returncode == 0, result.stderr
    assert "sort_by([?tags.managed_by=='rel-deploy.yml'], &timeCreated)[:-3].name" in az_calls[0]
    assert [c.split()[3] for c in az_calls[1:]] == ["snap-1", "snap-2"]


@pytest.mark.parametrize("fail", ["snapshot list", "snapshot delete"])
def test_failed_prune_only_warns(tmp_path, fail):
    result, _ = run_snapshot_step(tmp_path, "snapshot delete", fail)
    assert result.returncode == 0
    assert "::warning::" in result.stdout


def test_scripts_take_inputs_from_env():
    for body in run_scripts(TEXT):
        assert body.lstrip().startswith("set -euo pipefail")
        assert "${{" not in body
