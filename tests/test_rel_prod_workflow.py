"""The manual release-publish workflow (rel-prod.yml). Its steps run for real in
bash, with the fake gh and docker. The rest (trigger, permissions, job order)
is read as plain text, matching lines by regex.
"""
import re

import pytest

from helpers import ROOT, calls, has_line, run_scripts, run_step

WORKFLOWS = ROOT / ".github/workflows"
PROD = WORKFLOWS / "rel-prod.yml"
TEXT = PROD.read_text()


def job(name):
    """One job's body (its indented lines), or fail."""
    m = re.search(rf"^  {name}:\n((?:(?:    .*)?\n)+)", TEXT, re.MULTILINE)
    assert m, name
    return m.group(1)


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


def test_permissions_are_least_privilege():
    assert has_line(TEXT, r"^permissions:\n  contents: read\n\n")
    # GitHub hides drafts from read-only tokens, so check needs write too.
    writers = [name for name in ["check", "summary", "publish"]
               if re.search(r"^      contents: write$", job(name), re.MULTILINE)]
    assert writers == ["check", "publish"]
    assert len(re.findall(r"^\s*contents: write$", TEXT, re.MULTILINE)) == 2
    assert re.search(r"^      id-token: write", job("summary"), re.MULTILINE)


# --- check job -----------------------------------------------------------------

@pytest.fixture
def release_env(fake_env):
    """fake_env with what the workflow sets for release 1.2.3. Returns (env, log)."""
    env, log = fake_env
    return env | {"RELEASE_VERSION": "1.2.3", "TAG": "v1.2.3", "REGISTRY": "ghcr.io/example",
                  "SUMMARY": "## Summary", "SUMMARY_RESULT": "success"}, log


@pytest.mark.parametrize("version, ok", [
    ("1.2.3", True), ("10.20.30", True), ("", False), ("1.2", False), ("v1.2.3", False),
    ("1.2.3-rc1", False), ("1.2.3; id", False), ("1.2.3\n4.5.6", False),
])
def test_check_accepts_only_x_y_z(release_env, version, ok):
    env, _ = release_env
    result, _, _ = run_step(TEXT, "Validate the version format", env | {"RELEASE_VERSION": version})
    assert (result.returncode == 0) == ok
    assert ("::error::" in result.stdout) == (not ok)


@pytest.mark.parametrize("step, problem, message", [
    ("Check the tag exists", {"FAKE_GH_NO_TAG": "1"}, "Tag v1.2.3 doesn't exist"),
    ("Check the draft release exists", {"FAKE_GH_DRAFT": "false"}, "No draft release v1.2.3"),
    ("Check the draft release exists", {"FAKE_GH_DRAFT": "missing"}, "No draft release v1.2.3"),
    ("Check both images are in GHCR", {"FAKE_MISSING_IMAGES": "dsv-app:1.2.3"}, "dsv-app:1.2.3 not found"),
    ("Check both images are in GHCR", {"FAKE_MISSING_IMAGES": "dsv-pipeline:1.2.3"}, "dsv-pipeline:1.2.3 not found"),
])
def test_check_stops_when_something_is_missing(release_env, step, problem, message):
    env, _ = release_env
    result, _, _ = run_step(TEXT, step, env)
    assert result.returncode == 0, result.stdout + result.stderr
    result, _, _ = run_step(TEXT, step, env | problem)
    assert result.returncode == 1
    assert "::error::" in result.stdout and message in result.stdout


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


def test_publish_gets_the_summary_and_the_tag():
    body = job("publish")
    assert re.search(r"^      TAG: v\$\{\{ inputs\.release_version \}\}$", body, re.MULTILINE)
    assert re.search(r"^      SUMMARY: \$\{\{ needs\.summary\.outputs\.summary \}\}$", body, re.MULTILINE)
    assert re.search(r"^      SUMMARY_RESULT: \$\{\{ needs\.summary\.result \}\}$", body, re.MULTILINE)
    # The notes are edited before the release goes public.
    assert body.index("- name: Put the summary at the top of the notes") < body.index("- name: Publish the release")


def test_summary_goes_above_the_drafted_notes(release_env, tmp_path):
    env, log = release_env
    result, _, _ = run_step(TEXT, "Put the summary at the top of the notes", env, cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "notes.md").read_text() == "## Summary\n\nthe drafted notes\n"
    assert calls(log)[-1] == "gh release edit v1.2.3 --notes-file notes.md"


def test_notes_stay_as_they_are_when_the_summary_failed(release_env, tmp_path):
    env, log = release_env
    result, _, _ = run_step(TEXT, "Put the summary at the top of the notes",
                            env | {"SUMMARY": "", "SUMMARY_RESULT": "failure"}, cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert "::warning::" in result.stdout
    assert calls(log) == []


def test_publish_step_publishes_the_draft_and_links_it(release_env):
    env, log = release_env
    result, _, summary = run_step(TEXT, "Publish the release", env)
    assert result.returncode == 0, result.stderr
    assert calls(log)[0] == "gh release edit v1.2.3 --draft=false"
    assert "https://example.test/releases/v1.2.3" in summary


# --- Injection, checkout --------------------------------------------------------

def test_release_version_reaches_scripts_via_env():
    assert run_scripts(TEXT)
    assert has_line(TEXT, r"^      RELEASE_VERSION: \$\{\{ inputs\.release_version \}\}$")


def test_checkout_does_not_keep_credentials():
    checkouts = len(re.findall(r"uses: actions/checkout@", TEXT))
    assert len(re.findall(r"persist-credentials: false", TEXT)) == checkouts


# --- Other workflows ------------------------------------------------------------

def test_no_other_workflow_publishes_a_release():
    publishers = [path.name for path in WORKFLOWS.glob("*.yml") if "--draft=false" in path.read_text()]
    assert publishers == ["rel-prod.yml"]
