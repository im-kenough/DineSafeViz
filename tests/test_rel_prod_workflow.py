"""Structural checks of the manual release-publish workflow (rel-prod.yml) and
the ci.yml / release-drafter.yml changes it relies on (a tag no longer
publishes the release).

Reads the files as plain text (no YAML library in CI), matching lines by regex.
"""
import re

from helpers import ROOT

WORKFLOWS = ROOT / ".github/workflows"
PROD = WORKFLOWS / "rel-prod.yml"
TEXT = PROD.read_text() if PROD.exists() else ""
CI = (WORKFLOWS / "ci.yml").read_text()
DRAFTER = (WORKFLOWS / "release-drafter.yml").read_text()


def has_line(pattern, text=TEXT):
    return re.search(pattern, text, re.MULTILINE) is not None


def job(name):
    """One job's body (its indented lines), or fail."""
    m = re.search(rf"^  {name}:\n((?:(?:    .*)?\n)+)", TEXT, re.MULTILINE)
    assert m, name
    return m.group(1)


def run_blocks(text=TEXT):
    """Every run: | block's body, as one string each."""
    return re.findall(r"^        run: \|\n((?:          .*\n|\n)+)", text, re.MULTILINE)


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


def test_permissions_are_least_privilege():
    assert has_line(r"^permissions:\n  contents: read\n\n")
    assert len(re.findall(r"contents: write", TEXT)) == 1
    assert "contents: write" in job("publish")
    assert re.search(r"^      id-token: write", job("summary"), re.MULTILINE)


# --- check job -----------------------------------------------------------------

def test_check_validates_version_tag_draft_and_images():
    body = job("check")
    scripts = run_blocks(body)
    assert scripts
    assert "^[0-9]+\\.[0-9]+\\.[0-9]+$" in body
    first = scripts[0]
    assert "[0-9]+" in first and "::error::" in first
    assert re.search(r"git/ref/tags/v\$\{RELEASE_VERSION\}", body)
    assert 'gh release view "v${RELEASE_VERSION}" --json isDraft -q .isDraft' in body
    assert "docker manifest inspect" in body
    for image in ["dsv-app", "dsv-pipeline"]:
        assert image in body
    assert ":${RELEASE_VERSION}" in body
    # Each check fails with its own ::error:: (version, tag, draft, images).
    assert body.count("::error::") >= 4


def test_version_checked_before_any_gh_or_docker_call():
    body = job("check")
    validate = body.index("::error::")
    for call in ["gh ", "docker "]:
        assert body.index(call) > validate, call


# --- summary job ---------------------------------------------------------------

def test_summary_calls_reusable_workflow():
    body = job("summary")
    assert re.search(r"^    uses: \./\.github/workflows/rel-notes-summary\.yml( #.*)?$", body, re.MULTILINE)
    assert re.search(r"^    needs: check$", body, re.MULTILINE)
    assert re.search(r"^      release_version: \$\{\{ inputs\.release_version \}\}$", body, re.MULTILINE)
    assert re.search(
        r"^    secrets:\n      CLAUDE_CODE_OAUTH_TOKEN: \$\{\{ secrets\.CLAUDE_CODE_OAUTH_TOKEN \}\}$",
        body, re.MULTILINE)
    assert "secrets: inherit" not in TEXT


# --- publish job ---------------------------------------------------------------

def test_publish_runs_after_check_even_if_summary_fails():
    body = job("publish")
    assert re.search(r"^    needs: \[check, summary\]$", body, re.MULTILINE)
    assert re.search(r"^    if: \$\{\{ !cancelled\(\) && needs\.check\.result == 'success' \}\}$", body, re.MULTILINE)


def test_publish_prepends_summary_then_publishes():
    body = job("publish")
    assert re.search(r"SUMMARY: \$\{\{ needs\.summary\.outputs\.summary \}\}", body)
    assert re.search(r"SUMMARY_RESULT: \$\{\{ needs\.summary\.result \}\}", body)
    script = "".join(run_blocks(body))
    assert '"${SUMMARY_RESULT}" == "success"' in script
    assert "printf '%s\\n\\n' \"${SUMMARY}\" > notes.md" in script
    assert 'gh release view "${TAG}" --json body -q .body >> notes.md' in script
    assert 'gh release edit "${TAG}" --notes-file notes.md' in script
    assert "::warning::" in script
    assert re.search(r"^      TAG: v\$\{\{ inputs\.release_version \}\}$", body, re.MULTILINE)
    assert 'gh release edit "${TAG}" --draft=false' in script
    assert "$GITHUB_STEP_SUMMARY" in script
    # Body edit happens before the release is published.
    assert script.index("--notes-file") < script.index("--draft=false")


# --- Injection, pinning --------------------------------------------------------

def test_no_expressions_inside_run_blocks():
    blocks = run_blocks()
    assert blocks
    for script in blocks:
        assert "${{" not in script
    assert not re.search(r"run: [^|\n]*\$\{\{", TEXT)
    assert has_line(r"^      RELEASE_VERSION: \$\{\{ inputs\.release_version \}\}$")


def test_every_action_is_sha_pinned_and_checkout_is_safe():
    for ref, rest in re.findall(r"uses: (\S+)(.*)$", TEXT, re.MULTILINE):
        if ref.startswith("./"):
            continue  # local reusable workflow, not an action
        assert re.fullmatch(r"[^@\s]+@[0-9a-f]{40}", ref), ref
        assert re.fullmatch(r" # v\d.*", rest), ref
    checkouts = len(re.findall(r"uses: actions/checkout@", TEXT))
    assert len(re.findall(r"persist-credentials: false", TEXT)) == checkouts


# --- ci.yml and release-drafter.yml --------------------------------------------

def test_tag_no_longer_publishes_release():
    assert not has_line(r"^  publish-release:", CI)
    ci_header = CI.split("name: CI", 1)[0]
    drafter_header = DRAFTER.split("name:", 1)[0]
    assert "publishes the matching draft release" not in ci_header
    assert "ci.yml publishes" not in drafter_header
    assert "rel-prod.yml" in ci_header
    assert "rel-prod.yml" in drafter_header
