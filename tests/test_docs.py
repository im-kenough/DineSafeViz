"""The test, build and deploy docs: the paths, make targets and links they name
exist, and the how-tos hold no IDs. Wording and which page links to which are not
checked, so the pages can change freely."""
import re

import pytest

from helpers import ROOT

DOCS = ROOT / "docs"
HOW_TOS = ["how-to/test/iac-e2e.md", "how-to/test/local-testing.md", "how-to/test/verify-an-environment.md"]
# Gitignored files the operator makes from an example; they aren't in a checkout.
USER_MADE = {"infra/terraform/dsv/envs/stg02/backend.hcl"}


@pytest.mark.parametrize("doc", HOW_TOS)
def test_paths_and_make_targets_exist(doc):
    # USER_MADE files only need their folder. Paths with a <...> placeholder are skipped.
    text = (DOCS / doc).read_text()
    paths = {
        word.split(":")[0]
        for span in re.findall(r"`([^`]+)`", text)
        for word in span.split()
        if re.match(r"(infra|docs|tests|src|scripts)/", word) and "<" not in word
    }
    assert paths
    for path in paths:
        if path in USER_MADE:
            assert (ROOT / path).parent.is_dir(), path
        else:
            assert (ROOT / path).exists(), path

    make_text = (ROOT / "Makefile").read_text() + "".join(
        p.read_text() for p in (ROOT / "infra" / "make").glob("*.mk")
    )
    targets = set(re.findall(r"^([a-z][a-z0-9-]*):", make_text, re.M))
    # Only look in code (fenced blocks and `inline` spans), so prose like
    # "make sure" isn't read as a make target.
    fenced = re.findall(r"```(.*?)```", text, re.S)
    inline = re.findall(r"`([^`]+)`", re.sub(r"```.*?```", "", text, flags=re.S))
    code = "\n".join(fenced + inline)
    for target in re.findall(r"make ([a-z][a-z0-9-]*)", code):
        assert target in targets, target


@pytest.mark.parametrize("doc", [
    *HOW_TOS,
    "how-to/deploy/continuous-delivery-stg.md",
    "how-to/deploy/deploy-prod.md",
    "how-to/iac/build-an-environment.md",
    "how-to/iac/cut-over-prod01.md",
    "ref/4-ci.md",
    "ref/9-testing.md",
])
def test_relative_links_resolve(doc):
    page = DOCS / doc
    links = re.findall(r"\]\(([^)#:]+)(?:#[^)]*)?\)", page.read_text())
    assert links
    for link in links:
        assert (page.parent / link).exists(), link


@pytest.mark.parametrize("doc", HOW_TOS)
def test_page_has_no_ids(doc):
    # A GUID is a subscription, tenant or app ID.
    text = (DOCS / doc).read_text()
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", text, re.I)


def test_browser_tests_named_in_use_cases_exist():
    named = re.findall(r"`(tests/e2e/[^`]+\.py)`", (DOCS / "ref/1-use-cases.md").read_text())
    assert named
    for path in named:
        assert (ROOT / path).is_file(), path
