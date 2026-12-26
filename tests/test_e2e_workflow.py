"""The changes and e2e (Browser tests) jobs in ci.yml. The changes job's script
runs for real, in a throwaway git repo. The rest is read as plain text,
matching lines by regex.
"""
import os
import re
import shutil

import pytest

from helpers import ROOT, has_line, run, run_step

CI = (ROOT / ".github/workflows/ci.yml").read_text()


def job(name):
    """A job's body, from its header to the next top-level job (or EOF)."""
    match = re.search(rf"^  {name}:\n((?:(?:    .*)?\n)+)", CI, re.MULTILINE)
    return match.group(1) if match else ""


CHANGES = job("changes")
E2E = job("e2e")


# --- changes job: which paths count as an app change ----------------------------

def test_changes_job_outputs_app():
    assert CHANGES
    assert has_line(CHANGES, r"^    outputs:\n      app: \$\{\{ steps\.\S+\.outputs\.app \}\}$")


@pytest.fixture
def pushed_repo(tmp_path):
    """A repo with scripts/ci-checks.sh and three commits: "start", "docs" (a
    README change) and "app" (a src/ change). Returns (repo, env, commits, git)."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts/ci-checks.sh", repo / "scripts")
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}

    def git(*args):
        result = run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], env, cwd=repo)
        assert result.returncode == 0, result.stderr
        return result.stdout.strip()

    git("init", "-q", "-b", "main")
    commits = {}
    for name, path in [("start", "a.txt"), ("docs", "README.md"), ("app", "src/app.py")]:
        (repo / path).parent.mkdir(exist_ok=True)
        (repo / path).write_text(name)
        git("add", ".")
        git("commit", "-q", "-m", name)
        commits[name] = git("rev-parse", "HEAD")
    return repo, env | {"PR_BASE": "", "PUSH_BEFORE": ""}, commits, git


@pytest.mark.parametrize("variable", ["PR_BASE", "PUSH_BEFORE"])
@pytest.mark.parametrize("base, head, app", [("start", "docs", "false"), ("docs", "app", "true")])
def test_changes_job_looks_at_the_paths_since_the_base(pushed_repo, variable, base, head, app):
    repo, env, commits, git = pushed_repo
    git("checkout", "-q", commits[head])
    result, outputs, _ = run_step(CHANGES, "List changed paths", env | {variable: commits[base]}, cwd=repo)
    assert result.returncode == 0, result.stderr
    assert outputs == f"app={app}\n"


# A manual run, a new branch, and a base that a force push removed.
@pytest.mark.parametrize("base", ["", "0" * 40, "1" * 40])
def test_changes_job_runs_the_browser_tests_without_a_usable_base(pushed_repo, base):
    repo, env, commits, git = pushed_repo
    git("checkout", "-q", commits["docs"])
    result, outputs, _ = run_step(CHANGES, "List changed paths", env | {"PUSH_BEFORE": base}, cwd=repo)
    assert result.returncode == 0, result.stderr
    assert outputs == "app=true\n"


def test_changes_job_passes_base_shas_via_env():
    assert has_line(CHANGES, r"^          PR_BASE: \$\{\{ github\.event\.pull_request\.base\.sha \}\}$")
    assert has_line(CHANGES, r"^          PUSH_BEFORE: \$\{\{ github\.event\.before \}\}$")


def test_changes_job_checks_out_full_history():
    assert has_line(CHANGES, r"^          fetch-depth: 0$")
    assert has_line(CHANGES, r"^          persist-credentials: false$")


# --- e2e job: trigger and setup -------------------------------------------------

def test_e2e_job_runs_only_on_app_changes():
    assert E2E
    assert has_line(E2E, r"^    name: Browser tests$")
    assert has_line(E2E, r"^    needs: changes$")
    assert has_line(E2E, r"^    if: needs\.changes\.outputs\.app == 'true'$")


def test_workflow_has_no_path_filter():
    on_block = re.search(r"^on:\n((?:  .*\n|\n)+?)\S", CI, re.MULTILINE).group(1)
    assert "paths" not in on_block


def test_e2e_job_installs_tools_and_runs_ci_dataset():
    assert has_line(E2E, r"^          persist-credentials: false$")
    assert has_line(E2E, r"^          python-version: \"3\.14\"$")
    assert "tests/e2e/requirements.txt" in E2E
    assert "python -m playwright install --with-deps --only-shell chromium" in E2E
    # The build runs in the background, so its failure counts only if it's waited for.
    assert re.search(r'scripts/e2e\.sh images &\n\s+images_pid=\$!\n(?:.*\n)+?\s+wait "\$images_pid"\n', E2E)
    assert has_line(E2E, r"^\s+E2E_VENV: ")
    assert "scripts/e2e.sh run --ci-dataset" in E2E


def test_e2e_job_uploads_artifacts_on_failure():
    step = re.search(r"- name: .*\n        if: failure\(\)\n        uses: actions/upload-artifact@.*\n        with:\n((?:          .*\n)+)", E2E)
    assert step
    assert "path: tests/e2e/.artifacts/" in step.group(1)
    assert "retention-days: 14" in step.group(1)


# --- Secrets, permissions ----------------------------------------------


def test_new_jobs_use_only_the_dhi_login_and_read_only_token():
    assert "secrets." not in CHANGES
    # The read-only Docker login that pulls the dhi.io images.
    assert set(re.findall(r"secrets\.(\w+)", E2E)) == {"DHI_USERNAME", "DHI_TOKEN"}
    for body in (CHANGES, E2E):
        perms = re.search(r"^    permissions:\n((?:      .*\n)+)", body, re.MULTILINE)
        assert perms is None or perms.group(1) == "      contents: read\n"
    assert has_line(CI, r"^permissions:\n  contents: read$")


def test_publish_images_waits_for_the_required_checks():
    # Not e2e: it is skipped when the app didn't change.
    assert has_line(job("publish-images"), r"^    needs: \[lint, secret-scan, iac-scan, test, build-scan\]$")
