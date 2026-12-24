"""The Claude review workflows must not read text that strangers wrote.

Reads the files as plain text (no YAML library in CI), like test_workflows.py.
"""
import json
import os
import re

import pytest

from helpers import ROOT, run, run_scripts

WORKFLOWS = ["claude-code-review.yml", "claude-security-review.yml"]


@pytest.fixture(params=WORKFLOWS)
def text(request):
    return (ROOT / ".github" / "workflows" / request.param).read_text()


def allowed_tools(text):
    return re.search(r'--allowedTools "([^"]*)"', text).group(1)


def test_claude_cannot_fetch_comments_itself(text):
    tools = allowed_tools(text)
    # gh pr view takes --comments, so only one exact command is allowed.
    assert "Bash(gh pr view:*)" not in tools
    assert "Bash(gh api" not in tools
    assert "--comments" not in text


def test_claude_has_no_git_command_that_writes_files(text):
    # git diff, log and show all take --output=<file>.
    assert not re.search(r"Bash\(git (diff|log|show):", allowed_tools(text))


def test_comments_file_keeps_only_trusted_authors(text, tmp_path):
    """Runs the step that saves the comments, with a fake gh that applies its --jq filter."""
    [script] = [s for s in run_scripts(text) if "review-comments" in s]
    comments = [{"user": {"login": login}, "body": f"by {login}", "path": "a.py", "line": 1}
                for login in ("im-kenough", "claude[bot]", "stranger")]
    (tmp_path / "comments.json").write_text(json.dumps(comments))
    gh = tmp_path / "gh"
    gh.write_text('#!/usr/bin/env bash\nwhile [[ $1 != --jq ]]; do shift; done\njq -r "$2" "$FAKE_DIR/comments.json"\n')
    gh.chmod(0o755)
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "FAKE_DIR": str(tmp_path),
           "REPO": "im-kenough/DineSafeViz", "PR": "1", "OWNER": "im-kenough"}
    result = run(["bash", "-c", script], env, cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    saved = (tmp_path / "review-comments.txt").read_text()
    assert "by im-kenough" in saved and "by claude[bot]" in saved
    assert "stranger" not in saved
