"""The manual release-tag workflow (rel-promote.yml) and the ci.yml changes it
relies on (manual runs on a v* tag publish images). Its steps run for real in
bash, with the fake gh and git. The rest (trigger, permissions, job order) is
read as plain text, matching lines by regex.
"""
import os
import re

import pytest

from helpers import ROOT, calls, has_line, run, run_scripts, run_step

TEXT = (ROOT / ".github/workflows/rel-promote.yml").read_text()
CI = (ROOT / ".github/workflows/ci.yml").read_text()


# --- Trigger, permissions ------------------------------------------------------

def test_starts_with_comment_and_only_manual_trigger():
    assert TEXT.startswith("# ")
    assert has_line(TEXT, r"^on:\n  workflow_dispatch:\n    inputs:\n      release_version:\n")
    assert not has_line(TEXT, r"^  (push|pull_request\w*|workflow_run|schedule):")
    block = re.search(r"^      release_version:\n((?:        .*\n)+)", TEXT, re.MULTILINE)
    assert block
    assert "type: string" in block.group(1)
    assert "required: true" in block.group(1)
    # release_version is the only input.
    assert re.findall(r"^      (\w+):$", TEXT.split("jobs:", 1)[0], re.MULTILINE) == ["release_version"]


def test_permissions_and_concurrency():
    assert has_line(TEXT, r"^permissions:\n  contents: read\n\n")
    assert has_line(TEXT, r"^    permissions:\n      contents: write\n      actions: write\n    \S")
    # Only the tagging job may write to the repo.
    assert len(re.findall(r"^      contents: write$", TEXT, re.MULTILINE)) == 1
    assert has_line(TEXT, r"^concurrency: rel-promote$")


# --- Steps -------------------------------------------------------------------

def test_checkout_is_safe():
    assert has_line(TEXT, r"^          persist-credentials: false$")
    assert has_line(TEXT, r"^          ref: main$")


def test_inputs_reach_scripts_only_via_env():
    blocks = run_scripts(TEXT)
    assert blocks
    assert has_line(TEXT, r"^      RELEASE_VERSION: \$\{\{ inputs\.release_version \}\}$")
    # Multi-line scripts only: a one-line run: needs no strict-mode header.
    for script in (b for b in blocks if "\n" in b.strip()):
        assert script.lstrip().startswith("set -euo pipefail")


@pytest.fixture
def release_env(fake_env):
    """fake_env with what the workflow sets for release 1.2.3. Returns (env, log)."""
    env, log = fake_env
    return env | {"RELEASE_VERSION": "1.2.3", "SHA": "abc123", "GITHUB_SERVER_URL": "https://example.test",
                  "GITHUB_REPOSITORY": "owner/repo"}, log


@pytest.mark.parametrize("version, ok", [
    ("1.2.3", True), ("10.20.30", True), ("", False), ("1.2", False), ("v1.2.3", False),
    ("1.2.3-rc1", False), ("1.2.3; id", False), ("1.2.3\n4.5.6", False),
])
def test_only_x_y_z_versions_are_accepted(release_env, version, ok):
    env, _ = release_env
    result, _, _ = run_step(TEXT, "Validate the version format", env | {"RELEASE_VERSION": version})
    assert (result.returncode == 0) == ok
    assert ("::error::" in result.stdout) == (not ok)


@pytest.mark.parametrize("on_main, ok", [("1.2.3\n", True), ("1.2.2\n", False)])
def test_version_must_match_version_txt_and_its_commit_is_recorded(release_env, tmp_path, on_main, ok):
    env, _ = release_env
    version_txt = tmp_path / "src/dsv-app/VERSION.txt"
    version_txt.parent.mkdir(parents=True)
    version_txt.write_text(on_main)
    result, outputs, _ = run_step(TEXT, "Check VERSION.txt on main matches", env | {"FAKE_GIT_SHA": "abc123"},
                                  cwd=tmp_path)
    assert (result.returncode == 0) == ok
    assert outputs == ("sha=abc123\n" if ok else "")
    if not ok:
        assert "merge the release PR first" in result.stdout


@pytest.mark.parametrize("remote_tag, ok", [("", True), ("def456", False)])
def test_an_existing_tag_stops_the_release(release_env, remote_tag, ok):
    env, log = release_env
    result, _, _ = run_step(TEXT, "Check the tag doesn't exist yet", env | {"FAKE_GIT_REMOTE_TAG": remote_tag})
    assert (result.returncode == 0) == ok
    assert calls(log) == ["git ls-remote --tags origin refs/tags/v1.2.3"]
    if not ok:
        assert "already exists" in result.stdout


def test_no_step_moves_or_deletes_a_tag():
    assert "--force" not in TEXT
    assert "-X DELETE" not in TEXT and "--method DELETE" not in TEXT
    assert "git push" not in TEXT


def test_tag_is_created_on_the_checked_commit(release_env):
    env, log = release_env
    result, _, _ = run_step(TEXT, "Create the tag", env)
    assert result.returncode == 0, result.stderr
    assert calls(log) == ["gh api repos/{owner}/{repo}/git/refs -f ref=refs/tags/v1.2.3 -f sha=abc123"]


def test_ci_starts_on_the_tag(release_env):
    env, log = release_env
    result, _, summary = run_step(TEXT, "Start CI on the tag", env)
    assert result.returncode == 0, result.stderr
    assert calls(log) == ["gh workflow run ci.yml --ref v1.2.3"]
    assert "abc123" in summary and "https://example.test/owner/repo/actions" in summary


def test_every_check_runs_before_the_tag_is_made():
    # The tag and the summary use the commit that the VERSION.txt check saw.
    assert len(re.findall(r"^          SHA: \$\{\{ steps\.check\.outputs\.sha \}\}$", TEXT, re.MULTILINE)) == 2
    names = ["Validate the version format", "Check VERSION.txt on main matches", "Check the tag doesn't exist yet",
             "Create the tag", "Start CI on the tag"]
    order = [TEXT.index(f"- name: {name}\n") for name in names]
    assert order == sorted(order)


# --- start-deploy job -----------------------------------------------------------

# Stands in for gh api: one line of $FAKE_RESULTS per call.
FAKE_GH = """#!/usr/bin/env bash
echo "$*" >>"$FAKE_LOG"
sed -n "$(wc -l <"$FAKE_LOG")p" "$FAKE_RESULTS"
"""


@pytest.mark.parametrize("conclusion, ok", [("success", True), ("failure", False), ("cancelled", False)])
def test_deploy_starts_only_after_ci_passes(tmp_path, conclusion, ok):
    for name, text in {"gh": FAKE_GH, "sleep": "#!/usr/bin/env bash\n"}.items():
        (tmp_path / name).write_text(text)
        (tmp_path / name).chmod(0o755)
    # Two calls without a finished run, then the result.
    (tmp_path / "results").write_text(f"\n\n{conclusion}\n")
    script = next(s for s in run_scripts(TEXT) if "workflow_runs" in s)
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "RELEASE_VERSION": "1.2.3", "SHA": "abc123",
           "FAKE_LOG": str(tmp_path / "log"), "FAKE_RESULTS": str(tmp_path / "results")}
    result = run(["bash", "-c", script], env)
    assert (result.returncode == 0) == ok, result.stdout
    lines = calls(tmp_path / "log")
    assert len(lines) == 3
    assert "ci.yml/runs?branch=v1.2.3&event=workflow_dispatch&head_sha=abc123&" in lines[0]


def test_deploy_job_waits_for_tag_and_passes_version():
    assert has_line(TEXT, r"^    outputs:\n      sha: \$\{\{ steps\.check\.outputs\.sha \}\}$")
    assert has_line(TEXT, r"^          SHA: \$\{\{ needs\.rel-promote\.outputs\.sha \}\}$")
    assert has_line(TEXT, r"^  start-deploy:\n    name: .*\n    needs: rel-promote$")
    assert TEXT.index("- name: Wait for CI on the tag to pass") < TEXT.index("- name: Start the prod deploy")


def test_deploy_step_starts_rel_deploy_from_main(release_env):
    env, log = release_env
    result, _, summary = run_step(TEXT, "Start the prod deploy", env)
    assert result.returncode == 0, result.stderr
    assert calls(log) == ["gh workflow run rel-deploy.yml --ref main -f release_version=1.2.3"]
    assert "rel-deploy.yml" in summary


# --- ci.yml --------------------------------------------------------------------

def test_ci_manual_run_publishes_images():
    assert has_line(CI, r"^on:\n  pull_request:\n  push:\n    branches: \[main\]\n    tags: \[\"v\*\"\]\n  workflow_dispatch:$")
    job = re.search(r"^  publish-images:\n((?:(?:    .*)?\n)+)", CI, re.MULTILINE).group(1)
    assert re.search(r"^    if: github\.event_name != 'pull_request'$", job, re.MULTILINE)
