"""Shared setup for the browser tests, run by scripts/e2e.sh and
infra/scripts/iac-e2e.sh: the site's address, a blank stand-in for map
tiles and Cloudflare's analytics beacon, and a check that fails a test on console errors (CSP violations
included), page errors or broken page assets. On a failure it saves the
console log and page HTML to $DSV_E2E_ARTIFACTS, next to the screenshots."""
import base64
import os
from pathlib import Path

import pytest

BASE_URL = os.environ["DSV_E2E_URL"]
# Both scripts set this to the dir they pass to pytest's --output.
ARTIFACTS = Path(os.environ.get("DSV_E2E_ARTIFACTS", Path(__file__).parent / ".artifacts"))

# A 1x1 PNG served instead of OpenStreetMap tiles, so the tests don't load
# OSM's servers (their usage policy) or need the internet.
BLANK_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)

# Grafana (/analytics/) is a separate app with its own console noise and
# API calls; test_dashboard.py checks it renders instead.
GRAFANA = "/analytics/"

# Cloudflare injects its Web Analytics beacon from here on stg and prod.
CF_BEACON = "https://static.cloudflareinsights.com"

FAILED = pytest.StashKey[bool]()


# ---- Failure detection -------------------------------------------------------

@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    """Remember a failed test, so page_problems saves its files."""
    report = yield
    if report.failed:
        item.stash[FAILED] = True
    return report


# ---- Fixtures ----------------------------------------------------------------

@pytest.fixture(scope="session")
def base_url():
    """pytest-playwright's base URL: page.goto("/search") opens BASE_URL/search."""
    return BASE_URL


@pytest.fixture(autouse=True)
def page_problems(page, request):
    """Records what goes wrong on this site's pages during a test, and fails
    the test if anything did."""
    problems, console = [], []

    def on_console(msg):
        console.append(f"{msg.type}: {msg.text}")
        if msg.type != "error" or GRAFANA in msg.location.get("url", ""):
            return
        # The beacon is blocked below, so its load errors are expected. A CSP
        # block of it is still a problem: on stg and prod real visitors load it.
        if CF_BEACON in msg.text + msg.location.get("url", "") and "Content Security Policy" not in msg.text:
            return
        problems.append(f"console error: {msg.text}")

    def on_response(response):
        if response.url.startswith(BASE_URL) and GRAFANA not in response.url and response.status >= 400:
            problems.append(f"HTTP {response.status}: {response.url}")

    page.route("https://tile.openstreetmap.org/**",
               lambda route: route.fulfill(status=200, content_type="image/png", body=BLANK_PNG))
    # Cloudflare Web Analytics (stg and prod only): block the beacon and its
    # reports, so test runs don't count as visits. (A stand-in script fails
    # the integrity check Cloudflare adds to the tag.)
    page.route(f"{CF_BEACON}/**", lambda route: route.abort())
    page.route("**/cdn-cgi/rum*", lambda route: route.abort())
    page.on("console", on_console)
    page.on("pageerror", lambda error: problems.append(f"page error: {error}"))
    page.on("response", on_response)

    yield problems

    if problems or request.node.stash.get(FAILED, False):
        out = ARTIFACTS / request.node.name
        out.mkdir(parents=True, exist_ok=True)
        (out / "console.txt").write_text("\n".join(console) + "\n")
        (out / "problems.txt").write_text("\n".join(problems) + "\n")
        (out / "page.html").write_text(page.content())
    assert not problems, "\n".join(problems)
