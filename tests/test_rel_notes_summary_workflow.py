"""Structural checks of the release summary workflow (rel-notes-summary.yml).

Reads the file as plain text (no YAML library in CI), matching lines by regex.
"""
import re

from helpers import ROOT

WORKFLOW = ROOT / ".github/workflows/rel-notes-summary.yml"
REVIEW = ROOT / ".github/workflows/claude-code-review.yml"
TEXT = WORKFLOW.read_text()


def has_line(pattern):
    return re.search(pattern, TEXT, re.MULTILINE) is not None


def run_blocks():
    """Every run: | block's body, as one string each."""
    return re.findall(r"^        run: \|\n((?:          .*\n|\n)+)", TEXT, re.MULTILINE)


# --- Triggers, inputs and output ---------------------------------------------

def test_starts_with_comment_and_only_call_or_manual_triggers():
    assert TEXT.startswith("# ")
    on = re.search(r"^on:\n((?:  .*\n|\n)+)", TEXT, re.MULTILINE)
    assert on
    triggers = re.findall(r"^  (\w+):$", on.group(1), re.MULTILINE)
    assert triggers == ["workflow_call", "workflow_dispatch"]


def test_both_triggers_have_required_string_release_version():
    for trigger in ["workflow_call", "workflow_dispatch"]:
        block = re.search(rf"^  {trigger}:\n((?:    .*\n)+)", TEXT, re.MULTILINE)
        assert block, trigger
        version = re.search(r"^      release_version:\n((?:        .*\n)+)", block.group(1), re.MULTILINE)
        assert version, trigger
        assert "type: string" in version.group(1)
        assert "required: true" in version.group(1)


def test_call_declares_one_summary_output_from_job():
    block = re.search(r"^  workflow_call:\n(?:    .*\n)*?    outputs:\n((?:      .*\n)+)", TEXT, re.MULTILINE)
    assert block
    assert re.findall(r"^      (\w+):$", block.group(1), re.MULTILINE) == ["summary"]
    assert re.search(r"value: \$\{\{ jobs\.\w+\.outputs\.summary \}\}", block.group(1))


# --- Permissions -------------------------------------------------------------

def test_permissions_are_least_privilege():
    assert has_line(r"^permissions:\n  contents: read\n\n")
    assert has_line(r"^    permissions:\n      contents: read\n      id-token: write( #.*)?\n    [a-z]")
    writes = re.findall(r"^\s*([\w-]+): write", TEXT, re.MULTILINE)
    assert writes == ["id-token"]


def test_has_timeout():
    assert has_line(r"^    timeout-minutes: \d+$")


# --- Checkout ----------------------------------------------------------------

def test_every_action_is_sha_pinned_with_version_comment():
    uses = re.findall(r"uses: (\S+)(.*)$", TEXT, re.MULTILINE)
    assert uses
    for ref, rest in uses:
        assert re.fullmatch(r"[^@\s]+@[0-9a-f]{40}", ref), ref
        assert re.fullmatch(r" # v\d.*", rest), ref


def test_checkout_fetches_history_without_credentials():
    block = re.search(r"uses: actions/checkout@[0-9a-f]{40} # v\S+\n        with:\n((?:          .*\n)+)", TEXT)
    assert block
    assert "fetch-depth: 0" in block.group(1)
    assert "persist-credentials: false" in block.group(1)


# --- Range step --------------------------------------------------------------

def test_range_step_validates_version_and_picks_base_and_head():
    assert has_line(r"^          RELEASE_VERSION: \$\{\{ inputs\.release_version \}\}$")
    script = next(b for b in run_blocks() if "RELEASE_VERSION" in b)
    assert r"^[0-9]+\.[0-9]+\.[0-9]+$" in script
    assert "exit 1" in script
    assert "refs/tags/v${RELEASE_VERSION}" in script
    assert "origin/main" in script
    assert "git describe --tags --abbrev=0 --match 'v*' \"${head}^\"" in script
    assert "git rev-list --max-parents=0 HEAD" in script
    assert 'echo "base=' in script and 'echo "head=' in script
    assert '>> "$GITHUB_OUTPUT"' in script


def test_no_expressions_inside_run_blocks():
    blocks = run_blocks()
    assert blocks
    for script in blocks:
        assert "${{" not in script


# --- Claude step -------------------------------------------------------------

def test_claude_action_matches_review_workflow_pin_and_secret():
    pin = re.search(r"uses: (anthropics/claude-code-action@[0-9a-f]{40} # \S+)", REVIEW.read_text())
    assert pin
    assert has_line(rf"^        uses: {re.escape(pin.group(1))}$")
    assert has_line(r"^          claude_code_oauth_token: \$\{\{ secrets\.CLAUDE_CODE_OAUTH_TOKEN \}\}$")


def test_claude_tools_are_read_only():
    allowed = re.search(r'--allowedTools "([^"]*)"', TEXT)
    assert allowed
    assert sorted(allowed.group(1).split(",")) == sorted(
        ["Read", "Glob", "Grep", "Bash(git log:*)", "Bash(git diff:*)", "Bash(git show:*)"]
    )
    assert "gh" not in allowed.group(1)
    disallowed = re.search(r'--disallowedTools "([^"]*)"', TEXT)
    assert disallowed
    for tool in ["Edit", "Write", "NotebookEdit", "WebFetch", "WebSearch"]:
        assert tool in disallowed.group(1).split(",")


def test_claude_returns_structured_summary():
    schema = '{"type":"object","properties":{"summary":{"type":"string"}},"required":["summary"]}'
    assert f"--json-schema '{schema}'" in TEXT


# --- Summary output ----------------------------------------------------------

def test_summary_is_checked_and_becomes_job_output():
    m = re.search(r"^          SUMMARY: \$\{\{ fromJSON\(steps\.(\w+)\.outputs\.structured_output\)\.summary \}\}$", TEXT, re.MULTILINE)
    assert m
    assert has_line(rf"^        id: {m.group(1)}$")
    script = next(b for b in run_blocks() if "SUMMARY" in b and "RELEASE_VERSION" not in b)
    assert '[ -z "${SUMMARY}" ]' in script
    assert "exit 1" in script
    job_out = re.search(r"^    outputs:\n      summary: \$\{\{ steps\.(\w+)\.outputs\.summary \}\}$", TEXT, re.MULTILINE)
    assert job_out
    assert has_line(rf"^        id: {job_out.group(1)}$")


def test_manual_run_writes_step_summary():
    assert has_line(r"^        if: github\.event_name == 'workflow_dispatch'$")
    assert '>> "$GITHUB_STEP_SUMMARY"' in TEXT
