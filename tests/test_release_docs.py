"""The release docs (#526): the CI reference and the prod deploy how-to
describe the rel-promote / rel-prod flow, not the old tag-push one.
Only structure is checked (names, commands, counts, links), not wording."""
import re

from helpers import ROOT

CI_PAGE = ROOT / "docs" / "ref" / "4-ci.md"
DEPLOY_PAGE = ROOT / "docs" / "how-to" / "deploy" / "deploy-prod.md"
PAGES = [CI_PAGE, DEPLOY_PAGE]

NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}


def test_ci_page_lists_release_workflows():
    text = CI_PAGE.read_text()
    for name in ("rel-promote.yml", "rel-prod.yml", "rel-notes-summary.yml"):
        assert f".github/workflows/{name}" in text, name
    assert "publish-release" not in text
    assert "four workflows" not in text


def test_ci_page_workflow_count_matches_table():
    text = CI_PAGE.read_text()
    stated = re.search(r"There are (\w+) workflows", text).group(1)
    rows = re.findall(r"^\| `\.github/workflows/[^`]+\.yml`", text, re.M)
    assert NUMBER_WORDS[stated] == len(rows)


def test_deploy_page_uses_release_workflows():
    text = DEPLOY_PAGE.read_text()
    assert "gh workflow run rel-promote.yml -f release_version=" in text
    assert "gh workflow run rel-prod.yml -f release_version=" in text
    assert "git push origin v" not in text
    assert "git tag v" not in text


def test_only_rel_prod_publishes_the_release():
    """Every sentence that says a release gets published names rel-prod."""
    for page in PAGES:
        text = page.read_text()
        assert "release_version" in text, page.name
        # Drop code blocks and headings; turn inline code into one word, so
        # quoted error messages aren't read as claims.
        prose = re.sub(r"```.*?```", "", text, flags=re.S)
        prose = re.sub(r"^#.*$", "", prose, flags=re.M)
        prose = re.sub(r"`[^`]*`", lambda m: "rel-prod" if "rel-prod" in m[0] else "CODE", prose)
        for sentence in re.split(r"(?<=[.!?])\s+|\n\n|\n\|", prose):
            if re.search(r"\bpublish(es)?\b.*\b(draft|release)\b", sentence, re.I | re.S):
                assert "rel-prod" in sentence, (page.name, sentence)


def test_relative_links_resolve():
    for page in PAGES:
        text = page.read_text()
        for link in re.findall(r"\]\(([^)#:]+)(?:#[^)]*)?\)", text):
            assert (page.parent / link).exists(), (page.name, link)
