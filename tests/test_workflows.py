"""Checks that apply to every workflow in .github/workflows.

Reads the files as plain text (no YAML library in CI), matching lines by regex.
"""
import re

import pytest

from helpers import ROOT

WORKFLOWS = sorted((ROOT / ".github/workflows").glob("*.yml"))


def run_scripts(text):
    """Every run: script in a workflow, as one string each (block or single line)."""
    scripts = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        match = re.match(r"^(\s*)(?:- )?run:\s*(.*)$", line)
        if not match:
            continue
        indent, rest = len(match.group(1)), match.group(2)
        if not rest.startswith(("|", ">")):
            scripts.append(rest)
            continue
        body = []
        for later in lines[i + 1:]:
            if later.strip() and len(later) - len(later.lstrip()) <= indent:
                break
            body.append(later)
        scripts.append("\n".join(body))
    return scripts


def test_there_are_workflows_to_check():
    assert WORKFLOWS


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda path: path.name)
def test_every_action_is_sha_pinned_with_version_comment(workflow):
    for ref, rest in re.findall(r"uses: (\S+)(.*)$", workflow.read_text(), re.MULTILINE):
        if ref.startswith("./"):
            continue  # local reusable workflow, not an action
        if ref.startswith("docker://"):
            assert re.search(r"@sha256:[0-9a-f]{64}$", ref), ref  # image pinned by digest
            continue
        assert re.fullmatch(r"[^@\s]+@[0-9a-f]{40}", ref), ref
        assert re.fullmatch(r" # v\d.*", rest), ref


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda path: path.name)
def test_no_expressions_inside_run_scripts(workflow):
    # Pass inputs through env: so a crafted value can't inject shell code.
    for script in run_scripts(workflow.read_text()):
        assert "${{" not in script, script
