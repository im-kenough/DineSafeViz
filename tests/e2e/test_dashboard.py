"""Browser test for the dashboard page: the Grafana frame loads (no panel data checks)."""
from playwright.sync_api import expect


def test_dashboard_shows_grafana_frame(page):
    with page.expect_response(lambda r: "/analytics/" in r.url and r.request.resource_type == "document") as frame_load:
        page.goto("/dashboard")
    assert frame_load.value.status < 400
    expect(page.locator("h2.page-heading")).to_have_text("DineSafe Dashboard")
    expect(page.locator("iframe.dashboard-frame")).to_be_visible()
    expect(page.frame_locator("iframe.dashboard-frame").locator("body")).not_to_be_empty()
