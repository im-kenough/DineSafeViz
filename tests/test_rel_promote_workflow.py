"""Structural checks of the manual release-tag workflow (rel-promote.yml) and
the ci.yml changes it relies on (manual runs on a v* tag publish images).

Reads the files as plain text (no YAML library in CI), matching lines by regex.
"""
import re

from helpers import ROOT

TEXT = (ROOT / ".github/workflows/rel-promote.yml").read_text()
CI = (ROOT / ".github/workflows/ci.yml").read_text()


def has_line(pattern, text=TEXT):
    return re.search(pattern, text, re.MULTILINE) is not None


def run_blocks():
    return re.findall(r"^        run: \|\n((?:(?:          .*)?\n)+)", TEXT, re.MULTILINE)


def step_index(pattern):
    m = re.search(pattern, TEXT, re.MULTILINE)
    assert m, pattern
    return m.start()


# --- Trigger, permissions ------------------------------------------------------

def test_starts_with_comment_and_only_manual_trigger():
    assert TEXT.startswith("# ")
    assert has_line(r"^on:\n  workflow_dispatch:\n    inputs:\n      release_version:\n")
    assert not has_line(r"^  (push|pull_request\w*|workflow_run|schedule):")
    block = re.search(r"^      release_version:\n((?:        .*\n)+)", TEXT, re.MULTILINE)
    assert block
    assert "type: string" in block.group(1)
    assert "required: true" in block.group(1)
    # release_version is the only input.
    assert re.findall(r"^      (\w+):$", TEXT.split("jobs:", 1)[0], re.MULTILINE) == ["release_version"]


def test_permissions_and_concurrency():
    assert has_line(r"^permissions:\n  contents: read\n\n")
    assert has_line(r"^    permissions:\n      contents: write\n      actions: write\n    \S")
    assert len(re.findall(r"^    permissions:", TEXT, re.MULTILINE)) == 1
    assert has_line(r"^concurrency: rel-promote$")


# --- Steps -------------------------------------------------------------------

def test_every_action_is_sha_pinned_and_checkout_is_safe():
    uses = re.findall(r"uses: (\S+)(.*)$", TEXT, re.MULTILINE)
    assert uses
    for ref, rest in uses:
        assert re.fullmatch(r"[^@\s]+@[0-9a-f]{40}", ref), ref
        assert re.fullmatch(r" # v\d.*", rest), ref
    assert has_line(r"^          persist-credentials: false$")
    assert has_line(r"^          ref: main$")


def test_inputs_reach_scripts_only_via_env():
    blocks = run_blocks()
    assert blocks
    for script in blocks:
        assert "${{" not in script
    assert not re.search(r"run: [^|\n]*\$\{\{", TEXT)
    assert has_line(r"^      RELEASE_VERSION: \$\{\{ inputs\.release_version \}\}$")
    for script in blocks:
        assert script.lstrip().startswith("set -euo pipefail")


def test_validate_version_format():
    assert "^[0-9]+\\.[0-9]+\\.[0-9]+$" in TEXT
    assert any("::error::" in s and "[0-9]+" in s for s in run_blocks())


def test_version_matches_version_txt_and_records_sha():
    script = next(s for s in run_blocks() if "VERSION.txt" in s)
    assert "src/dsv-app/VERSION.txt" in script
    assert "::error::" in script
    assert "merge the release PR first" in script
    assert 'echo "sha=$(git rev-parse HEAD)" >> "$GITHUB_OUTPUT"' in script


def test_existing_tag_fails_and_never_moves():
    script = next(s for s in run_blocks() if "ls-remote" in s)
    assert "::error::" in script
    assert "already exists" in script
    assert "--force" not in TEXT
    assert "-X DELETE" not in TEXT and "--method DELETE" not in TEXT
    assert "git push" not in TEXT


def test_tag_created_on_checked_sha_after_checks():
    assert has_line(r"^          SHA: \$\{\{ steps\.check\.outputs\.sha \}\}$")
    script = next(s for s in run_blocks() if "git/refs" in s)
    assert 'gh api "repos/{owner}/{repo}/git/refs"' in script
    assert '-f ref="refs/tags/v${RELEASE_VERSION}"' in script
    assert '-f sha="${SHA}"' in script
    create = step_index(r"gh api \"repos/\{owner\}/\{repo\}/git/refs\"")
    for check in [r"::error::.*X\.Y\.Z", r"merge the release PR first", r"git ls-remote"]:
        assert step_index(check) < create, check


def test_starts_ci_on_tag_and_writes_summary():
    script = next(s for s in run_blocks() if "gh workflow run" in s)
    assert 'gh workflow run ci.yml --ref "v${RELEASE_VERSION}"' in script
    assert "$GITHUB_STEP_SUMMARY" in script
    assert "${GITHUB_SERVER_URL}/${GITHUB_REPOSITORY}/actions" in script
    assert "${SHA}" in script
    assert step_index(r"gh api \"repos/\{owner\}/\{repo\}/git/refs\"") < step_index(r"gh workflow run")


# --- ci.yml --------------------------------------------------------------------

def test_ci_manual_run_publishes_images():
    assert has_line(r"^on:\n  pull_request:\n  push:\n    branches: \[main\]\n    tags: \[\"v\*\"\]\n  workflow_dispatch:$", CI)
    job = re.search(r"^  publish-images:\n((?:(?:    .*)?\n)+)", CI, re.MULTILINE).group(1)
    assert re.search(r"^    if: github\.event_name != 'pull_request'$", job, re.MULTILINE)
    header = CI.split("name: CI", 1)[0]
    assert "rel-promote" in header and "manual" in header
    # publish-release keeps its tag-only gate (#413 moves it).
    assert has_line(r"^    needs: publish-images\n    if: startsWith\(github\.ref, 'refs/tags/v'\)$", CI)
