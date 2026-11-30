"""scripts/local-ci.sh with fake lint and test tools on PATH: it runs CI's
checks in order, stops at the first failure, and runs the browser tests only
when the app changed."""
import os
import shutil

import pytest

from helpers import ROOT, calls, run

# CI's lint and test commands, in ci.yml's order, as the fakes log them.
CHECKS = [
    "ruff check .",
    "git ls-files -z *.sh tests/fakes/*",
    "shellcheck scripts/a.sh",
    "yamllint .",
    "actionlint ",  # the fake logs "<name> <args>", and actionlint has none
    "zizmor .",
    "pytest tests",
    "pytest src/dsv-app/tests",
    "pytest src/dsv-pipeline/tests",
]
DIFF = "git diff --name-only origin/main...HEAD"
E2E = "e2e.sh run"

# Logs "<name> <args>" and fails when its name is $FAKE_FAIL. The fake git
# prints one NUL-ended file for ls-files, and $FAKE_DIFF for diff (or fails
# when $FAKE_NO_MAIN is set, as it does without origin/main).
FAKE = """#!/usr/bin/env bash
name=${0##*/}
echo "$name $*" >> "$FAKE_LOG"
if [[ $name == git && $1 == ls-files ]]; then printf 'scripts/a.sh\\0'; fi
if [[ $name == git && $1 == diff ]]; then
  [[ -n ${FAKE_NO_MAIN:-} ]] && exit 128
  printf '%s\\n' "${FAKE_DIFF:-}"
fi
[[ $name != "${FAKE_FAIL:-}" ]]
"""


@pytest.fixture
def ci(tmp_path):
    """A repo copy holding local-ci.sh, lib.sh and a fake e2e.sh, plus fake
    tools on PATH. Returns (repo, env, log)."""
    repo, bin_dir, log = tmp_path / "repo", tmp_path / "bin", tmp_path / "calls.log"
    (repo / "scripts").mkdir(parents=True)
    bin_dir.mkdir()
    for name in ("local-ci.sh", "lib.sh"):
        shutil.copy(ROOT / "scripts" / name, repo / "scripts" / name)
    fakes = [bin_dir / n for n in ("ruff", "git", "shellcheck", "yamllint", "actionlint", "zizmor", "pytest")]
    for path in [*fakes, repo / "scripts" / "e2e.sh"]:
        path.write_text(FAKE)
        path.chmod(0o755)
    log.touch()
    env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_LOG": str(log)}
    return repo, env, log


def local_ci(ci, *args, cwd=None, **extra):
    repo, env, _ = ci
    return run([repo / "scripts" / "local-ci.sh", *args], {**env, **extra}, cwd=cwd or repo / "scripts")


def test_runs_every_check_in_order_from_the_repo_root(ci):
    result = local_ci(ci, FAKE_DIFF="README.md")
    assert result.returncode == 0, result.stderr
    assert calls(ci[2]) == [*CHECKS, DIFF]
    assert "skipping the browser tests" in result.stdout


@pytest.mark.parametrize("tool", ["ruff", "shellcheck", "zizmor", "pytest"])
def test_stops_at_the_first_failing_check(ci, tool):
    result = local_ci(ci, FAKE_FAIL=tool)
    assert result.returncode == 1
    lines = calls(ci[2])
    assert lines[-1].startswith(tool)
    assert DIFF not in lines


def test_runs_browser_tests_when_the_app_changed(ci):
    result = local_ci(ci, FAKE_DIFF="src/dsv-app/app.py")
    assert result.returncode == 0, result.stderr
    assert calls(ci[2])[-2:] == [DIFF, E2E]


def test_browser_test_failure_exits_1(ci):
    assert local_ci(ci, FAKE_DIFF="src/dsv-app/app.py", FAKE_FAIL="e2e.sh").returncode == 1


def test_runs_browser_tests_when_origin_main_is_missing(ci):
    result = local_ci(ci, FAKE_NO_MAIN="1")
    assert result.returncode == 0, result.stderr
    assert calls(ci[2])[-1] == E2E


def test_no_e2e_never_runs_browser_tests(ci):
    result = local_ci(ci, "--no-e2e", FAKE_DIFF="src/dsv-app/app.py")
    assert result.returncode == 0, result.stderr
    assert E2E not in calls(ci[2])
    assert calls(ci[2])[-1] == CHECKS[-1]  # not even the diff


@pytest.mark.parametrize("args", [("bogus",), ("--no-e2e", "extra")])
def test_rejects_bad_arguments(ci, args):
    result = local_ci(ci, *args)
    assert result.returncode == 2
    assert "usage" in result.stderr
    assert calls(ci[2]) == []


def test_pre_push_hook_runs_local_ci():
    import yaml

    hooks = [h for r in yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text())["repos"] for h in r["hooks"]]
    hook = next(h for h in hooks if h["id"] == "local-ci")
    assert hook["entry"] == "scripts/local-ci.sh"
    assert hook["stages"] == ["pre-push"]
    assert hook["language"] == "system"
    assert hook["pass_filenames"] is False and hook["always_run"] is True
    text = (ROOT / ".pre-commit-config.yaml").read_text()
    assert "pre-commit install --hook-type pre-push" in text
