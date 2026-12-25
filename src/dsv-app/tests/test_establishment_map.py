"""The restaurant page's one-pin map."""
import json
import re
from datetime import date

import pytest

import app as app_module
from db_fakes import EST_ID, get_html, inspection_row, rows_conn
from style_css import STYLE_CSS

MAP_JS = STYLE_CSS.with_name("map.js")


# #DESI's coordinates in the recent feed.
DESI_LAT, DESI_LNG = 43.645275, -79.380486


def _located(day, lat=DESI_LAT, lng=DESI_LNG, **kwargs):
    return inspection_row(day, latitude=lat, longitude=lng, **kwargs)


def test_establishment_pin_uses_newest_located_row():
    rows = [
        # Older rows can carry other coordinates (1-SATELLITE KITCHEN's, from the 2010 feed).
        _located(date(2024, 3, 1), lat=43.64168, lng=-79.39012),
        _located(date(2026, 10, 3), lat=None, lng=None),
        _located(date(2025, 4, 8)),
    ]
    with app_module.app.test_request_context():
        pin = app_module.establishment_pin(rows)
    assert (pin["lat"], pin["lng"]) == (DESI_LAT, DESI_LNG)
    assert pin["url"] == f"/establishment/{EST_ID}"


def test_establishment_pin_none_without_coordinates():
    with app_module.app.test_request_context():
        assert app_module.establishment_pin([_located(date(2026, 10, 3), lat=None, lng=None)]) is None


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_establishment_pin_skips_coordinates_that_are_no_position(bad):
    rows = [_located(date(2026, 10, 3), lat=bad), _located(date(2026, 10, 2), lng=bad), _located(date(2025, 4, 8))]
    with app_module.app.test_request_context():
        pin = app_module.establishment_pin(rows)
    assert (pin["lat"], pin["lng"]) == (DESI_LAT, DESI_LNG)


def test_page_has_single_map_between_heading_and_history(client):
    html = get_html(client, f"/establishment/{EST_ID}", rows_conn([_located(date(2026, 10, 3))]))
    assert 'class="map map-single"' in html
    assert re.search(r'<div id="map"[^>]* data-single hidden></div>', html)
    assert 'aria-label="Map of #DESI"' in html
    pins = json.loads(re.search(r'id="map-data">(.*?)</script>', html, re.S).group(1))
    assert len(pins) == 1
    assert "/static/vendor/leaflet/leaflet.js" in html
    assert html.index("</h2>") < html.index('id="map"') < html.index("Saturday, October 3, 2026")


def test_page_without_coordinates_has_no_map(client):
    html = get_html(client, f"/establishment/{EST_ID}", rows_conn([_located(date(2026, 10, 3), lat=None, lng=None)]))
    assert 'id="map"' not in html
    assert "leaflet" not in html
    assert "#DESI" in html


def test_nameless_restaurant_label(client):
    html = get_html(client, f"/establishment/{EST_ID}", rows_conn([_located(date(2026, 10, 3), name=None)]))
    assert 'aria-label="Map of this restaurant"' in html


def test_map_js_binds_popup_on_single_pin_too():
    js = MAP_JS.read_text()
    assert "if (!single) marker.bindPopup" not in js
    assert re.search(r"marker\.bindPopup\(.*autoPanPaddingTopLeft: \[60, 10\]", js)

