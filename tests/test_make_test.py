"""infra/make/test.mk, checked with make -n (prints the commands, runs nothing)."""
import os

import pytest

from helpers import ROOT, at, run


def make(*args, home):
    """Run make in the repo root with HOME pointed at an empty tmp dir."""
    result = run(["make", "--no-print-directory", "-C", ROOT, *args], {**os.environ, "HOME": str(home)})
    assert result.returncode == 0, result.stderr
    return result.stdout.splitlines()


@pytest.mark.parametrize("target", ["dsv-snapshot", "dsv-ci-dataset", "dsv-e2e", "dsv-e2e-ci-dataset",
                                    "dsv-e2e-clean", "dsv-local-ci"])
def test_help_lists_the_target_with_its_help_text(tmp_path, target):
    out = make("--no-print-directory", "help", home=tmp_path)
    assert any(line.startswith(f"{target}\t") and len(line) > len(target) + 5 for line in out)


@pytest.mark.parametrize("target, command", [("dsv-e2e", "scripts/e2e.sh run"),
                                             ("dsv-e2e-ci-dataset", "scripts/e2e.sh run --ci-dataset"),
                                             ("dsv-local-ci", "scripts/local-ci.sh"),
                                             ("dsv-iac-e2e", "infra/scripts/iac-e2e.sh run")])
def test_target_installs_the_browser_venv_first(tmp_path, target, command):
    out = make("-n", target, home=tmp_path)
    venv = f"{tmp_path}/.cache/dsv-e2e/venv"
    assert (at(out, f"python3 -m venv {venv}")
            < at(out, f"{venv}/bin/pip install -q --require-hashes -r tests/e2e/requirements.txt")
            < at(out, f"{venv}/bin/python -m playwright install chromium")
            < at(out, f"touch {venv}/.installed")
            < at(out, command))


@pytest.mark.parametrize("target, command", [("dsv-snapshot", "scripts/e2e.sh snapshot"),
                                             ("dsv-ci-dataset", "scripts/e2e.sh ci-dataset"),
                                             ("dsv-e2e-clean", "scripts/e2e.sh clean")])
def test_target_runs_without_the_browser_venv(tmp_path, target, command):
    out = make("-n", target, home=tmp_path)
    assert any(command in line for line in out)
    assert not any("venv" in line for line in out)
