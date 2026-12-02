"""UC-USR-02: the dashboard page shows the Grafana dashboard in its frame
(docs/ref/1-use-cases.md, src/dsv-analytics/provisioning/dashboards/dinesafe.json)."""
from playwright.sync_api import expect


def test_dashboard_loads_grafana_panels(page):
    page.goto("/dashboard")
    frame = page.frame_locator("iframe.dashboard-frame")
    # Grafana starts slowly on a fresh volume.
    expect(frame.get_by_text("Total Inspections")).to_be_visible(timeout=30_000)
    expect(frame.get_by_text("Conditional Pass %")).to_be_visible(timeout=30_000)
