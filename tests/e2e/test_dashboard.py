"""UC-USR-02: the dashboard page shows the Grafana dashboard in its frame, and
its longest range loads without errors
(docs/ref/1-use-cases.md, src/dsv-analytics/provisioning/dashboards/dinesafe.json)."""
import re

from playwright.sync_api import expect


def test_dashboard_loads_grafana_panels(page):
    page.goto("/dashboard")
    frame = page.frame_locator("iframe.dashboard-frame")
    # Grafana starts slowly on a fresh volume.
    expect(frame.get_by_text("Total Inspections")).to_be_visible(timeout=30_000)
    expect(frame.get_by_text("Conditional Pass %")).to_be_visible(timeout=30_000)


def test_fifteen_year_range_loads_the_top_panels(page):
    """The longest range reads most of the table, so these queries are the
    first to hit the database's 10s limit."""
    # conftest.py ignores Grafana's errors, so collect them here.
    failed = []

    def on_response(response):
        if "/analytics/api/ds/query" in response.url and response.status >= 400:
            failed.append(f"HTTP {response.status}: {response.url}")

    page.on("response", on_response)
    page.goto("/analytics/d/dinesafe/dinesafe-inspections?kiosk&from=now-15y&to=now")

    def panel(title):
        return page.get_by_test_id(f"data-testid Panel header {title}")

    total = panel("Total Inspections")
    expect(total).to_contain_text(re.compile("[1-9]"), timeout=30_000)
    # The text each stat shows, and the canvas each chart draws on, appear
    # only once the panel has its data.
    for title, content in [
        ("Inspection Results", panel("Inspection Results").get_by_text("Conditional Pass %")),
        ("Inspections Over Time", panel("Inspections Over Time").locator("canvas").first),
        ("Inspections by Day of Week", panel("Inspections by Day of Week").locator("canvas").first),
    ]:
        panel(title).scroll_into_view_if_needed(timeout=30_000)
        expect(content).to_be_visible(timeout=30_000)
        expect(panel(title).get_by_text("No data")).to_have_count(0)
    assert not failed, "\n".join(failed)
