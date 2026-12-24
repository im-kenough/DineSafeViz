"""scripts/ci-checks.sh: the shell-lint file list and the "app changed" path
regex that local-ci.sh, `make dsv-check` and ci.yml all source, so each
rule lives in one file."""
import os
import subprocess

import pytest

from helpers import ROOT, calls, run

CI_CHECKS = ROOT / "scripts" / "ci-checks.sh"

# Logs "<name> <args>" and fails when its name is $FAKE_FAIL. The fake git
# prints one NUL-ended file for ls-files, as the real one does with -z.
FAKE = """#!/usr/bin/env bash
name=${0##*/}
echo "$name $*" >> "$FAKE_LOG"
[[ $name == git ]] && printf 'scripts/a.sh\\0'
[[ $name != "${FAKE_FAIL:-}" ]]
"""


def call(function, env=None, input=None):
    """Source ci-checks.sh in a fresh bash and run one of its functions."""
    env = env or {"PATH": os.environ["PATH"]}
    return run(["bash", "-c", f'source "{CI_CHECKS}" && {function}'], env, input=input)


def test_is_meant_to_be_sourced():
    lines = CI_CHECKS.read_text().splitlines()
    assert lines[0] == "# shellcheck shell=bash"
    assert lines[1].startswith("# ")
    assert not os.access(CI_CHECKS, os.X_OK)


# ---- is_app_path_change: paths on stdin, one per line --------------------------

@pytest.mark.parametrize("paths", [
    "src/x", "scripts/lib.sh", "deploy/dev.env-example", "docker-compose.yml",
    "tests/e2e/t.py", "README.md\ndocs/x.md\nsrc/dsv-app/app.py",
])
def test_app_paths_count_as_an_app_change(paths):
    assert call("is_app_path_change", input=paths + "\n").returncode == 0


@pytest.mark.parametrize("paths", ["README.md\n", "docs/ref/4-ci.md\n", ""])
def test_other_paths_are_not_an_app_change(paths):
    assert call("is_app_path_change", input=paths).returncode == 1


# ---- lint_shell: shellcheck over every tracked shell script --------------------

@pytest.fixture
def fake_env(tmp_path):
    bin_dir, log = tmp_path / "bin", tmp_path / "calls.log"
    bin_dir.mkdir()
    for name in ("git", "shellcheck"):
        (bin_dir / name).write_text(FAKE)
        (bin_dir / name).chmod(0o755)
    log.touch()
    return {"PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_LOG": str(log)}, log


def test_lint_shell_runs_shellcheck_on_the_tracked_scripts(fake_env):
    env, log = fake_env
    assert call("lint_shell", env).returncode == 0
    assert calls(log) == ["git ls-files -z *.sh tests/fakes/*", "shellcheck scripts/a.sh"]


def test_lint_shell_fails_when_shellcheck_fails(fake_env):
    env, _ = fake_env
    assert call("lint_shell", {**env, "FAKE_FAIL": "shellcheck"}).returncode != 0


# ---- Each rule lives only in ci-checks.sh ---------------------------------------

@pytest.mark.parametrize("rule", [
    "'*.sh' 'tests/fakes/*'",
    "^(src/|scripts/|deploy/|docker-compose|tests/e2e/)",
])
def test_rule_lives_only_in_ci_checks(rule):
    tracked = subprocess.run(
        ["git", "ls-files", "-z", "scripts", ".github", "infra", "docs", "Makefile"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout.split("\0")
    found = [
        path for path in tracked
        if path and (ROOT / path).is_file()
        and rule in (ROOT / path).read_text(errors="ignore")
    ]
    assert found == ["scripts/ci-checks.sh"]


def test_dsv_check_lints_shell_with_ci_checks():
    assert "source scripts/ci-checks.sh && lint_shell" in (ROOT / "infra/make/dsv.mk").read_text()


def test_local_ci_sources_ci_checks():
    text = (ROOT / "scripts/local-ci.sh").read_text()
    assert 'source "$(dirname "${BASH_SOURCE[0]}")/ci-checks.sh"' in text
    assert "  check lint_shell\n" in text
    assert 'is_app_path_change <<<"$changed" || run_e2e=false' in text
