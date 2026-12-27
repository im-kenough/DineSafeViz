"""UC-USR-01: browse the inspections page: expand every month, step to the
previous quarter and back, pick a quarter from the top bar's Inspections
menu, and go back from a restaurant to its card (docs/ref/1-use-cases.md)."""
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


def open_a_card_and_go_back(page):
    """Opens a restaurant far down the previous quarter and comes back.
    Returns the page's restaurant links and the one that was opened."""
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
    return links, link


def scroll_to(link):
    """Scrolls a restaurant's card to the top of the screen and returns where
    it is, two frames later (the cards around it have been drawn by then)."""
    return link.evaluate("""link => new Promise(done => {
        const card = link.closest('.est-card');
        card.scrollIntoView();
        // A little further, so the place to come back to isn't simply the card's top.
        window.scrollBy(0, 40);
        requestAnimationFrame(() => requestAnimationFrame(() => done(card.getBoundingClientRect().top)));
    })""")


def expect_card_at(page, link, top):
    """Waits until the card is back where it was on the screen."""
    page.wait_for_function(
        "([link, top]) => Math.abs(link.closest('.est-card').getBoundingClientRect().top - top) < 5",
        arg=[link.element_handle(), top])


def test_back_from_a_restaurant_returns_to_its_card(page):
    _, link = open_a_card_and_go_back(page)
    expect(link).to_be_in_viewport()


def test_back_after_scrolling_on_returns_to_the_new_place(page):
    links, opened = open_a_card_and_go_back(page)
    expect(opened).to_be_in_viewport()
    link = links.nth(links.count() * 3 // 4)
    top = scroll_to(link)
    # click() would first scroll up to the tab bar, and that would be the place saved.
    page.locator("nav.tabs a", has_text="Info").dispatch_event("click")
    expect(page).to_have_url(re.compile(r"/info$"))
    page.go_back()
    expect_card_at(page, link, top)


def test_reload_after_back_keeps_the_place(page):
    _, link = open_a_card_and_go_back(page)
    expect(link).to_be_in_viewport()
    top = scroll_to(link)
    page.reload()
    expect_card_at(page, link, top)
