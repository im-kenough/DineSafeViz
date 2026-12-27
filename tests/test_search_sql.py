"""The app's search SQL against the real Postgres image, migrated."""
from contextlib import closing, contextmanager
from datetime import date, timedelta

import pytest

from db_helpers import APP_PW, app_query, connect, replace_inspections
import app as app_module
from loader import split_address

# (establishment_id, name, type, address, status, date). Names and addresses
# are real DineSafe rows. Recent rows have an 18-character ID, a type of None
# and an address like "{street} {unit} {postal}"; the pre-2023 row has an
# 8-digit ID, a type and "{street}, {unit}". PIZZA_PIZZA has two rows on
# 2026-10-03 (two infractions, one inspection). PIZZA_PIZZA_OLD is the same
# place under its pre-2023 numeric ID.
PIZZA_PIZZA = "001Vo000013QCELIA4"
PIZZA_PIZZA_OLD = "10550386"
DOUGHBOX = "001Vo000013Pw8lIAC"
DOMINOS = "001Vo000013QltRIAS"
SUSHI_POKE = "001Vo000013Q25TIAS"
KOREAN = "001Vo000013Qj6QIAS"
STAND_116 = "001Vo000013QkFwIAK"
STAND_122 = "001Vo000013QkG4IAK"
ALIS_WRAPS = "001Vo000013QhYwIAK"
HASHTAG_INDIA = "001Vo000013QjdPIAS"
QUISQUEYA = "001Vo000013QclJIAS"
NAMELESS = "001Vo000013QclKIAS"
BIG_ZORBO = "001Vo000013QzYyIAS"
NOVA_ERA = "001Vo000013QCF4IAO"
NOVA_BAKERY = "001Vo000013QCF5IAO"
NONESUCH = "001Vo000013QdN1IAK"
RENAMED = "001Vo000013QgY0IAK"
ROWS = [
    (PIZZA_PIZZA, "PIZZA PIZZA", None, "1641 Bayview Ave None M4G 3C1", "Pass", "2026-10-03"),
    (PIZZA_PIZZA, "PIZZA PIZZA", None, "1641 Bayview Ave None M4G 3C1", "Pass", "2026-10-03"),
    (PIZZA_PIZZA, "PIZZA PIZZA", None, "1641 Bayview Ave None M4G 3C1", "Conditional Pass", "2025-04-08"),
    (PIZZA_PIZZA_OLD, "PIZZA PIZZA", "Food Take Out", "1641 BAYVIEW AVE", "Pass", "2021-11-26"),
    (DOUGHBOX, "DOUGHBOX WOOD FIRED PIZZA AND PASTA", None, "1466 Eglinton Ave W Unit-1 M6E 2G5", "Pass", "2026-04-28"),
    (DOMINOS, "DOMINO'S PIZZA", None, "1313 King St W None M6K 1G9", "Closed", "2026-01-05"),
    (SUSHI_POKE, "SUSHI POKE", None, "1405 Queen St W None M6K 1M3", "Pass", "2026-09-01"),
    (KOREAN, "100% Korean", None, "4779 Steeles Ave E None M1V 4S5", "Pass", "2026-04-22"),
    # A "100 " name that must not match "100%".
    (STAND_116, "100 Level - STAND 116 - TIM HORTONS", None, "40 Bay St None M5J 2X2", "Pass", "2026-02-03"),
    # Names and addresses with an apostrophe or an HTML-escaped ampersand,
    # as the City publishes them.
    (STAND_122, "100 Level - STAND 122 - ST. PATTIES BURGERS &amp; POUTINE", None, "40 Bay St None M5J 2X2", "Pass", "2026-02-02"),
    (ALIS_WRAPS, "ALI'S WRAPS", None, "40 St George St None M5S 2E4", "Pass", "2026-03-18"),
    (ALIS_WRAPS, "ALI'S WRAPS", None, "40 St George St None M5S 2E4", "Closed", "2026-03-17"),
    (HASHTAG_INDIA, "# HASHTAG INDIA RESTAURANT", None, "1871 O'Connor Dr None M4A 1X1", "Pass", "2026-04-21"),
    # A nameless latest row must not outrank a real prefix match.
    (QUISQUEYA, "QUISQUEYA LA BELLA", None, "1300 Finch Ave W Unit-37 M3J 3K2", "Pass", "2025-01-01"),
    (NAMELESS, None, None, "1 Quisqueya St None M3J 3K2", "Pass", "2026-01-01"),
    # One establishment that matches on the address only, newer than all of Z.
    (BIG_ZORBO, "BIG ZORBO", None, "4 Bay St None M5J 2X2", "Pass", "2026-09-01"),
    # Rows with no inspection_date (the pipeline keeps them). NOVA_ERA also has
    # a dated row; NOVA_BAKERY has none.
    (NOVA_ERA, "NOVA ERA", None, "200 Geary Ave None M6H 2B9", "Pass", "2026-05-05"),
    (NOVA_ERA, "NOVA ERA", None, "200 Geary Ave None M6H 2B9", "Closed", None),
    (NOVA_BAKERY, "NOVA BAKERY", None, "8 Geary Ave None M6H 2B9", "Pass", None),
    # The only name with "none" in it; the "None" placeholder in the other
    # addresses must not match.
    (NONESUCH, "NONESUCH CAFE", None, "2100 Danforth Ave None M4C 1K1", "Pass", "2026-06-10"),
    # Renamed and moved. Its undated row must not count as an old name.
    (RENAMED, "RODEO GRILL", None, "77 Wellesley St E None M4Y 1H4", "Closed", "2023-11-10"),
    (RENAMED, "LUCKY DUMPLING", None, "300 Dundas St W None M5T 1G4", "Pass", "2026-04-21"),
    (RENAMED, "UNDATED DINER", None, "300 Dundas St W None M5T 1G4", "Pass", None),
]

# More prefix matches than a page holds: Zorbo 1-50 fill page 1, Zorbo 51-55
# and BIG_ZORBO make page 2.
# Zorbo 1 is the most recently inspected, Zorbo 55 the least. Each has an older
# inspection too, so the totals come from rows outside the page's latest row.
ZORBO = 55


def zorbo_id(n):
    """A recent-style 18-character ID for Zorbo number n."""
    return f"001Vo000013Qz{n:02d}IAS"


for _n in range(1, ZORBO + 1):
    _last = str(date(2026, 8, 1) - timedelta(days=_n))
    ROWS += [
        (zorbo_id(_n), f"ZORBO {_n}", None, "5 Bay St None M5J 2X2", "Pass", _last),
        (zorbo_id(_n), f"ZORBO {_n}", None, "5 Bay St None M5J 2X2", "Pass", "2020-01-01"),
    ]


@pytest.fixture(scope="module")
def search_db(ready_db):
    replace_inspections(
        ready_db,
        ("establishment_id", "establishment_name", "establishment_type", "establishment_address",
         "street", "unit", "postal_code", "establishment_status", "inspection_date"),
        [(eid, n, t, a, *split_address(a), s, d) for eid, n, t, a, s, d in ROWS],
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
    assert [r["establishment_id"] for r in results] == [PIZZA_PIZZA, PIZZA_PIZZA_OLD, DOUGHBOX, DOMINOS]
    pizza_pizza = results[0]
    assert pizza_pizza["establishment_status"] == "Pass"
    assert pizza_pizza["street"] == "1641 Bayview Ave"
    assert str(pizza_pizza["last_inspected"]) == "2026-10-03"
    assert str(pizza_pizza["first_inspected"]) == "2025-04-08"
    assert pizza_pizza["inspection_count"] == 2
    assert pizza_pizza["establishment_type"] is None
    assert results[1]["establishment_type"] == "Food Take Out"
    assert results[2]["unit"] == "Unit-1"


def test_every_word_must_match_name_or_address(search_db):
    assert [r["establishment_id"] for r in search(search_db, ["sushi", "queen"])] == [SUSHI_POKE]
    assert [r["establishment_id"] for r in search(search_db, ["pizza", "king"])] == [DOMINOS]


# An old name or address still finds the place, shown as it is now.
@pytest.mark.parametrize("terms", [["rodeo"], ["wellesley"], ["rodeo", "wellesley"], ["lucky", "dundas"]])
def test_old_name_or_address_finds_the_latest(search_db, terms):
    [result] = search(search_db, terms)
    assert result["establishment_id"] == RENAMED
    assert result["establishment_name"] == "LUCKY DUMPLING"
    assert result["street"] == "300 Dundas St W"
    assert result["establishment_status"] == "Pass"
    assert result["inspection_count"] == 2
    assert result["total"] == count(search_db, terms) == 1


@pytest.mark.parametrize("terms", [["rodeo", "dundas"], ["lucky", "wellesley"], ["rodeo", "lucky"], ["undated"]])
def test_words_from_different_rows_do_not_match(search_db, terms):
    assert search(search_db, terms) == []
    assert count(search_db, terms) == 0


def explain(name, query):
    """The plan of one (sql, params) pair as dinesafe_app, with sequential
    scans off: the test table is tiny, so Postgres would always pick one."""
    text, params = query
    with closing(connect(name, "dinesafe_app", APP_PW)) as conn, conn.cursor() as cur:
        cur.execute("SET enable_seqscan = off")
        cur.execute("EXPLAIN " + text.as_string(conn), params)
        return "\n".join(row[0] for row in cur.fetchall())


@pytest.mark.parametrize("build", [
    app_module.search_query, app_module.search_count_query, app_module.search_map_query,
])
def test_queries_read_only_the_search_table(search_db, build):
    plan = explain(search_db, build(["pizza", "queen"]))
    assert "establishment_search" in plan
    assert "inspections" not in plan


def test_page_query_uses_the_trigram_indexes(search_db):
    plan = explain(search_db, app_module.search_query(["pizza"]))
    assert "establishment_search_name_trgm_idx" in plan
    assert "establishment_search_address_trgm_idx" in plan


def test_percent_matches_literally(search_db):
    assert [r["establishment_id"] for r in search(search_db, ["100%"])] == [KOREAN]


# Real names and addresses with an apostrophe or an ampersand. The "&" in a
# typed query is dropped as too short, so the words around it do the matching.
@pytest.mark.parametrize("query, expected_id", [
    ("ali's", ALIS_WRAPS),
    ("o'connor", HASHTAG_INDIA),
    ("patties burgers & poutine", STAND_122),
])
def test_special_characters_match_the_real_row(search_db, query, expected_id):
    results = search(search_db, app_module.search_terms(query))
    assert [r["establishment_id"] for r in results] == [expected_id]


@pytest.fixture
def app_db(search_db, monkeypatch):
    """Points the app's own database functions at search_db."""
    @contextmanager
    def cursor(**kwargs):
        with closing(connect(search_db, "dinesafe_app", APP_PW)) as conn, conn.cursor(**kwargs) as cur:
            yield cur

    monkeypatch.setattr(app_module, "_db_cursor", cursor)
    return search_db


def test_page_past_the_end_still_has_the_total(app_db):
    assert app_module._search_establishments(["zorbo"], 3) == (ZORBO + 1, [], [])


def test_home_stats_match_the_inspections_table(app_db, monkeypatch):
    # The app adds up the search table's totals. They must equal a count of the
    # real inspections, though RENAMED has two rows there and some rows no date.
    monkeypatch.setattr(app_module, "_stats_cache", {"data": None, "fetched_at": None, "failed_at": None})
    stats = app_module._get_home_stats()
    [expected] = app_query(app_db, (
        "SELECT COUNT(*) AS total_inspections, MIN(inspection_date) AS min_date, MAX(inspection_date) AS max_date"
        " FROM (SELECT DISTINCT establishment_id, inspection_date FROM inspections"
        "       WHERE inspection_date IS NOT NULL) v", None))
    assert {key: stats[key] for key in expected} == expected


def test_undated_rows_are_skipped(search_db):
    # An undated row can't be "last inspected", and the results page can't
    # show a missing date.
    results = search(search_db, ["nova"])
    assert [r["establishment_id"] for r in results] == [NOVA_ERA]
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
    assert [r["establishment_id"] for r in search(search_db, ["quisqueya"])] == [QUISQUEYA, NAMELESS]


def test_limit_keeps_the_best_ranked_page(search_db):
    results = search(search_db, ["zorbo"], 1)
    # Prefix matches beat the newer BIG_ZORBO, then newest first; the limit trims the rest.
    assert [r["establishment_id"] for r in results] == [
        zorbo_id(n) for n in range(1, app_module.SEARCH_LIMIT + 1)
    ]
    for r in results:
        assert r["inspection_count"] == 2
        assert str(r["first_inspected"]) == "2020-01-01"
        assert r["establishment_type"] is None


def test_count_is_every_matching_establishment(search_db):
    assert count(search_db, ["zorbo"]) == ZORBO + 1
    assert count(search_db, ["pizza"]) == 4
    assert count(search_db, ["sushi", "queen"]) == 1
    assert count(search_db, ["nomatch"]) == 0
    # RENAMED matches on both its addresses but counts once.
    assert count(search_db, ["st"]) == search(search_db, ["st"])[0]["total"]


@pytest.mark.parametrize("terms, page", [(["pizza"], 1), (["sushi", "queen"], 1), (["zorbo"], 1), (["zorbo"], 2)])
def test_page_rows_carry_the_full_count(search_db, terms, page):
    results = search(search_db, terms, page)
    assert results
    assert {r["total"] for r in results} == {count(search_db, terms)}


def test_page_two_has_the_rest(search_db):
    results = search(search_db, ["zorbo"], 2)
    assert [r["establishment_id"] for r in results] == [
        zorbo_id(n) for n in range(app_module.SEARCH_LIMIT + 1, ZORBO + 1)
    ] + [BIG_ZORBO]


def test_pages_have_no_repeats_or_gaps(search_db):
    ids = [r["establishment_id"] for page in (1, 2) for r in search(search_db, ["zorbo"], page)]
    assert len(ids) == len(set(ids)) == count(search_db, ["zorbo"])
    assert set(ids) == {zorbo_id(n) for n in range(1, ZORBO + 1)} | {BIG_ZORBO}
    assert search(search_db, ["zorbo"], 3) == []

def test_none_placeholder_does_not_match(search_db):
    # Almost every address holds the "None" placeholder; only the name matches.
    assert [r["establishment_id"] for r in search(search_db, ["none"])] == [NONESUCH]
    assert count(search_db, ["none"]) == 1


@pytest.mark.parametrize("terms, expected_ids", [
    (["bayview"], {PIZZA_PIZZA, PIZZA_PIZZA_OLD}),
    (["m6k"], {DOMINOS, SUSHI_POKE}),
    (["unit-37"], {QUISQUEYA}),
])
def test_address_parts_still_match(search_db, terms, expected_ids):
    assert {r["establishment_id"] for r in search(search_db, terms)} == expected_ids
