"""The IaC e2e how-to (#441): what it names exists, it holds no IPs or IDs,
and other docs link to it. Wording is not checked, so the page can change freely."""
from helpers import ROOT, check_doc_refs, check_no_ips_or_ids

PAGE = ROOT / "docs" / "how-to" / "test" / "iac-e2e.md"
# Gitignored files the operator makes from an example; they aren't in a checkout.
USER_MADE = {"infra/terraform/dsv/envs/stg02/backend.hcl"}


def test_paths_targets_and_links_exist():
    check_doc_refs(PAGE, USER_MADE)


def test_page_has_no_ips_or_ids():
    check_no_ips_or_ids(PAGE)


def test_other_docs_link_to_page():
    assert "(iac-e2e.md)" in (ROOT / "docs" / "how-to" / "test" / "local-testing.md").read_text()
    assert "(../test/iac-e2e.md)" in (ROOT / "docs" / "how-to" / "iac" / "build-an-environment.md").read_text()
