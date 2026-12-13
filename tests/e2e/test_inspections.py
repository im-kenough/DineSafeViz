"""UC-USR-01: browse the inspections page: expand every month, then step to
the previous quarter and back (docs/ref/1-use-cases.md)."""
from playwright.sync_api import expect


def test_expand_all_opens_and_loads_every_month(page):
    page.goto("/inspections")
    page.locator("#toggle-all").click()
    for box in page.locator("details.month-box").all():
        expect(box).to_have_attribute("open", "")
    expect(page.locator("#toggle-all")).to_have_attribute("aria-label", "Collapse all")
    # Closed months load when opened; a "Load ..." or "Could not load" link
    # left behind means a month's fetch never finished or failed.
    # Expand all starts one fetch per month; on a busy machine they can take over 5 s
    expect(page.locator(".month-body p.no-data a")).to_have_count(0, timeout=30_000)


def test_previous_then_next_quarter_comes_back(page):
    page.goto("/inspections")
    heading = page.locator(".page-heading")
    start = heading.text_content()
    page.locator("a.quarter-link[rel=prev]").click()
    expect(heading).not_to_have_text(start)
    page.locator("a.quarter-link[rel=next]").click()
    expect(heading).to_have_text(start)
