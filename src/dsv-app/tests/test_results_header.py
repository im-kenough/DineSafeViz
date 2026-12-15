"""Search content sits in a .results-section set off from the nav by a divider,
and the establishment heading splits address and inspections summary (#357)."""
import re
from datetime import date

import pytest

import app as app_module
from db_fakes import EST_ID, get_html, inspection_row, rows_conn, search_conn, search_row


@pytest.mark.parametrize("q, rows, total", [
    ("", [], None),
    ("ab c", [], None),
    ("zzzz", [], None),
    ("pizza", [search_row(1), search_row(2)], None),
    ("pizza", [search_row(n) for n in range(app_module.SEARCH_LIMIT)], 157),
], ids=["empty", "short-words", "no-matches", "results", "more-than-limit"])
def test_search_content_inside_results_section(client, q, rows, total):
    html = get_html(client, f"/search?q={q}", search_conn(rows, total))
    assert html.count('<section class="results-section">') == 1
    start = html.index('<section class="results-section">')
    end = html.index("</section>", start)
    assert start < html.index('<h2 class="page-heading">') < end
    for tag in ('<p class="no-data">', '<ul class="results">', '<nav class="pager"'):
        if tag in html:
            assert start < html.index(tag) < end


def test_establishment_heading_splits_address_and_summary(client):
    rows = [inspection_row(date(2019, 3, 4)), inspection_row(date(2026, 10, 3))]
    html = get_html(client, f"/establishment/{EST_ID}", rows_conn(rows))
    spans = ('<span class="heading-address">65 Front St W Unit-442, Toronto, ON</span>'
             '<span class="heading-dates">2 inspections, March 4, 2019 to October 3, 2026</span>')
    assert spans in html
    heading = re.search(r'<h2 class="page-heading">(.*?)</h2>', html, flags=re.S).group(1)
    assert spans in heading
    assert " · " not in heading


def test_establishment_heading_one_inspection(client):
    html = get_html(client, f"/establishment/{EST_ID}", rows_conn([inspection_row(date(2026, 10, 3))]))
    assert '<span class="heading-dates">1 inspection, October 3, 2026</span>' in html
