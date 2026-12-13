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


def open_pin_popup(page):
    """Open a restaurant page and click its pin, which setView puts at the map's centre."""
    page.goto("/search?q=pizza")
    page.locator(".result-card").first.click()
    expect(page.locator("#map canvas")).to_be_attached()
    page.locator("#map").click()
    popup = page.locator(".leaflet-popup .map-popup")
    expect(popup).to_be_visible()
    return popup


def test_map_pin_opens_its_restaurant_card(page):
    popup = open_pin_popup(page)
    # The heading's first line is the name; address and dates follow as spans.
    name = page.locator(".page-heading").inner_text().splitlines()[0]
    expect(popup.locator("strong").first).to_have_text(name)
    expect(popup).to_have_attribute("href", re.compile(r"/establishment/"))


def test_pin_popup_clears_zoom_buttons_on_narrow_screen(page):
    page.set_viewport_size({"width": 375, "height": 667})
    open_pin_popup(page)
    popup = page.locator(".leaflet-popup")
    expect(popup).to_be_visible()
    # Auto-pan may still be moving the map, so wait for the boxes to separate.
    expect(page.locator(".leaflet-control-zoom")).to_be_visible()
    page.wait_for_function("""() => {
        const a = document.querySelector(".leaflet-popup").getBoundingClientRect();
        const b = document.querySelector(".leaflet-control-zoom").getBoundingClientRect();
        return a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top;
    }""")


def test_back_to_results_returns_to_same_search(page):
    page.goto("/search?q=pizza")
    page.locator(".result-card").first.click()
    back = page.get_by_role("link", name="Back to results")
    assert back.bounding_box()["height"] >= 44, "back link under the 44px tap target"
    back.click()
    expect(page).to_have_url(re.compile(r"/search\?q=pizza&page=1$"))
    expect(page.locator(".results")).to_be_visible()
