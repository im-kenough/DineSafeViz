"""The results-page map: pin data, container, scripts, and the over-limit note."""
import json
import re
from unittest.mock import patch

import app as app_module
from db_fakes import search_conn, search_row
from style_css import STYLE_CSS, css_rule, css_rules, media_block

MAP_JS = STYLE_CSS.with_name("map.js")


def _pin_row(n=1, name="Starbucks", status="Pass", unit=None, lat=43.65, lng=-79.38):
    """One row as returned by the map query's RealDictCursor."""
    return search_row(n, name, status, unit=unit) | {"latitude": lat, "longitude": lng}


def _get(client, pins, total=None, rows=None, query_string=None):
    rows = [search_row(name="Starbucks")] if rows is None else rows
    conn = search_conn(rows, total=len(pins) if total is None else total, pins=pins)
    with patch("app.psycopg2.connect", return_value=conn):
        resp = client.get("/search", query_string=query_string or {"q": "starbucks"})
    assert resp.status_code == 200
    return resp.data.decode(), conn.cursor.return_value


def _map_data(html):
    m = re.search(r'<script type="application/json" id="map-data">(.*?)</script>', html, re.S)
    assert m, "no map-data block"
    return json.loads(m.group(1))


def test_map_pin_shape():
    with app_module.app.test_request_context():
        pin = app_module.map_pin(_pin_row(unit="Unit 2", status="Conditional Pass"))
    assert pin == {
        "lat": 43.65, "lng": -79.38,
        "name": "Starbucks", "addr": "123 Queen St W Unit 2",
        "status": "Conditional Pass", "cls": "status-conditional",
        "last": "October 3, 2026",
        "url": "/establishment/001Vo0000000000001",
    }


def test_map_pin_without_name_uses_dash():
    with app_module.app.test_request_context():
        assert app_module.map_pin(_pin_row(name=None))["name"] == "—"


def test_map_pin_survives_null_street_status_and_date():
    row = _pin_row(status=None) | {"street": None, "last_inspected": None}
    with app_module.app.test_request_context():
        pin = app_module.map_pin(row)
        assert app_module.map_pin(row | {"unit": "Unit 2"})["addr"] == "Unit 2"
    assert (pin["addr"], pin["status"], pin["cls"], pin["last"]) == ("", None, "", "—")


def test_map_js_guards_status_and_pads_popups_clear_of_zoom():
    js = MAP_JS.read_text()
    assert "(p.status || '').toUpperCase()" in js
    # Auto-pan leaves room for the 44px zoom buttons in the top-left corner.
    assert "autoPanPaddingTopLeft: [60, 10]" in js


def test_results_page_has_map_and_pins(client):
    html, _ = _get(client, [_pin_row(1), _pin_row(2, status="Closed")])
    assert 'class="map map-results"' in html
    assert 'aria-label="Map of 2 restaurants. The list below has the same results."' in html
    assert [p["cls"] for p in _map_data(html)] == ["status-pass", "status-closed"]
    assert "/static/vendor/leaflet/leaflet.js" in html
    assert "/static/vendor/leaflet/leaflet.css" in html
    assert "/static/map.js" in html
    # The map comes before the list.
    assert html.index('id="map"') < html.index('class="results"')


def test_map_container_starts_hidden(client):
    html, _ = _get(client, [_pin_row()])
    assert re.search(r'<div id="map"[^>]* hidden></div>', html)


def test_no_map_without_matches(client):
    html, _ = _get(client, [], total=0, rows=[])
    assert 'id="map"' not in html
    assert "leaflet" not in html


def test_no_map_without_query(client):
    with patch("app.psycopg2.connect") as connect:
        html = client.get("/search").data.decode()
    connect.assert_not_called()
    assert 'id="map"' not in html
    assert "leaflet" not in html


def test_no_map_when_no_match_has_coordinates(client):
    html, _ = _get(client, [], total=1)
    assert 'id="map"' not in html


def test_map_data_escapes_script_close(client):
    name = "</script><script>alert(1)</script> & 'Joe's'"
    html, _ = _get(client, [_pin_row(name=name)])
    assert "<script>alert(1)" not in html
    assert _map_data(html)[0]["name"] == name


def test_over_limit_note_uses_commas(client):
    pins = [_pin_row(n) for n in range(1, 4)]
    html, _ = _get(client, pins, total=2732)
    assert "Showing 3 of 2,732 on the map. Add a word to narrow it down." in html


def test_no_note_when_every_match_is_on_the_map(client):
    html, _ = _get(client, [_pin_row(1), _pin_row(2)], total=2)
    assert "on the map." not in html


def test_page_past_end_still_has_map(client):
    html, cur = _get_later_page(client, total=1, rows=[], page="99")
    assert 'id="map"' in html
    # count query only; the map query is skipped after page 1, the page query past the end.
    assert cur.execute.call_count == 1


def _get_later_page(client, total, rows, page="2", q="starbucks"):
    """GET /search?page=2+: the fake answers the count, then the page query (no map query)."""
    conn = search_conn(rows, total=total, page=int(page))
    with patch("app.psycopg2.connect", return_value=conn):
        resp = client.get("/search", query_string={"q": q, "page": page})
    assert resp.status_code == 200
    return resp.data.decode(), conn.cursor.return_value


def test_later_page_skips_map_query(client):
    _, cur = _get_later_page(client, total=80, rows=[search_row()])
    sqls = [c.args[0].as_string(None) for c in cur.execute.call_args_list]
    map_sql = app_module.search_map_query(["starbucks"])[0].as_string(None)
    assert len(sqls) == 2 and map_sql not in sqls


def test_search_establishments_runs_map_on_page_1():
    conn = search_conn([search_row()], total=80, pins=[_pin_row()])
    map_sql = app_module.search_map_query(["starbucks"])[0].as_string(None)
    with patch("app.psycopg2.connect", return_value=conn):
        _, _, pins = app_module._search_establishments(["starbucks"], 1)
        sqls = [c.args[0].as_string(None) for c in conn.cursor.return_value.execute.call_args_list]
        assert map_sql in sqls and len(pins) == 1


def test_search_establishments_skips_map_on_page_2():
    map_sql = app_module.search_map_query(["starbucks"])[0].as_string(None)
    conn = search_conn([search_row()], total=80, page=2)
    with patch("app.psycopg2.connect", return_value=conn):
        _, rows, pins = app_module._search_establishments(["starbucks"], 2)
        sqls = [c.args[0].as_string(None) for c in conn.cursor.return_value.execute.call_args_list]
    assert pins == [] and len(rows) == 1 and map_sql not in sqls


def test_page_1_map_has_pins_key(client):
    html, _ = _get(client, [_pin_row()], total=3, query_string={"q": "  starbucks "})
    assert re.search(r'<div id="map"[^>]* data-pins-key="starbucks"[^>]* hidden>', html)
    assert len(_map_data(html)) == 1
    assert "Showing 1 of 3 on the map." in html


def test_later_page_has_empty_hidden_map_with_key(client):
    html, _ = _get_later_page(client, total=80, rows=[search_row()])
    assert "/static/map.js" in html and "leaflet.css" in html
    assert re.search(r'<div id="map"[^>]* data-pins-key="starbucks"[^>]* hidden>', html)
    assert _map_data(html) == []
    assert "map-note" not in html
    assert 'aria-label="Map of the search results. The list below has the same results."' in html


def test_map_js_keeps_pins_in_session_storage():
    js = MAP_JS.read_text()
    assert "sessionStorage" in js
    assert "data-pins-key" in js


def test_map_query_params(client):
    _, cur = _get(client, [_pin_row()])
    _, (pins_sql, pin_params), _ = (c.args for c in cur.execute.call_args_list)
    assert "starbucks" not in pins_sql.as_string(None)
    assert pin_params == ["%starbucks%", "%starbucks%", "starbucks%", app_module.SEARCH_MAP_LIMIT]
    assert app_module.SEARCH_MAP_LIMIT == 1000


def _css_bodies(selector, css=None):
    """The bodies of every rule in css (default: style.css) whose selector list includes selector."""
    return " ".join(body for selectors, body in css_rules(css) if selector in selectors)


# leaflet.css loads after style.css, so these selectors need the extra
# .leaflet-container class to outrank Leaflet's own 26-30px controls.
def test_map_zoom_buttons_are_tap_sized():
    body = _css_bodies(".map.leaflet-container .leaflet-control-zoom a")
    for decl in ("width: 44px", "height: 44px", "line-height: 44px"):
        assert decl in body


def test_map_popup_close_is_tap_sized_and_clear_of_the_card():
    body = _css_bodies(".map.leaflet-container a.leaflet-popup-close-button")
    for decl in ("width: 44px", "height: 44px", "line-height: 44px"):
        assert decl in body
    # The card sits left of the close button, not under it.
    assert "padding-right: 44px" in _css_bodies(".map .leaflet-popup-content-wrapper")


def test_phone_popup_fits_beside_the_zoom_buttons():
    # At 320px the map is 294px inside; the popup gets 60px left pan padding,
    # so the close button moves above the card and the card is capped.
    phone = media_block("(max-width: 600px)")
    assert "padding: 44px 1px 1px" in _css_bodies(".map .leaflet-popup-content-wrapper", phone)
    assert "max-width: calc(100vw - 100px)" in _css_bodies(".map .leaflet-popup-content", phone)


def test_map_isolates_leaflet_z_indexes():
    """Leaflet panes (z-index 400-1000) stay inside the map, so the
    Inspections dropdown menu opens on top of it."""
    assert "isolation: isolate" in css_rule(".map")


def test_dropdown_menu_keeps_z_index():
    m = re.search(r"z-index:\s*(\d+)", css_rule(".dropdown-menu"))
    assert m and int(m.group(1)) >= 1
