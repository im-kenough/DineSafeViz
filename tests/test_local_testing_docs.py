"""The local testing how-to and the CI reference describe the local checks (#426)."""
import re

from helpers import ROOT

PAGE = ROOT / "docs" / "how-to" / "test" / "local-testing.md"
CI_DOC = ROOT / "docs" / "ref" / "4-ci.md"
USE_CASES = ROOT / "docs" / "ref" / "1-use-cases.md"


def test_page_exists_and_e2e_script_points_to_it():
    assert PAGE.is_file()
    assert "docs/how-to/test/local-testing.md" in (ROOT / "scripts" / "e2e.sh").read_text()


def test_page_names_the_commands():
    text = PAGE.read_text()
    for phrase in (
        "make dsv-check",
        "make dsv-local-ci",
        "make dsv-snapshot",
        "make dsv-e2e`",
        "make dsv-e2e-clean",
        "make dsv-iac-e2e",
        "--no-e2e",
        "pre-commit install --hook-type pre-push",
    ):
        assert phrase in text, phrase


def test_page_compares_local_and_github_checks():
    rows = [line for line in PAGE.read_text().splitlines() if line.startswith("|")]
    for check in ("Lint", "Test", "Dependency review", "Build and scan", "CodeQL"):
        assert any(f"`{check}" in row for row in rows), check
    for local_only in ("Browser tests", "dsv-iac-e2e"):
        row = next(r for r in rows if local_only in r and "Local only" in r)
        assert row


def test_page_states_cost_and_targets():
    text = PAGE.read_text()
    assert "CAD" in text
    assert "localhost:8080" in text
    assert "Never test against `https://dinesafeviz.com`" in text


def test_ci_doc_links_to_page():
    text = CI_DOC.read_text()
    assert "../how-to/test/local-testing.md" in text
    assert "## Local checks before a push" in text


def test_use_cases_name_their_browser_tests():
    text = USE_CASES.read_text()
    for uc, test in (
        ("UC-USR-01", "test_inspections.py"),
        ("UC-USR-02", "test_dashboard.py"),
        ("UC-USR-03", "test_search.py"),
        ("UC-USR-04", "test_establishment.py"),
    ):
        section = re.search(rf"### {uc}:.*?(?=\n### |\n## )", text, re.S).group(0)
        assert f"- Test: `tests/e2e/{test}`" in section, uc
        assert (ROOT / "tests" / "e2e" / test).is_file()
