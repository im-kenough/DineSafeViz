"""The app's search SQL against the real Postgres image, migrated."""
from datetime import date, timedelta

import pytest

from db_helpers import app_query, replace_inspections
import app as app_module

# (establishment_id, name, type, address/street, unit, status, date). A1 has
# two rows on 2026-10-03 (two infractions, one inspection). H1 is the same
# place under its pre-2023 numeric ID.
ROWS = [
    ("A1", "Pizza Pizza", None, "123 Queen St W", None, "Pass", "2026-10-03"),
    ("A1", "Pizza Pizza", None, "123 Queen St W", None, "Pass", "2026-10-03"),
    ("A1", "Pizza Pizza", None, "123 Queen St W", None, "Conditional Pass", "2025-04-08"),
    ("1001", "Pizza Pizza", "Restaurant", "123 Queen St W", None, "Pass", "2019-03-04"),
    ("B1", "Queen Pizza Bar", "Restaurant", "9 King St E", "Unit 2", "Closed", "2026-01-05"),
    ("C1", "Sushi Place", "Restaurant", "55 Queen St W", None, "Pass", "2026-09-01"),
    ("D1", "100% Burgers", "Restaurant", "1 Bay St", None, "Pass", "2026-02-02"),
    ("E1", "1000 Burgers", "Restaurant", "2 Bay St", None, "Pass", "2026-02-03"),
    # A nameless latest row must not outrank a real prefix match.
    ("Q1", "Quux Cafe", "Restaurant", "3 Bay St", None, "Pass", "2025-01-01"),
    ("Q2", None, "Restaurant", "1 Quux St", None, "Pass", "2026-01-01"),
    # One establishment that matches on the address only, newer than all of Z.
    ("Y1", "Big Zorbo", "Restaurant", "4 Bay St", None, "Pass", "2026-09-01"),
    # Rows with no inspection_date (the pipeline keeps them). N1 also has a
    # dated row; N2 has none.
    ("N1", "Nova Grill", "Restaurant", "7 Elm St", None, "Pass", "2026-05-05"),
    ("N1", "Nova Grill", "Restaurant", "7 Elm St", None, "Closed", None),
    ("N2", "Nova Bakery", "Restaurant", "8 Elm St", None, "Pass", None),
]

# More prefix matches than a page holds: Z01-Z50 fill page 1, Z51-Z55 and Y1
# make page 2.
# Z01 is the most recently inspected, Z55 the least. Each has an older
# inspection too, so the totals come from rows outside the page's latest row.
ZORBO = 55
for _n in range(1, ZORBO + 1):
    _last = str(date(2026, 8, 1) - timedelta(days=_n))
    ROWS += [
        (f"Z{_n:02d}", f"Zorbo {_n}", "Restaurant", "5 Bay St", None, "Pass", _last),
        (f"Z{_n:02d}", f"Zorbo {_n}", "Restaurant", "5 Bay St", None, "Pass", "2020-01-01"),
    ]


@pytest.fixture(scope="module")
def search_db(ready_db):
    replace_inspections(
        ready_db,
        ("establishment_id", "establishment_name", "establishment_type", "establishment_address",
         "street", "unit", "establishment_status", "inspection_date"),
        [(eid, n, t, a, a, u, s, d) for eid, n, t, a, u, s, d in ROWS],
    )
    return ready_db


def search(name, terms, page=1):
    """Run the app's search page query. Returns the result dicts."""
    return app_query(name, app_module.search_query(terms, page))


def count(name, terms):
    """Run the app's search count query. Returns the total."""
    return app_query(name, app_module.search_count_query(terms))[0]["total"]


def test_pizza_ranks_prefix_then_recent(search_db):
    results = search(search_db, ["pizza"])
    assert [r["establishment_id"] for r in results] == ["A1", "1001", "B1"]
    a1 = results[0]
    assert a1["establishment_status"] == "Pass"
    assert str(a1["last_inspected"]) == "2026-10-03"
    assert str(a1["first_inspected"]) == "2025-04-08"
    assert a1["inspection_count"] == 2
    assert a1["establishment_type"] is None
    assert results[1]["establishment_type"] == "Restaurant"
    assert results[2]["unit"] == "Unit 2"


def test_every_word_must_match_name_or_address(search_db):
    assert [r["establishment_id"] for r in search(search_db, ["sushi", "queen"])] == ["C1"]
    assert [r["establishment_id"] for r in search(search_db, ["pizza", "king"])] == ["B1"]


def test_percent_matches_literally(search_db):
    assert [r["establishment_id"] for r in search(search_db, ["100%"])] == ["D1"]


def test_undated_rows_are_skipped(search_db):
    # An undated row can't be "last inspected", and the results page can't
    # show a missing date.
    results = search(search_db, ["nova"])
    assert [r["establishment_id"] for r in results] == ["N1"]
    assert str(results[0]["last_inspected"]) == "2026-05-05"
    assert results[0]["establishment_status"] == "Pass"
    assert count(search_db, ["nova"]) == 1


def test_result_columns_match_the_template(search_db):
    assert list(search(search_db, ["sushi"])[0]) == [
        "establishment_id", "establishment_name", "street", "unit",
        "establishment_status", "last_inspected", "inspection_count",
        "first_inspected", "establishment_type", "total",
    ]


def test_nameless_row_does_not_outrank_prefix_match(search_db):
    assert [r["establishment_id"] for r in search(search_db, ["quux"])] == ["Q1", "Q2"]


def test_limit_keeps_the_best_ranked_page(search_db):
    results = search(search_db, ["zorbo"], 1)
    # Prefix matches beat the newer Y1, then newest first; the limit trims the rest.
    assert [r["establishment_id"] for r in results] == [
        f"Z{n:02d}" for n in range(1, app_module.SEARCH_LIMIT + 1)
    ]
    for r in results:
        assert r["inspection_count"] == 2
        assert str(r["first_inspected"]) == "2020-01-01"
        assert r["establishment_type"] == "Restaurant"


def test_count_is_every_matching_establishment(search_db):
    assert count(search_db, ["zorbo"]) == ZORBO + 1
    assert count(search_db, ["pizza"]) == 3
    assert count(search_db, ["sushi", "queen"]) == 1
    assert count(search_db, ["nomatch"]) == 0


@pytest.mark.parametrize("terms, page", [(["pizza"], 1), (["sushi", "queen"], 1), (["zorbo"], 1), (["zorbo"], 2)])
def test_page_rows_carry_the_full_count(search_db, terms, page):
    results = search(search_db, terms, page)
    assert results
    assert {r["total"] for r in results} == {count(search_db, terms)}


def test_page_query_counts_every_match_in_a_window():
    assert "COUNT(*) OVER () AS total" in app_module.search_query(["pizza"])[0].as_string(None)


def test_page_two_has_the_rest(search_db):
    results = search(search_db, ["zorbo"], 2)
    assert [r["establishment_id"] for r in results] == [
        f"Z{n:02d}" for n in range(app_module.SEARCH_LIMIT + 1, ZORBO + 1)
    ] + ["Y1"]


def test_pages_have_no_repeats_or_gaps(search_db):
    ids = [r["establishment_id"] for page in (1, 2) for r in search(search_db, ["zorbo"], page)]
    assert len(ids) == len(set(ids)) == count(search_db, ["zorbo"])
    assert set(ids) == {f"Z{n:02d}" for n in range(1, ZORBO + 1)} | {"Y1"}
    assert search(search_db, ["zorbo"], 3) == []
