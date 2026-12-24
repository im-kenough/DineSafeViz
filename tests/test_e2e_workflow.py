"""Structural checks of the changes and e2e (Browser tests) jobs in ci.yml.

Reads the file as plain text (no YAML library in CI), matching lines by regex.
"""
import re

from helpers import ROOT, has_line, run_scripts

CI = (ROOT / ".github/workflows/ci.yml").read_text()
DAST = (ROOT / ".github/workflows/dast.yml").read_text()


def job(name):
    """A job's body, from its header to the next top-level job (or EOF)."""
    match = re.search(rf"^  {name}:\n((?:(?:    .*)?\n)+)", CI, re.MULTILINE)
    return match.group(1) if match else ""


CHANGES = job("changes")
E2E = job("e2e")


# --- changes job: which paths count as an app change ----------------------------

def test_changes_job_outputs_app_from_path_regex():
    assert CHANGES
    assert has_line(CHANGES, r"^    outputs:\n      app: \$\{\{ steps\.\S+\.outputs\.app \}\}$")
    assert "git diff --name-only" in CHANGES


def test_changes_job_uses_the_shared_app_path_check():
    # scripts/ci-checks.sh holds the regex; local-ci.sh sources it too.
    script = run_scripts(CHANGES)[0]
    assert "# shellcheck source=/dev/null\nsource scripts/ci-checks.sh\n" in script.replace("          ", "")
    no_base = script.index("No usable base")
    app_check = script.index('elif is_app_path_change <<<"${changed}"; then')
    assert no_base < app_check


def test_changes_job_passes_base_shas_via_env():
    assert has_line(CHANGES, r"^          \w+: \$\{\{ github\.event\.pull_request\.base\.sha \}\}$")
    assert has_line(CHANGES, r"^          \w+: \$\{\{ github\.event\.before \}\}$")
    # No github context inlined in run: scripts (template injection).
    blocks = run_scripts(CHANGES)
    assert blocks
    for block in blocks:
        assert "${{" not in block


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
    assert "python -m playwright install --with-deps chromium" in E2E
    assert has_line(E2E, r"^\s+E2E_VENV: ")
    assert "scripts/e2e.sh run --ci-dataset" in E2E


def test_e2e_job_uploads_artifacts_on_failure():
    step = re.search(r"- name: .*\n        if: failure\(\)\n        uses: actions/upload-artifact@.*\n        with:\n((?:          .*\n)+)", E2E)
    assert step
    assert "path: tests/e2e/.artifacts/" in step.group(1)
    assert "retention-days: 14" in step.group(1)


# --- Pinning, secrets, permissions ----------------------------------------------

def test_new_jobs_pin_actions_like_the_rest():
    other = CI.replace(CHANGES, "").replace(E2E, "") + DAST
    uses = re.findall(r"uses: (\S+)@(\S+)( # v\d\S*)?", CHANGES + E2E)
    assert uses
    for action, ref, comment in uses:
        assert re.fullmatch(r"[0-9a-f]{40}", ref), action
        assert comment, action
        assert re.search(rf"uses: {re.escape(action)}@{ref} # v", other), action


def test_new_jobs_use_only_the_dhi_login_and_read_only_token():
    assert "secrets." not in CHANGES
    # The read-only Docker login that pulls the dhi.io images.
    assert set(re.findall(r"secrets\.(\w+)", E2E)) == {"DHI_USERNAME", "DHI_TOKEN"}
    for body in (CHANGES, E2E):
        perms = re.search(r"^    permissions:\n((?:      .*\n)+)", body, re.MULTILINE)
        assert perms is None or perms.group(1) == "      contents: read\n"
    assert has_line(CI, r"^permissions:\n  contents: read$")


def test_publish_images_needs_every_check():
    assert has_line(job("publish-images"), r"^    needs: \[lint, secret-scan, iac-scan, test, build-scan\]$")
