"""The release summary workflow (rel-notes-summary.yml). Its shell steps run for
real in bash. The rest is read as plain text, matching lines by regex.
"""
import os
import re

import pytest

from helpers import ROOT, has_line, run, run_step

WORKFLOW = ROOT / ".github/workflows/rel-notes-summary.yml"
REVIEW = ROOT / ".github/workflows/claude-code-review.yml"
TEXT = WORKFLOW.read_text()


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
    assert has_line(TEXT, r"^permissions:\n  contents: read\n\n")
    assert has_line(TEXT, r"^    permissions:\n      contents: read\n      id-token: write( #.*)?\n    [a-z]")
    writes = re.findall(r"^\s*([\w-]+): write", TEXT, re.MULTILINE)
    assert writes == ["id-token"]


def test_has_timeout():
    assert has_line(TEXT, r"^    timeout-minutes: \d+$")


# --- Checkout ----------------------------------------------------------------

def test_checkout_fetches_history_without_credentials():
    block = re.search(r"uses: actions/checkout@[0-9a-f]{40} # v\S+\n        with:\n((?:          .*\n)+)", TEXT)
    assert block
    assert "fetch-depth: 0" in block.group(1)
    assert "persist-credentials: false" in block.group(1)


# --- Range step --------------------------------------------------------------

@pytest.fixture
def release_repo(tmp_path):
    """A clone with commits "first", "one" (tagged v1.0.0), "two" (tagged
    v1.1.0) and "main", like the runner's checkout. Returns (dir, env, commits)."""
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    origin, clone = tmp_path / "origin", tmp_path / "clone"
    origin.mkdir()

    def git(*args, cwd=origin):
        result = run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], env, cwd=cwd)
        assert result.returncode == 0, result.stderr
        return result.stdout.strip()

    git("init", "-q", "-b", "main")
    commits = {}
    for name, tag in [("first", None), ("one", "v1.0.0"), ("two", "v1.1.0"), ("main", None)]:
        git("commit", "-q", "--allow-empty", "-m", name)
        commits[name] = git("rev-parse", "HEAD")
        if tag:
            git("tag", tag)
    git("clone", "-q", str(origin), str(clone))
    return clone, env, commits


@pytest.mark.parametrize("version, base, head", [
    ("1.2.0", "two", "main"),  # not tagged yet: up to main
    ("1.1.0", "one", "two"),  # already tagged: up to its tag
    ("1.0.0", "first", "one"),  # no release before it: from the first commit
])
def test_range_step_finds_the_last_release_and_the_new_one(release_repo, version, base, head):
    clone, env, commits = release_repo
    result, outputs, _ = run_step(TEXT, "Find the release range", env | {"RELEASE_VERSION": version}, cwd=clone)
    assert result.returncode == 0, result.stderr
    assert outputs == f"base={commits[base]}\nhead={commits[head]}\n"


@pytest.mark.parametrize("version", ["", "1.2", "v1.2.3", "1.2.3; id", "1.2.3\n4.5.6"])
def test_range_step_refuses_anything_but_x_y_z(release_repo, version):
    clone, env, _ = release_repo
    result, outputs, _ = run_step(TEXT, "Find the release range", env | {"RELEASE_VERSION": version}, cwd=clone)
    assert result.returncode == 1
    assert "::error::" in result.stdout
    assert outputs == ""


def test_range_step_gets_the_version_through_env():
    assert has_line(TEXT, r"^          RELEASE_VERSION: \$\{\{ inputs\.release_version \}\}$")


# --- Claude step -------------------------------------------------------------

def test_claude_action_matches_review_workflow_pin_and_secret():
    pin = re.search(r"uses: (anthropics/claude-code-action@[0-9a-f]{40} # \S+)", REVIEW.read_text())
    assert pin
    assert has_line(TEXT, rf"^        uses: {re.escape(pin.group(1))}$")
    assert has_line(TEXT, r"^          claude_code_oauth_token: \$\{\{ secrets\.CLAUDE_CODE_OAUTH_TOKEN \}\}$")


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

def test_summary_becomes_job_output():
    m = re.search(r"^          SUMMARY: \$\{\{ fromJSON\(steps\.(\w+)\.outputs\.structured_output\)\.summary \}\}$", TEXT, re.MULTILINE)
    assert m
    assert has_line(TEXT, rf"^        id: {m.group(1)}$")
    summary = rf"\$\{{\{{ fromJSON\(steps\.{m.group(1)}\.outputs\.structured_output\)\.summary \}}\}}"
    assert has_line(TEXT, rf"^    outputs:\n      summary: {summary}$")


@pytest.mark.parametrize("summary, ok", [("## Summary", True), ("", False)])
def test_an_empty_summary_fails_the_job(summary, ok):
    result, _, _ = run_step(TEXT, "Check the summary", {"PATH": os.environ["PATH"], "SUMMARY": summary})
    assert (result.returncode == 0) == ok


def test_manual_run_shows_the_summary():
    assert has_line(TEXT, r"^        if: github\.event_name == 'workflow_dispatch'$")
    _, _, shown = run_step(TEXT, "Show the summary on a manual run", {"PATH": os.environ["PATH"], "SUMMARY": "## Summary"})
    assert shown == "## Summary\n"
