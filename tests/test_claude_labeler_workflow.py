"""claude-labeler.yml applies Claude's label only if the repo has it.

Runs the step's script with a fake gh. Reads the workflow as plain text.
"""
import json
import os

import pytest

from helpers import ROOT, calls, run, run_scripts

TEXT = (ROOT / ".github" / "workflows" / "claude-labeler.yml").read_text()

# "label list" applies the --jq filter to labels.json, like the real gh.
FAKE_GH = """#!/usr/bin/env bash
if [[ "$1 $2" == "label list" ]]; then
  while [[ $1 != --jq ]]; do shift; done
  jq -r "$2" "$FAKE_DIR/labels.json"
else
  echo "gh $*" >> "$FAKE_DIR/calls.log"
fi
"""


@pytest.fixture
def apply_label(tmp_path):
    [script] = [s for s in run_scripts(TEXT) if "--add-label" in s]
    (tmp_path / "labels.json").write_text(json.dumps([{"name": "infosec"}, {"name": "ci-cd"}]))
    (tmp_path / "calls.log").touch()
    gh = tmp_path / "gh"
    gh.write_text(FAKE_GH)
    gh.chmod(0o755)

    def _apply(label):
        env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "FAKE_DIR": str(tmp_path), "LABEL": label, "PR_NUMBER": "7"}
        return run(["bash", "-c", script], env), calls(tmp_path / "calls.log")

    return _apply


def test_applies_a_label_the_repo_has(apply_label):
    result, lines = apply_label("infosec")
    assert result.returncode == 0, result.stderr
    assert lines == ["gh pr edit 7 --add-label infosec"]


# gh splits --add-label on commas, so "infosec,ci-cd" would add two.
@pytest.mark.parametrize("label", ["made-up", "infosec,ci-cd", "info", "INFOSEC", "", "infosec\nci-cd"])
def test_refuses_anything_else(apply_label, label):
    result, lines = apply_label(label)
    assert result.returncode != 0
    assert lines == []
