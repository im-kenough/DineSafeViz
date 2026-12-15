"""A broken or made-up link shows the site's own "Page not found" page, and
its button goes back home (src/dsv-app/templates/error.html)."""
import re

from playwright.sync_api import expect


def test_unknown_restaurant_shows_not_found_page(page, page_problems):
    response = page.goto("/establishment/zzz")
    assert response.status == 404
    expect(page.locator(".page-heading")).to_have_text("Page not found")
    # The 404 (and the browser's console line about it) is what this test
    # expects, so it isn't a problem for page_problems.
    page_problems[:] = [p for p in page_problems if "404" not in p]
    page.get_by_role("link", name="Back to Home").click()
    expect(page).to_have_url(re.compile(r"/$"))
    expect(page.locator(".hero")).to_be_visible()
