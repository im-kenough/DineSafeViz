"""Static files are cached for a year under their own ?v= only, and their URLs
change when the file does."""
import os
import re
from pathlib import Path

import pytest

import app as app_module

STYLE_CSS = Path(app_module.app.static_folder) / "style.css"
CURRENT_VERSION = f"{int(os.stat(STYLE_CSS).st_mtime):x}"
OTHER_VERSION = "1"


def test_current_version_is_cached_for_a_year(client):
    url = f"/static/style.css?v={CURRENT_VERSION}"
    first = client.get(url)
    recheck = client.get(url, headers={"If-None-Match": first.headers["ETag"]})
    assert (first.status_code, recheck.status_code) == (200, 304)
    for resp in (first, recheck):
        assert resp.cache_control.max_age == 365 * 24 * 3600
        assert not resp.cache_control.no_cache
        resp.close()


# Or a visitor could ask for the next release's URL early, and Cloudflare would
# keep today's file (or an error) under it.
@pytest.mark.parametrize("url, headers, status", [
    (f"/static/style.css?v={OTHER_VERSION}", {}, 200),
    ("/static/style.css", {}, 200),
    (f"/static/style.css?v={CURRENT_VERSION}", {"If-Match": '"other"'}, 412),
    (f"/static/missing.css?v={CURRENT_VERSION}", {}, 404),
])
def test_other_static_answers_are_not_cached(client, url, headers, status):
    resp = client.get(url, headers=headers)
    assert resp.status_code == status
    assert resp.cache_control.max_age is None
    resp.close()


def test_wrong_version_recheck_is_not_cached(client):
    etag = client.get("/static/style.css").headers["ETag"]
    resp = client.get(f"/static/style.css?v={OTHER_VERSION}", headers={"If-None-Match": etag})
    assert resp.status_code == 304
    assert resp.cache_control.max_age is None


def test_static_urls_carry_the_files_mtime(client):
    html = client.get("/").data.decode()
    assert f'href="/static/style.css?v={CURRENT_VERSION}"' in html
    # Every static URL on the page is versioned, not just the stylesheet.
    urls = re.findall(r'(?:href|src)="(/static/[^"]*)"', html)
    assert urls and all("?v=" in url for url in urls)
