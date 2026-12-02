"""UC-USR-04: open a restaurant from the search results and see its
inspection history, newest first, with a small map (docs/ref/1-use-cases.md)."""
import re
from datetime import datetime

from playwright.sync_api import expect


def test_result_opens_history_newest_first_with_map(page):
    page.goto("/search?q=pizza")
    page.locator(".result-card").first.click()
    expect(page).to_have_url(re.compile(r"/establishment/"))
    expect(page.locator(".page-heading")).to_be_visible()
    expect(page.locator("#map")).to_be_visible()
    days = [datetime.strptime(text, "%A, %B %d, %Y")
            for text in page.locator(".day-box h2").all_inner_texts()]
    assert days, "no inspections shown"
    assert days == sorted(days, reverse=True)


def test_back_to_results_returns_to_same_search(page):
    page.goto("/search?q=pizza")
    page.locator(".result-card").first.click()
    back = page.get_by_role("link", name="Back to results")
    assert back.bounding_box()["height"] >= 44, "back link under the 44px tap target"
    back.click()
    expect(page).to_have_url(re.compile(r"/search\?q=pizza&page=1$"))
    expect(page.locator(".results")).to_be_visible()
