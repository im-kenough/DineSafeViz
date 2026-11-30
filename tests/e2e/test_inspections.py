"""Browser tests for the quarterly inspections timeline: the open month, lazy-loaded months and quarter links."""
import re

from playwright.sync_api import expect


def test_inspections_shows_quarter_with_first_month_open(page):
    page.goto("/inspections")
    expect(page.locator("h2.page-heading")).to_contain_text(re.compile(r"^DineSafe Inspections \| Q"))
    first_month = page.locator("details.month-box").first
    expect(first_month).to_have_attribute("open", "")
    expect(first_month.locator("div.est-card").first).to_be_visible()


def test_opening_a_closed_month_loads_it(page):
    page.goto("/inspections")
    # The second month starts closed. Picked by position, so it stays the same box once open.
    month = page.locator("details.month-box").nth(1)
    month.locator("summary").click()
    # timeline.js swaps the "Load" link for the month's inspections. A full
    # month is a big page, so allow longer than the 5 s default.
    loaded = month.locator("div.est-card, p.no-data:not(:has-text('Load'))").first
    expect(loaded).to_be_visible(timeout=20_000)


def test_previous_quarter_link_changes_heading(page):
    page.goto("/inspections")
    heading = page.locator("h2.page-heading")
    before = heading.inner_text()
    page.click("a.quarter-link[rel=prev]")
    expect(heading).not_to_have_text(before)
    expect(heading).to_contain_text("DineSafe Inspections | Q")
