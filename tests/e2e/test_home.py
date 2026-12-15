"""The home page and the info page: the dataset stats load, and the home
page's cards and the top bar's links open the right pages
(src/dsv-app/templates/home.html, base.html, info.html)."""
import re

import pytest
from playwright.sync_api import expect


def test_home_shows_dataset_stats(page):
    page.goto("/")
    # Real data, so check the shape ("123,456 inspections over 9 years"), not the numbers.
    expect(page.locator(".hero-stats")).to_have_text(re.compile(r"^[\d,]+ inspections over \d+ years$"))


@pytest.mark.parametrize("card, path", [("Dashboard", "/dashboard"), ("Inspections", "/inspections")])
def test_home_card_opens_its_page(page, card, path):
    page.goto("/")
    page.locator(".nav-card", has_text=card).click()
    expect(page).to_have_url(re.compile(f"{path}$"))


def test_info_link_opens_info_page_with_stats(page):
    page.goto("/")
    page.locator("nav.tabs").get_by_role("link", name="Info").click()
    expect(page).to_have_url(re.compile(r"/info$"))
    expect(page.locator(".page-heading")).to_have_text("DineSafeViz Info")
    expect(page.locator(".info-content")).to_contain_text(re.compile(r"[\d,]+ inspections"))
