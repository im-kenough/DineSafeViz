"""scripts/local-ci.sh with fake lint and test tools on PATH: it runs CI's
checks in order, stops at the first failure, runs the browser tests only
when the app changed, and skips every check when only unchecked files changed."""
import os
import shutil

import pytest

from helpers import ROOT, calls, run

# The commands of ci.yml's Lint and Test jobs, as the fakes log them.
CHECKS = [
    "ruff check .",
    "git ls-files -z *.sh tests/fakes/*",
    "shellcheck scripts/a.sh",
    "yamllint .",
    "actionlint ",  # the fake logs "<name> <args>", and actionlint has none
    "zizmor .",
    "pytest tests -n auto --dist loadgroup",
    "pytest src/dsv-app/tests",
    "pytest src/dsv-pipeline/tests",
]
DIFF = "git diff --name-only --no-renames --merge-base origin/main"
UNTRACKED = "git ls-files --others --exclude-standard"
E2E = "e2e.sh run"

# Logs "<name> <args>" and fails when its name is $FAKE_FAIL. The fake git
# prints $FAKE_UNTRACKED for ls-files --others, one NUL-ended file for other
# ls-files calls, and $FAKE_DIFF for diff (or fails when $FAKE_NO_MAIN is set,
# as it does without origin/main). Like real git, an empty value prints nothing.
FAKE = """#!/usr/bin/env bash
name=${0##*/}
echo "$name $*" >> "$FAKE_LOG"
if [[ $name == git && $1 == ls-files && $2 == --others ]]; then
  [[ -n ${FAKE_UNTRACKED:-} ]] && printf '%s\\n' "$FAKE_UNTRACKED"
elif [[ $name == git && $1 == ls-files ]]; then
  printf 'scripts/a.sh\\0'
fi
if [[ $name == git && $1 == diff ]]; then
  [[ -n ${FAKE_NO_MAIN:-} ]] && exit 128
  [[ -n ${FAKE_DIFF:-} ]] && printf '%s\\n' "$FAKE_DIFF"
fi
[[ $name != "${FAKE_FAIL:-}" ]]
"""


@pytest.fixture
def ci(tmp_path):
    """A repo copy holding local-ci.sh, lib.sh, ci-checks.sh and a fake e2e.sh, plus fake
    tools on PATH. Returns (repo, env, log)."""
    repo, bin_dir, log = tmp_path / "repo", tmp_path / "bin", tmp_path / "calls.log"
    (repo / "scripts").mkdir(parents=True)
    bin_dir.mkdir()
    for name in ("local-ci.sh", "lib.sh", "ci-checks.sh"):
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
    result = local_ci(ci, FAKE_DIFF="Makefile")
    assert result.returncode == 0, result.stderr
    assert calls(ci[2]) == [DIFF, UNTRACKED, *CHECKS]
    assert "skipping the browser tests" in result.stdout


def test_uses_the_repo_venv_tools_before_path(ci):
    # The pre-push hook gets your login PATH, where pytest may run an old
    # system Python. The repo's .venv (Python 3.14, requirements-ci.txt) wins.
    repo, _, log = ci
    venv_bin = repo / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    venv_pytest = venv_bin / "pytest"
    venv_pytest.write_text('#!/usr/bin/env bash\necho "venv-pytest $*" >> "$FAKE_LOG"\n')
    venv_pytest.chmod(0o755)
    result = local_ci(ci, "--no-e2e")
    assert result.returncode == 0, result.stderr
    lines = calls(log)
    assert "venv-pytest tests -n auto --dist loadgroup" in lines
    assert "pytest tests -n auto --dist loadgroup" not in lines


@pytest.mark.parametrize("tool", ["ruff", "shellcheck", "zizmor", "pytest"])
def test_stops_at_the_first_failing_check(ci, tool):
    # An app change, so a script that kept going after a failure would reach e2e.sh.
    result = local_ci(ci, FAKE_FAIL=tool, FAKE_DIFF="src/dsv-app/app.py")
    assert result.returncode == 1
    lines = calls(ci[2])
    assert lines[-1].startswith(tool)
    assert E2E not in lines


def test_runs_browser_tests_when_the_app_changed(ci):
    result = local_ci(ci, FAKE_DIFF="src/dsv-app/app.py")
    assert result.returncode == 0, result.stderr
    assert calls(ci[2]) == [DIFF, UNTRACKED, *CHECKS, E2E]


@pytest.mark.parametrize("path", [
    "src/dsv-nginx/nginx.conf", "src/dsv-db/migrations/001.sql",
    "src/dsv-pipeline/loader.py", "docker-compose.yml", "tests/e2e/test_x.py",
    "scripts/lib.sh", "deploy/dev.env-example",
])
def test_runs_browser_tests_when_their_stack_changed(ci, path):
    assert local_ci(ci, FAKE_DIFF=path).returncode == 0
    assert calls(ci[2]) == [DIFF, UNTRACKED, *CHECKS, E2E]


def test_runs_browser_tests_when_a_new_app_file_is_not_git_added(ci):
    assert local_ci(ci, FAKE_DIFF="README.md", FAKE_UNTRACKED="src/dsv-app/new.py").returncode == 0
    assert calls(ci[2])[-1] == E2E


def test_browser_test_failure_exits_1(ci):
    assert local_ci(ci, FAKE_DIFF="src/dsv-app/app.py", FAKE_FAIL="e2e.sh").returncode == 1


def test_runs_browser_tests_when_origin_main_is_missing(ci):
    result = local_ci(ci, FAKE_NO_MAIN="1")
    assert result.returncode == 0, result.stderr
    assert calls(ci[2]) == [DIFF, *CHECKS, E2E]


def test_no_e2e_never_runs_browser_tests(ci):
    result = local_ci(ci, "--no-e2e", FAKE_DIFF="src/dsv-app/app.py")
    assert result.returncode == 0, result.stderr
    assert calls(ci[2]) == [DIFF, UNTRACKED, *CHECKS]


# ---- Only unchecked files changed: skip every check ----------------------------

@pytest.mark.parametrize("path", [
    "README.md", ".zap/rules.tsv", ".gitleaksignore", "README.md\n.gitleaksignore",
])
def test_only_unchecked_files_changed_skips_every_check(ci, path):
    result = local_ci(ci, FAKE_DIFF=path)
    assert result.returncode == 0, result.stderr
    assert calls(ci[2]) == [DIFF, UNTRACKED]
    assert "skipping the checks" in result.stdout


def test_only_unchecked_skip_applies_with_no_e2e(ci):
    assert local_ci(ci, "--no-e2e", FAKE_DIFF="README.md").returncode == 0
    assert calls(ci[2]) == [DIFF, UNTRACKED]


def test_only_unchecked_untracked_file_skips_every_check(ci):
    # A clean checkout plus one new README.md not yet git added.
    assert local_ci(ci, FAKE_UNTRACKED="README.md").returncode == 0
    assert calls(ci[2]) == [DIFF, UNTRACKED]


@pytest.mark.parametrize("path", [
    "README.md\ntests/test_x.py",  # unchecked plus code
    "docs/ref/4-ci.md", "docs/how-to/test/local-testing.md",  # pytest tests reads docs/
    "src/dsv-app/static/vendor/leaflet/SOURCE.md",  # Markdown a test reads
    "tests/e2e/ci-dataset/README.md",
    ".zap/bad.yaml",  # yamllint reads it
    ".github/workflows/ci.yml", "infra/terraform/dsv/10-infra/main.tf",
    "requirements-ci.txt", "ruff.toml",
    "README.md.bak", ".gitleaksignore.bak",  # only near-misses of the unchecked paths
])
def test_any_checked_file_runs_the_checks(ci, path):
    assert local_ci(ci, "--no-e2e", FAKE_DIFF=path).returncode == 0
    assert calls(ci[2]) == [DIFF, UNTRACKED, *CHECKS]


def test_new_code_file_not_git_added_runs_the_checks(ci):
    assert local_ci(ci, "--no-e2e", FAKE_DIFF="README.md", FAKE_UNTRACKED="tests/test_new.py").returncode == 0
    assert calls(ci[2]) == [DIFF, UNTRACKED, *CHECKS]


def test_no_changes_runs_the_checks(ci):
    # Nothing to compare (e.g. on main itself): check everything, don't skip.
    assert local_ci(ci, "--no-e2e").returncode == 0
    assert calls(ci[2]) == [DIFF, UNTRACKED, *CHECKS]


# ---- Arguments and the pre-push hook --------------------------------------------

@pytest.mark.parametrize("args", [("bogus",), ("--no-e2e", "extra")])
def test_rejects_bad_arguments(ci, args):
    result = local_ci(ci, *args)
    assert result.returncode == 2
    assert "usage" in result.stderr
    assert calls(ci[2]) == []


def test_pre_push_hook_runs_local_ci():
    text = (ROOT / ".pre-commit-config.yaml").read_text()
    hook = text.split("- id: local-ci\n", 1)[1].split("- repo:", 1)[0]
    for line in (
        "entry: scripts/local-ci.sh",
        "stages: [pre-push]",
        "language: system",
        "pass_filenames: false",
        "always_run: true",
        "verbose: true",
    ):
        assert line in hook
    assert "pre-commit install --hook-type pre-push" in text
