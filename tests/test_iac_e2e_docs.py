"""The IaC e2e how-to describes make dsv-iac-e2e on stg02 (#441)."""
import re

from helpers import ROOT

PAGE = ROOT / "docs" / "how-to" / "test" / "iac-e2e.md"
LOCAL_TESTING = ROOT / "docs" / "how-to" / "test" / "local-testing.md"
BUILD_ENV = ROOT / "docs" / "how-to" / "iac" / "build-an-environment.md"
SCRIPT = ROOT / "infra" / "scripts" / "iac-e2e.sh"

SECTIONS = (
    "What it does",
    "When it runs",
    "Cost",
    "Before the first run",
    "Run it",
    "A failed run",
    "Safety",
    "Checks on any env",
)
# cmd_run's steps in iac-e2e.sh, in order (the last three are destroy_steps).
RUN_STEPS = (
    "check-gone",
    "dsv-infra",
    "dsv-vms",
    "deploy-dsv-app",
    "rerun-dsv-vms",
    "rerun-deploy-dsv-app",
    "secrets",
    "browser-tests",
    "destroy-dsv-vms",
    "destroy-dsv-infra",
    "confirm-gone",
)
# Gitignored files the operator makes from an example; they aren't in a checkout.
USER_MADE = {"infra/terraform/dsv/envs/stg02/backend.hcl"}


def section(name):
    text = PAGE.read_text()
    return re.search(rf"^## {name}\n(.*?)(?=^## |\Z)", text, re.S | re.M).group(1)


def test_page_has_title_and_sections():
    text = PAGE.read_text()
    assert text.startswith("# ")
    headings = re.findall(r"^## (.+)$", text, re.M)
    assert headings == list(SECTIONS)


def test_what_it_does_lists_the_run_steps_in_order():
    script = SCRIPT.read_text()
    for name in RUN_STEPS:
        assert f"step {name} " in script, name
    text = section("What it does")
    positions = [text.index(f"`{s}`") for s in RUN_STEPS]
    assert positions == sorted(positions)
    assert "passed run always destroys stg02" in text
    assert "failed or stopped run never destroys" in text


def test_run_it_has_exit_codes_and_lock():
    text = section("Run it")
    for code in ("0", "1", "2", "4", "130"):
        assert re.search(rf"^\| `{code}` \|", text, re.M), code
    assert "Exits 0 pass, 1 fail, 2 bad arguments, 4 lock timeout, 130 Ctrl-C" in SCRIPT.read_text()
    assert "90 min" in text
    assert "lock" in text


def test_cost_and_when_it_runs():
    cost = section("Cost")
    assert "$0.10–0.25 CAD" in cost
    assert "$0.30 CAD a day" in cost
    when = section("When it runs")
    assert "`iac-e2e`" in when
    assert "make dsv-check" in when


def test_failed_run_and_checks_on_any_env():
    failed = section("A failed run")
    assert "~/.cache/dsv-iac-e2e/logs/<UTC time>/NN-<step>.log" in failed
    assert "make dsv-iac-e2e-clean" in failed
    checks = section("Checks on any env")
    assert "infra/scripts/dsv-env.sh <env> infra/scripts/dsv-state-check.sh empty|gone|secrets" in checks


def test_paths_targets_and_links_exist():
    text = PAGE.read_text()
    code = re.findall(r"`([^`]+)`", text)
    paths = {
        word.split(":")[0]
        for span in code
        for word in span.split()
        if re.match(r"(infra|docs|tests|src|scripts)/", word)
    }
    assert paths
    for path in paths - USER_MADE:
        assert (ROOT / path).exists(), path
    for path in USER_MADE & paths:
        assert (ROOT / path).parent.is_dir(), path

    make_text = (ROOT / "Makefile").read_text() + "".join(
        p.read_text() for p in (ROOT / "infra" / "make").glob("*.mk")
    )
    targets = set(re.findall(r"^([a-z][a-z0-9-]*):", make_text, re.M))
    named = re.findall(r"make ([a-z][a-z0-9-]*)", text)
    assert named
    for target in named:
        assert target in targets, target
    if "make ~/.cache/dsv-e2e/venv/.installed" in text:
        assert "E2E_READY := $(E2E_VENV)/.installed" in make_text

    for link in re.findall(r"\]\(([^)#:]+)(?:#[^)]*)?\)", text):
        assert (PAGE.parent / link).exists(), link


def test_page_has_no_secrets_or_ips():
    text = PAGE.read_text()
    assert not re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", text)
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", text)
    assert "- Never test against `https://dinesafeviz.com`." in section("Safety").splitlines()


def test_other_docs_link_to_page():
    assert "(iac-e2e.md)" in LOCAL_TESTING.read_text()
    build = BUILD_ENV.read_text()
    assert "(../test/iac-e2e.md)" in build
    assert build.index("(../test/iac-e2e.md)") < build.index("## ")
