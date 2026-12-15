"""Search bar border and clearer home page buttons (#362): a visible input
border, a filled hero Search button, Explore cards that look clickable."""
import re
from pathlib import Path
from unittest.mock import patch

import pytest

from db_fakes import search_conn

_APP = Path(__file__).resolve().parent.parent


def _home_explore(client):
    html = client.get("/").data.decode()
    section = html[html.index('<section class="day-box explore"'):]
    return section[:section.index("</section>")]


def test_search_macro_button_stays_nav_btn():
    macro = (_APP / "templates" / "_search.html").read_text()
    assert '<button type="submit" class="nav-btn">Search</button>' in macro


def test_explore_cards_have_call_to_action(client):
    explore = _home_explore(client)
    cards = re.findall(r'<a href="([^"]+)" class="day-box nav-card">(.*?)</a>', explore, flags=re.S)
    assert [href for href, _ in cards] == ["/dashboard", "/inspections"]
    assert '<span class="nav-cta">View inspections <span aria-hidden="true">→</span></span>' in cards[1][1]
    assert '<span class="nav-cta">Open dashboard <span aria-hidden="true">→</span></span>' in cards[0][1]


@pytest.mark.parametrize("url", ["/info", "/search?q=pizza", "/no-such-page"])
def test_nav_search_button_stays_outline(client, url):
    with patch("app.psycopg2.connect", return_value=search_conn([])):
        html = client.get(url).data.decode()
    form = html[html.index('<form class="search-form nav-search"'):]
    form = form[:form.index("</form>")]
    assert '<button type="submit" class="nav-btn">Search</button>' in form
