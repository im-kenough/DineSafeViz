"""Browser tests for the restaurant search: a search with results and one without."""
import re

from playwright.sync_api import expect


def test_search_from_home_page_shows_results(page):
    page.goto("/")
    page.fill('input[name="q"]', "pizza")
    page.click("button.nav-btn")
    expect(page).to_have_url(re.compile(r"/search\?q=pizza$"))
    expect(page.locator("h2.page-heading")).to_contain_text('Results for "pizza"')
    expect(page.locator("a.result-card").first).to_be_visible()


def test_search_with_no_match_says_so(page):
    page.goto("/search?q=zzqqxxnomatch")
    expect(page.locator("p.no-data")).to_contain_text("No restaurants match")
    expect(page.locator("a.result-card")).to_have_count(0)
