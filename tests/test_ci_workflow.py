"""Structural checks of the Lint, Secret scan, IaC scan and Test jobs in ci.yml.

Reads the file as plain text, matching lines by regex.
"""
import re

from helpers import run_scripts
from test_e2e_workflow import CI, has_line, job

LINT = job("lint")
SECRET_SCAN = job("secret-scan")
IAC_SCAN = job("iac-scan")
TEST = job("test")
JOBS = (LINT, SECRET_SCAN, IAC_SCAN, TEST)

# Names only, so a version bump doesn't touch these tests. test_workflows.py
# checks that every action and image is pinned by SHA or digest.
GITLEAKS = "docker://ghcr.io/gitleaks/gitleaks"
HADOLINT = "docker://ghcr.io/hadolint/hadolint"
CHECKOUT = "actions/checkout"
SETUP_PYTHON = "actions/setup-python"
TRIVY = "aquasecurity/trivy-action"


def step_uses_and_runs(body):
    """A job's steps, in order: the action or image name of each uses: (no
    version), and the value of each run:."""
    steps = re.findall(r"^\s+(?:- )?(uses|run): (.+)$", body, re.MULTILINE)
    return [re.split(r"@|:v\d", value)[0] if key == "uses" else value for key, value in steps]


# --- Lint: the fast linters only ------------------------------------------------

def test_lint_job_runs_the_linters_in_order():
    assert has_line(LINT, r"^    name: Lint$")
    assert step_uses_and_runs(LINT) == [
        CHECKOUT,
        SETUP_PYTHON,
        "pip install --require-hashes -r requirements-ci.txt",
        "ruff check --output-format github .",
        "|",  # shellcheck: source scripts/ci-checks.sh, then lint_shell
        "yamllint --format github .",
        "actionlint -color",
        "zizmor --format github .",
    ]
    assert has_line(LINT, r'^          python-version: "3\.14"$')
    assert has_line(LINT, r"^          GH_TOKEN: \$\{\{ github\.token \}\}$")


def test_lint_job_lints_shell_with_ci_checks():
    step = LINT.split("- name: Lint shell scripts (shellcheck)\n", 1)[1]
    script = run_scripts(step)[0]
    assert script.split() == [
        "#", "shellcheck", "source=/dev/null", "source", "scripts/ci-checks.sh", "lint_shell",
    ]


def test_lint_job_has_no_scanners_or_full_history():
    for word in ("gitleaks", "trivy", "hadolint", "fetch-depth"):
        assert word not in LINT.lower(), word


# --- Secret scan: gitleaks over the full history --------------------------------

def test_secret_scan_job_runs_gitleaks_on_full_history():
    assert has_line(SECRET_SCAN, r"^    name: Secret scan$")
    assert step_uses_and_runs(SECRET_SCAN) == [CHECKOUT, GITLEAKS]
    assert has_line(SECRET_SCAN, r"^          fetch-depth: 0$")
    assert has_line(SECRET_SCAN, r'^          GIT_CONFIG_COUNT: "1"$')
    assert has_line(SECRET_SCAN, r"^          GIT_CONFIG_KEY_0: safe\.directory$")
    assert has_line(SECRET_SCAN, r"^          GIT_CONFIG_VALUE_0: /github/workspace$")
    assert has_line(SECRET_SCAN, r"^          args: git --redact --no-banner --verbose \.$")


# --- IaC scan: one Trivy config scan, full table, CRITICAL gate, hadolint -------

TRIVY_TABLE = "trivy convert --format table --exit-code 0 trivy-config.json"
TRIVY_GATE = "trivy convert --format table --severity CRITICAL --exit-code 1 trivy-config.json"


def test_iac_scan_job_runs_trivy_and_hadolint_without_python():
    assert has_line(IAC_SCAN, r"^    name: IaC scan$")
    assert step_uses_and_runs(IAC_SCAN) == [CHECKOUT, TRIVY, TRIVY_TABLE, TRIVY_GATE, HADOLINT]
    assert "/bin/hadolint --failure-threshold warning" in IAC_SCAN
    assert "pip install" not in IAC_SCAN
    assert "setup-python" not in IAC_SCAN


def test_iac_scan_job_scans_once_to_json():
    assert IAC_SCAN.count("uses: aquasecurity/trivy-action@") == 1
    assert has_line(IAC_SCAN, r"^          scan-type: config$")
    assert has_line(IAC_SCAN, r"^          scan-ref: \.$")
    assert has_line(IAC_SCAN, r"^          format: json$")
    assert has_line(IAC_SCAN, r"^          output: trivy-config\.json$")
    assert has_line(IAC_SCAN, r'^          exit-code: "0"$')
    assert "severity:" not in IAC_SCAN


def test_build_scan_job_keeps_its_two_image_scans():
    build_scan = job("build-scan")
    assert build_scan.count("uses: aquasecurity/trivy-action@") == 2
    assert "category: image-${{ matrix.image }}" in build_scan


# --- Test: one matrix leg per suite ---------------------------------------------

def test_test_job_is_a_matrix_of_the_three_suites():
    assert has_line(TEST, r"^    name: Test \(\$\{\{ matrix\.name \}\}\)$")
    assert has_line(TEST, r"^      fail-fast: false$")
    legs = re.findall(r"^          - name: (\S+)\n            path: (\S+)\n            workers: (\S+)$", TEST, re.MULTILINE)
    assert legs == [
        ("repo", "tests", "auto"),
        ("dsv-app", "src/dsv-app/tests", "0"),
        ("dsv-pipeline", "src/dsv-pipeline/tests", "0"),
    ]


def test_test_job_installs_then_runs_one_pytest():
    runs = step_uses_and_runs(TEST)
    assert runs[:3] == [CHECKOUT, SETUP_PYTHON, ">-"]
    # The path goes in through env:, never inline in run: (template injection).
    # Only the repo suite starts dhi.io images, so only it logs in.
    assert runs[3] == "docker/login-action"
    assert has_line(TEST, r"^        if: matrix\.name == 'repo'$")
    assert runs[4:] == ['pytest "$SUITE_PATH" -n "$WORKERS" --dist loadgroup']
    assert has_line(TEST, r"^          SUITE_PATH: \$\{\{ matrix\.path \}\}$")
    assert has_line(TEST, r"^          WORKERS: \$\{\{ matrix\.workers \}\}$")
    assert "pip install --require-hashes\n" in TEST
    assert "-r src/dsv-app/requirements-dev.txt" in TEST


# --- Permissions ----------------------------------------------------

def test_split_jobs_add_no_permissions_or_credentials():
    for body in JOBS:
        assert body
        assert "permissions:" not in body
        checkouts = body.count("uses: actions/checkout@")
        assert checkouts == 1
        assert body.count("persist-credentials: false") == checkouts
    assert has_line(CI, r"^permissions:\n  contents: read$")
