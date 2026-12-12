"""The release docs (#526): every relative link in the CI reference and the
prod deploy how-to resolves. Wording is not checked, so the pages can change freely."""
import re

from helpers import ROOT

PAGES = [
    ROOT / "docs" / "ref" / "4-ci.md",
    ROOT / "docs" / "how-to" / "deploy" / "deploy-prod.md",
]


def test_relative_links_resolve():
    for page in PAGES:
        text = page.read_text()
        for link in re.findall(r"\]\(([^)#:]+)(?:#[^)]*)?\)", text):
            assert (page.parent / link).exists(), (page.name, link)
