"""The verify-an-environment how-to (#590): what it names exists, it holds no IDs,
and the deploy docs link to it. Wording is not checked, so the pages can change freely."""
import re

import pytest

from helpers import ROOT, check_doc_refs, check_no_ids

PAGE = ROOT / "docs" / "how-to" / "test" / "verify-an-environment.md"
LINKING_DOCS = [
    "docs/how-to/deploy/deploy-prod.md",
    "docs/how-to/deploy/continuous-delivery-stg.md",
    "docs/how-to/iac/build-an-environment.md",
    "docs/how-to/iac/cut-over-prod01.md",
    "docs/ref/9-testing.md",
]


def test_paths_targets_and_links_exist():
    check_doc_refs(PAGE)


def test_page_has_no_ids():
    check_no_ids(PAGE)


@pytest.mark.parametrize("doc", LINKING_DOCS)
def test_doc_links_to_page_and_its_links_resolve(doc):
    path = ROOT / doc
    links = re.findall(r"\]\(([^)#:]+)(?:#[^)]*)?\)", path.read_text())
    for link in links:
        assert (path.parent / link).exists(), link
    assert PAGE in [(path.parent / link).resolve() for link in links]
