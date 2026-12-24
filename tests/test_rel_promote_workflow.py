"""Structural checks of the manual release-tag workflow (rel-promote.yml) and
the ci.yml changes it relies on (manual runs on a v* tag publish images).
The start-deploy job's wait for CI runs for real, with a fake gh.

Reads the files as plain text (no YAML library in CI), matching lines by regex.
"""
import os
import re

import pytest

from helpers import ROOT, has_line, run, run_scripts

TEXT = (ROOT / ".github/workflows/rel-promote.yml").read_text()
CI = (ROOT / ".github/workflows/ci.yml").read_text()


def step_index(pattern):
    m = re.search(pattern, TEXT, re.MULTILINE)
    assert m, pattern
    return m.start()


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


def test_validate_version_format():
    assert "^[0-9]+\\.[0-9]+\\.[0-9]+$" in TEXT
    assert any("::error::" in s and "[0-9]+" in s for s in run_scripts(TEXT))


def test_version_matches_version_txt_and_records_sha():
    script = next(s for s in run_scripts(TEXT) if "VERSION.txt" in s)
    assert "src/dsv-app/VERSION.txt" in script
    assert "::error::" in script
    assert "merge the release PR first" in script
    assert 'echo "sha=$(git rev-parse HEAD)" >> "$GITHUB_OUTPUT"' in script


def test_existing_tag_fails_and_never_moves():
    script = next(s for s in run_scripts(TEXT) if "ls-remote" in s)
    assert "::error::" in script
    assert "already exists" in script
    assert "--force" not in TEXT
    assert "-X DELETE" not in TEXT and "--method DELETE" not in TEXT
    assert "git push" not in TEXT


def test_tag_created_on_checked_sha_after_checks():
    assert has_line(TEXT, r"^          SHA: \$\{\{ steps\.check\.outputs\.sha \}\}$")
    script = next(s for s in run_scripts(TEXT) if "git/refs" in s)
    assert 'gh api "repos/{owner}/{repo}/git/refs"' in script
    assert '-f ref="refs/tags/v${RELEASE_VERSION}"' in script
    assert '-f sha="${SHA}"' in script
    create = step_index(r"gh api \"repos/\{owner\}/\{repo\}/git/refs\"")
    for check in [r"::error::.*X\.Y\.Z", r"merge the release PR first", r"git ls-remote"]:
        assert step_index(check) < create, check


def test_starts_ci_on_tag_and_writes_summary():
    script = next(s for s in run_scripts(TEXT) if "gh workflow run" in s)
    assert 'gh workflow run ci.yml --ref "v${RELEASE_VERSION}"' in script
    assert "$GITHUB_STEP_SUMMARY" in script
    assert "${GITHUB_SERVER_URL}/${GITHUB_REPOSITORY}/actions" in script
    assert "${SHA}" in script
    assert step_index(r"gh api \"repos/\{owner\}/\{repo\}/git/refs\"") < step_index(r"gh workflow run")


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
    calls = (tmp_path / "log").read_text().splitlines()
    assert len(calls) == 3
    assert "ci.yml/runs?branch=v1.2.3&event=workflow_dispatch&head_sha=abc123&" in calls[0]


def test_deploy_job_waits_for_tag_and_passes_version():
    assert has_line(TEXT, r"^    outputs:\n      sha: \$\{\{ steps\.check\.outputs\.sha \}\}$")
    assert has_line(TEXT, r"^          SHA: \$\{\{ needs\.rel-promote\.outputs\.sha \}\}$")
    assert has_line(TEXT, r"^  start-deploy:\n    name: .*\n    needs: rel-promote$")
    assert 'gh workflow run rel-deploy.yml --ref main -f release_version="${RELEASE_VERSION}"' in TEXT
    assert step_index(r"workflow_runs\[0\]") < step_index(r"gh workflow run rel-deploy\.yml")


# --- ci.yml --------------------------------------------------------------------

def test_ci_manual_run_publishes_images():
    assert has_line(CI, r"^on:\n  pull_request:\n  push:\n    branches: \[main\]\n    tags: \[\"v\*\"\]\n  workflow_dispatch:$")
    job = re.search(r"^  publish-images:\n((?:(?:    .*)?\n)+)", CI, re.MULTILINE).group(1)
    assert re.search(r"^    if: github\.event_name != 'pull_request'$", job, re.MULTILINE)
