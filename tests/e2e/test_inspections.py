"""UC-USR-01: browse the inspections page: expand every month, step to the
previous quarter and back, and pick a quarter from the top bar's
Inspections menu (docs/ref/1-use-cases.md)."""
import re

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


def test_inspections_menu_opens_the_picked_quarter(page):
    page.goto("/inspections")
    menu = page.locator("details.dropdown")
    menu.locator(":scope > summary").click()
    # Any quarter other than the one on screen.
    pick = menu.locator(".picker-grid a.picker-cell:not(.active)").first
    href = pick.get_attribute("href")
    pick.click()
    expect(page).to_have_url(re.compile(re.escape(href) + "$"))
    # The menu now marks the picked quarter as the current page.
    expect(menu.locator("a[aria-current=page]")).to_have_attribute("href", href)
    expect(page.locator("details.month-box").first).to_be_visible()


def test_back_from_a_restaurant_returns_to_its_card(page):
    page.goto("/inspections")
    # The previous quarter's months are complete, so the page has cards to scroll past.
    # Wait for the whole page: a count taken while it loads picks a card near the top.
    with page.expect_navigation(wait_until="load"):
        page.locator("a.quarter-link[rel=prev]").click()
    links = page.locator(".month-box[open] .est-link")
    # A card far down: cards off screen aren't drawn (content-visibility in style.css).
    link = links.nth(links.count() // 2)
    link.click()
    expect(page).to_have_url(re.compile(r"/establishment/"))
    page.go_back()
    expect(link).to_be_in_viewport()
