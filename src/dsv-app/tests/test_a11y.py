"""Shared a11y fixes from base.html and style.css (issue #361): muted text
contrast, a <main> landmark on every page, 44px top nav buttons."""
import re
from unittest.mock import patch

import pytest

from db_fakes import rows_conn, search_conn
from style_css import css_decls, css_rule


def _luminance(hex_colour):
    """WCAG relative luminance of a colour like "#83899d"."""
    channels = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast_ratio(foreground, background):
    """WCAG contrast ratio between two hex colours (1 to 21)."""
    lighter, darker = sorted((_luminance(foreground), _luminance(background)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


@pytest.mark.parametrize("background", ["--bg", "--surface", "--surface-2"])
def test_text_muted_meets_contrast(background):
    root = css_rule(":root")
    muted = re.search(r"--text-muted:\s*(#[0-9a-fA-F]{6});", root).group(1)
    bg = re.search(rf"{background}:\s*(#[0-9a-fA-F]{{6}});", root).group(1)
    # WCAG AA for normal text.
    assert _contrast_ratio(muted, bg) >= 4.5


# (url, fake DB connection or None, text that must sit inside <main>)
_PAGES = [
    ("/", None, "Find restaurants that pass inspection"),
    ("/info", None, "Types of infractions"),
    ("/dashboard", None, "<iframe"),
    ("/inspections?year=2024&q=1", rows_conn([]), 'class="page-heading"'),
    ("/search?q=pizza", search_conn([]), 'Results for "pizza"'),
    ("/no-such-page", None, "Page not found"),
]


@pytest.mark.parametrize("url,db,content", _PAGES)
def test_page_has_one_main_landmark_around_content(client, url, db, content):
    with patch("app.psycopg2.connect", return_value=db or rows_conn([])):
        html = client.get(url).data.decode()
    assert html.count("<main") == 1
    assert html.count("</main>") == 1
    nav_end = html.index("</nav>")
    main_start = html.index("<main")
    main_end = html.index("</main>")
    assert nav_end < main_start < main_end < html.index("<footer")
    assert content in html[main_start:main_end]


def test_top_nav_buttons_are_44px_tap_targets():
    body = css_rule(".tabs > a")
    assert body is not None
    assert body == css_rule(".dropdown > summary")
    decls = css_decls(body)
    assert decls["min-height"] == "44px"
    assert decls["box-sizing"] == "border-box"
    assert decls["display"] in ("flex", "inline-flex")
    assert decls["align-items"] == "center"
