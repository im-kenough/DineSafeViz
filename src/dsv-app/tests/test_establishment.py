from datetime import date
from unittest.mock import patch
from urllib.parse import quote

import pytest

import app as app_module
from db_fakes import EST_ID, HISTORICAL_EST_ID, inspection_row, rows_conn


# A real old-style ID (HASHTAG INDIA RESTAURANT), used where no rows come back.
OLD_EST_ID = "10752656"


def _get(client, url, rows=()):
    with patch("app.psycopg2.connect", return_value=rows_conn(list(rows))) as connect:
        resp = client.get(url)
    return resp, connect


def test_build_history_groups_by_date_newest_first():
    rows = [
        inspection_row(date(2024, 3, 1), details="Minor thing", severity="M - Minor"),
        inspection_row(date(2026, 10, 3)),
        inspection_row(date(2024, 3, 1), details="Crucial thing", severity="C - Crucial"),
    ]
    days = app_module.build_history(rows)
    assert [d for d, _ in days] == [date(2026, 10, 3), date(2024, 3, 1)]
    assert [len(ests) for _, ests in days] == [1, 1]
    assert [i["infraction_details"] for i in days[1][1][0]["infractions"]] == ["Crucial thing", "Minor thing"]


def test_establishment_page_lists_every_inspection_newest_first(client):
    # Real rows for ALI'S WRAPS: closed on 2026-03-17, passed the next day.
    shop = {"name": "ALI'S WRAPS", "street": "40 St George St", "unit": None, "postal_code": "M5S 2E4"}
    rows = [
        inspection_row(date(2026, 3, 17), status="Closed", severity="C - Crucial", **shop,
                       details="Hot-holding potentially hazardous foods at internal temperature below 60°C - Sec. 30(a)"),
        inspection_row(date(2026, 3, 18), **shop),
    ]
    resp, _ = _get(client, f"/establishment/{EST_ID}", rows)
    html = resp.data.decode()
    assert resp.status_code == 200
    # Heading and title come from the newest row. The apostrophe is escaped.
    assert "<title>DineSafeViz - ALI&#39;S WRAPS</title>" in html
    assert "40 St George St, Toronto, ON" in html
    assert "2 inspections, March 17, 2026 to March 18, 2026" in html
    assert html.index("Wednesday, March 18, 2026") < html.index("Tuesday, March 17, 2026")
    assert "status-closed" in html
    assert "Hot-holding potentially hazardous foods" in html


def test_establishment_page_with_numeric_historical_id(client):
    # Historical rows have numeric IDs and no postal code; this is a real 2010 row.
    row = inspection_row(date(2010, 4, 12), establishment_id=HISTORICAL_EST_ID, name="1-SATELLITE KITCHEN",
                         street="1 BLUE JAYS WAY", unit=None, postal_code=None,
                         establishment_address="1 BLUE JAYS WAY", establishment_type="Food Take Out",
                         action="Notice to Comply", severity="C - Crucial",
                         details="Operator fail to ensure food is not contaminated/adulterated")
    resp, _ = _get(client, f"/establishment/{HISTORICAL_EST_ID}", [row])
    html = resp.data.decode()
    assert resp.status_code == 200
    assert "1 BLUE JAYS WAY, Toronto, ON" in html
    assert "1 inspection, April 12, 2010" in html
    assert "Action: Notice to Comply" in html


def test_establishment_page_with_one_inspection(client):
    resp, _ = _get(client, f"/establishment/{EST_ID}", [inspection_row(date(2026, 10, 3))])
    assert "1 inspection, October 3, 2026" in resp.data.decode()


def test_establishment_page_without_address_has_no_stray_comma(client):
    row = inspection_row(date(2026, 10, 3), street=None, unit=None, establishment_address=None)
    resp, _ = _get(client, f"/establishment/{EST_ID}", [row])
    html = resp.data.decode()
    assert resp.status_code == 200
    assert "heading-address" not in html
    assert ", Toronto, ON" not in html


# A row with no inspection_date can't be placed in the history. The pipeline
# keeps such rows, so the page must skip them, not crash.
def test_undated_rows_are_left_out_of_the_history(client):
    rows = [inspection_row(date(2026, 10, 3)), inspection_row(None, status="Closed")]
    resp, _ = _get(client, f"/establishment/{EST_ID}", rows)
    assert resp.status_code == 200
    assert "1 inspection, October 3, 2026" in resp.data.decode()


def test_only_undated_rows_is_404(client):
    resp, _ = _get(client, f"/establishment/{EST_ID}", [inspection_row(None)])
    assert resp.status_code == 404


def test_unknown_id_is_404(client):
    resp, connect = _get(client, f"/establishment/{OLD_EST_ID}", [])
    assert resp.status_code == 404
    connect.assert_called_once()


@pytest.mark.parametrize("bad_id", ["abc-def", "a" * 33, "12%2034", "abc.def"])
def test_malformed_id_is_404_without_db(client, bad_id):
    resp, connect = _get(client, f"/establishment/{bad_id}")
    assert resp.status_code == 404
    connect.assert_not_called()


def test_inspection_cards_link_to_establishment_page(client):
    row = inspection_row(date(2024, 2, 14))
    resp, _ = _get(client, "/inspections/month?year=2024&m=2", [row])
    assert f'<a class="est-link" href="/establishment/{EST_ID}">#DESI</a>' in resp.data.decode()


def test_card_without_establishment_id_shows_plain_name(client):
    # The loader stores an empty Establishment ID as NULL, and url_for can't build
    # a link without one, so the name renders unlinked instead of a 500.
    row = inspection_row(date(2024, 2, 14)) | {"establishment_id": None}
    resp, _ = _get(client, "/inspections/month?year=2024&m=2", [row])
    html = resp.data.decode()
    assert resp.status_code == 200
    assert "<strong>#DESI</strong>" in html
    assert "est-link" not in html


# ── back to search results link ──────────────────────────────────────────


def _html(client, query):
    resp, _ = _get(client, f"/establishment/{EST_ID}?{query}", [inspection_row(date(2026, 10, 3))])
    assert resp.status_code == 200
    return resp.data.decode()


def test_back_link_returns_to_same_query_and_page(client):
    html = _html(client, "q=pizza&page=2")
    assert '<a class="nav-btn back-link" href="/search?q=pizza&amp;page=2">' in html
    assert "Back to results" in html


@pytest.mark.parametrize("query", ["", "q=", "q=%20%01%20"])
def test_no_back_link_without_query(client, query):
    assert "back-link" not in _html(client, query)


@pytest.mark.parametrize("page", ["abc", "-1"])
def test_back_link_bad_page_falls_back_to_page_1(client, page):
    assert 'href="/search?q=pizza&amp;page=1"' in _html(client, f"q=pizza&page={page}")


@pytest.mark.parametrize("q", ['"><script>', "https://evil.example"])
def test_back_link_keeps_hostile_query_inside_search_url(client, q):
    html = _html(client, f"q={quote(q)}")
    href = html.split('class="nav-btn back-link" href="', 1)[1].split('"', 1)[0]
    assert href.startswith("/search?q=")
    assert "<" not in href and '"' not in href
    assert "<script>" not in html


def test_back_link_cuts_long_query(client):
    html = _html(client, "q=" + "a" * (app_module.SEARCH_MAX_LEN + 50))
    assert f'href="/search?q={"a" * app_module.SEARCH_MAX_LEN}&amp;page=1"' in html
