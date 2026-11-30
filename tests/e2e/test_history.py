"""Browser test for a restaurant's history page, opened from the search results."""
import re

from playwright.sync_api import expect


def test_result_card_opens_restaurant_history(page):
    page.goto("/search?q=pizza")
    card = page.locator("a.result-card").first
    name = card.locator("strong").first.inner_text()
    card.click()
    expect(page).to_have_url(re.compile(r"/establishment/[^/]+$"))
    expect(page.locator("h2.page-heading")).to_contain_text(name)
    expect(page.locator("div.day-box").first).to_be_visible()
