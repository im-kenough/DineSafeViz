"""UC-USR-03: search for a restaurant by name from the home page or the top
bar, page through the results and use the map (docs/ref/1-use-cases.md).
Real data, so it checks shape, not counts."""
import re

from playwright.sync_api import expect


# Browser JS: return the page position of the first painted canvas pixel.
FIND_PIN = """canvas => {
    const box = canvas.getBoundingClientRect();
    const pixels = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height).data;
    const scale = canvas.width / box.width;
    for (let y = 100; y < box.height - 30; y += 3) {
        for (let x = 70; x < box.width - 10; x += 3) {
            const i = (Math.round(y * scale) * canvas.width + Math.round(x * scale)) * 4;
            if (pixels[i + 3] === 255) return {x: box.left + x, y: box.top + y};
        }
    }
    return null;
}"""


def search_for(page, words):
    """Search the way a person does: the home page's search box and button."""
    page.goto("/")
    page.get_by_role("searchbox").fill(words)
    page.get_by_role("button", name="Search").click()


def test_search_shows_results_with_badges_and_map_pins(page):
    search_for(page, "pizza")
    expect(page).to_have_url(re.compile(r"/search\?q=pizza"))
    cards = page.locator(".result-card")
    expect(cards.first).to_be_visible()
    expect(page.locator(".result-card .status-badge")).to_have_count(cards.count())
    expect(page.locator("#map")).to_be_visible()
    # The map draws its pins on a canvas (preferCanvas in map.js), not as SVG.
    expect(page.locator("#map canvas")).to_be_attached()


def test_pager_moves_to_page_2_and_back(page):
    search_for(page, "pizza")
    pager = page.locator("nav.pager")
    pager.get_by_role("link", name="2", exact=True).click()
    expect(pager.locator("[aria-current=page]")).to_have_text("2")
    # Page 2 sends no pins: map.js shows the ones it saved on page 1.
    expect(page.locator("#map")).to_be_visible()
    pager.get_by_role("link", name="Previous page").click()
    expect(pager.locator("[aria-current=page]")).to_have_text("1")


def test_map_pin_opens_its_restaurant_card(page):
    search_for(page, "pizza")
    # Pins are drawn on a canvas, so find a painted pixel and click there,
    # away from the zoom buttons in the top-left corner.
    # Leaflet paints the canvas a frame or more after it is attached, so retry
    # FIND_PIN until it returns a pin (times out if no pins are ever drawn).
    canvas = page.locator("#map canvas").element_handle()
    pin = page.wait_for_function(FIND_PIN, arg=canvas).json_value()
    page.mouse.click(pin["x"], pin["y"])
    expect(page.locator(".leaflet-popup .map-popup")).to_be_visible()


def test_top_bar_search_works_from_another_page(page):
    page.goto("/info")
    page.locator("#nav-q").fill("pizza")
    page.locator("nav.tabs").get_by_role("button", name="Search").click()
    expect(page).to_have_url(re.compile(r"/search\?q=pizza"))
    expect(page.locator(".result-card").first).to_be_visible()


def test_too_short_search_shows_a_hint(page):
    # The search box won't submit one letter (minlength), so use the URL,
    # the way an old bookmark or a typed address would.
    page.goto("/search?q=a")
    expect(page.locator(".no-data")).to_contain_text("Type a word of at least")
    expect(page.locator(".result-card")).to_have_count(0)


def test_nonsense_search_says_no_results(page):
    search_for(page, "zzqqxx")
    expect(page.locator(".no-data")).to_contain_text('No restaurants match "zzqqxx"')
    expect(page.locator(".result-card")).to_have_count(0)
