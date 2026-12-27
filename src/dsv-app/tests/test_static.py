"""Static files are cached for a year, and their URLs change when the file does."""
import os
import re
from pathlib import Path

import app as app_module

STYLE_CSS = Path(app_module.app.static_folder) / "style.css"


def test_static_files_are_cached_for_a_year(client):
    resp = client.get("/static/style.css")
    assert resp.cache_control.max_age == 365 * 24 * 3600
    assert not resp.cache_control.no_cache
    resp.close()


def test_static_urls_carry_the_files_mtime(client):
    html = client.get("/").data.decode()
    assert f'href="/static/style.css?v={int(os.stat(STYLE_CSS).st_mtime)}"' in html
    # Every static URL on the page is versioned, not just the stylesheet.
    urls = re.findall(r'(?:href|src)="(/static/[^"]*)"', html)
    assert urls and all("?v=" in url for url in urls)
