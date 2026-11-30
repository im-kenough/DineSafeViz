"""The local testing how-to (#426): what it names exists, it holds no IPs or
IDs, and other docs link to it. Wording is not checked, so the page can change freely."""
import re

from helpers import ROOT, check_doc_refs, check_no_ips_or_ids

PAGE = ROOT / "docs" / "how-to" / "test" / "local-testing.md"


def test_paths_targets_and_links_exist():
    check_doc_refs(PAGE)


def test_page_has_no_ips_or_ids():
    check_no_ips_or_ids(PAGE)


def test_other_files_point_to_page():
    assert "docs/how-to/test/local-testing.md" in (ROOT / "scripts" / "e2e.sh").read_text()
    assert "../how-to/test/local-testing.md" in (ROOT / "docs" / "ref" / "4-ci.md").read_text()


def test_browser_tests_named_in_use_cases_exist():
    text = (ROOT / "docs" / "ref" / "1-use-cases.md").read_text()
    named = re.findall(r"`(tests/e2e/[^`]+\.py)`", text)
    assert named
    for path in named:
        assert (ROOT / path).is_file(), path
