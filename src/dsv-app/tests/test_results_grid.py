"""Search results sit in a 3/2/1 column grid of stacked cards, CSS only (#363)."""
import pytest

import app as app_module
from db_fakes import get_html, search_conn, search_row


def _search(client, q="pizza", page=None, total=157, rows=()):
    query_string = {"q": q} if page is None else {"q": q, "page": page}
    return get_html(client, "/search", search_conn(list(rows), total), query_string)


def test_full_page_renders_one_list_with_pager_outside(client):
    html = _search(client, rows=[search_row(n, name=f"Pizza {n}") for n in range(app_module.SEARCH_LIMIT)], total=157)
    assert app_module.SEARCH_LIMIT == 50
    assert html.count('<ul class="results">') == 1
    start = html.index('<ul class="results">')
    end = html.index("</ul>", start)
    inside = html[start:end]
    assert inside.count("<li>") == 50
    assert '<nav class="pager"' not in inside
    assert 'class="no-data"' not in inside
    assert html.index('<nav class="pager"') > end


@pytest.mark.parametrize("q, page, total", [
    ("", None, 0),
    ("ab", None, 0),
    ("zzzz", None, 0),
    ("pizza", 9, 157),
])
def test_no_data_messages_sit_outside_results_list(client, q, page, total):
    html = _search(client, q=q, page=page, total=total)
    assert 'class="no-data"' in html
    assert '<ul class="results">' not in html
