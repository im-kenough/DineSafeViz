"""The app's map query against the real Postgres image, migrated."""
import pytest

from db_helpers import app_query, replace_inspections
import app as app_module
from loader import split_address

# (establishment_id, name, address, status, date, latitude, longitude). Real
# DineSafe rows: recent coordinates have 8 decimals, older ones 5 or 6.
# PIZZA_PIZZA moved: its newest coordinates win. DOMINOS' newest row has no
# coordinates, so its pin uses the older row's, but its status and date are
# the newest row's. REGINOS never has coordinates, so it gets no pin.
# SUSHI_POKE's newest rows hold values that Postgres can store but no map can
# show, so its pin uses the oldest row's.
PIZZA_PIZZA = "001Vo000013QCELIA4"
DOMINOS = "001Vo000013QltRIAS"
SUSHI_POKE = "001Vo000013Q25TIAS"
REGINOS = "001Vo000013QlfKIAS"
ROWS = [
    (PIZZA_PIZZA, "PIZZA PIZZA", "1641 Bayview Ave None M4G 3C1", "Pass", "2026-10-03", 43.70710189, -79.37541692),
    (PIZZA_PIZZA, "PIZZA PIZZA", "1641 Bayview Ave None M4G 3C1", "Conditional Pass", "2025-04-08", 43.64407, -79.37843),
    (DOMINOS, "DOMINO'S PIZZA", "1313 King St W None M6K 1G9", "Closed", "2026-01-05", 43.638042, -79.43178),
    (DOMINOS, "DOMINO'S PIZZA", "1313 King St W None M6K 1G9", "Pass", "2026-06-01", None, None),
    (SUSHI_POKE, "SUSHI POKE", "1405 Queen St W None M6K 1M3", "Pass", "2026-09-01", 43.6406, -79.43658),
    (SUSHI_POKE, "SUSHI POKE", "1405 Queen St W None M6K 1M3", "Pass", "2026-09-02", float("nan"), -79.43658),
    (SUSHI_POKE, "SUSHI POKE", "1405 Queen St W None M6K 1M3", "Pass", "2026-09-03", 43.6406, float("-inf")),
    (REGINOS, "REGINO'S PIZZA", "1300 Finch Ave W None M3J 3K2", "Pass", "2026-02-02", None, None),
]


@pytest.fixture(scope="module")
def map_db(ready_db):
    replace_inspections(
        ready_db,
        ("establishment_id", "establishment_name", "establishment_address", "street",
         "establishment_status", "inspection_date", "latitude", "longitude"),
        [(eid, n, a, split_address(a)[0], s, d, lat, lng) for eid, n, a, s, d, lat, lng in ROWS],
    )
    return ready_db


def pins(name, terms):
    return app_query(name, app_module.search_map_query(terms))


def test_pins_follow_list_order_and_skip_unlocated(map_db):
    listed = [r["establishment_id"] for r in app_query(map_db, app_module.search_query(["pizza"]))]
    pinned = [r["establishment_id"] for r in pins(map_db, ["pizza"])]
    assert listed == [PIZZA_PIZZA, DOMINOS, REGINOS]
    assert pinned == [PIZZA_PIZZA, DOMINOS]


def test_pin_uses_newest_located_row(map_db):
    by_id = {r["establishment_id"]: r for r in pins(map_db, ["pizza"])}
    assert (by_id[PIZZA_PIZZA]["latitude"], by_id[PIZZA_PIZZA]["longitude"]) == (43.70710189, -79.37541692)
    assert (by_id[DOMINOS]["latitude"], by_id[DOMINOS]["longitude"]) == (43.638042, -79.43178)
    assert by_id[DOMINOS]["establishment_status"] == "Pass"
    assert str(by_id[DOMINOS]["last_inspected"]) == "2026-06-01"


def test_pin_skips_coordinates_that_are_no_position(map_db):
    [pin] = pins(map_db, ["sushi"])
    assert (pin["latitude"], pin["longitude"]) == (43.6406, -79.43658)


def test_pins_respect_the_limit(map_db, monkeypatch):
    monkeypatch.setattr(app_module, "SEARCH_MAP_LIMIT", 1)
    assert [r["establishment_id"] for r in pins(map_db, ["pizza"])] == [PIZZA_PIZZA]


def test_every_word_must_match(map_db):
    assert [r["establishment_id"] for r in pins(map_db, ["pizza", "king"])] == [DOMINOS]


def test_map_sql_has_no_user_input():
    query, params = app_module.search_map_query(["pizza'; drop"])
    assert "pizza" not in query.as_string(None)
    assert params[-1] == app_module.SEARCH_MAP_LIMIT
