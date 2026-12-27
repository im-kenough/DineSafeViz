from datetime import date
from unittest.mock import patch

import psycopg2
import pytest

import app as app_module
from db_fakes import REAL_EST_IDS, inspection_row, stats_conn
from app import (
    DATA_START, build_days, get_adjacent_quarters, get_data_range, get_quarter_bounds, get_quarter_months,
    get_valid_quarters, get_valid_years, parse_year_quarter, quarter_of, sort_rows,
)

# A DB range narrower than 2001..today: starts mid-Q2 2010, ends in Q1 2025.
FIRST = date(2010, 6, 1)
LAST = date(2025, 2, 1)


@pytest.mark.parametrize("q, start, end", [
    (1, date(2024, 1, 1), date(2024, 3, 31)),
    (2, date(2024, 4, 1), date(2024, 6, 30)),
    (3, date(2024, 7, 1), date(2024, 9, 30)),
    (4, date(2024, 10, 1), date(2024, 12, 31)),
])
def test_full_quarter(q, start, end):
    assert get_quarter_bounds(2024, q, FIRST) == (start, end)


def test_first_quarter_start_clips_to_first_inspection():
    start, end = get_quarter_bounds(2010, 2, FIRST)
    assert start == FIRST
    assert end == date(2010, 6, 30)


def test_current_quarter_ends_today():
    today = date.today()
    start, end = get_quarter_bounds(today.year, quarter_of(today.month), FIRST)
    assert end == today


def test_quarter_months_newest_first():
    assert get_quarter_months(2024, 1, FIRST) == [
        (date(2024, 3, 1), date(2024, 3, 31)),
        (date(2024, 2, 1), date(2024, 2, 29)),
        (date(2024, 1, 1), date(2024, 1, 31)),
    ]


def test_quarter_months_clipped_to_first_inspection():
    # FIRST is 2010-06-01, so Q2 2010 only has June.
    assert get_quarter_months(2010, 2, FIRST) == [(FIRST, date(2010, 6, 30))]


def test_quarter_months_stop_at_today():
    today = date.today()
    months = get_quarter_months(today.year, quarter_of(today.month), FIRST)
    assert months[0] == (today.replace(day=1), today)


def test_valid_years_match_db_range():
    assert get_valid_years(FIRST, LAST) == list(range(2010, 2026))


def test_valid_quarters_first_year_starts_at_first_quarter_with_data():
    assert get_valid_quarters(2010, FIRST, LAST) == [2, 3, 4]


def test_valid_quarters_last_year_ends_at_last_quarter_with_data():
    assert get_valid_quarters(2025, FIRST, LAST) == [1]


def test_valid_quarters_middle_year_all_four():
    assert get_valid_quarters(2023, FIRST, LAST) == [1, 2, 3, 4]


def test_valid_quarters_single_year_range():
    assert get_valid_quarters(2024, date(2024, 4, 5), date(2024, 8, 1)) == [2, 3]


def test_adjacent_quarters_within_year():
    assert get_adjacent_quarters(2023, 2, FIRST, LAST) == ((2023, 1), (2023, 3))


def test_adjacent_quarters_cross_year_boundaries():
    assert get_adjacent_quarters(2023, 1, FIRST, LAST) == ((2022, 4), (2023, 2))
    assert get_adjacent_quarters(2023, 4, FIRST, LAST) == ((2023, 3), (2024, 1))


def test_adjacent_quarters_none_before_first_quarter_with_data():
    assert get_adjacent_quarters(2010, 2, FIRST, LAST) == (None, (2010, 3))


def test_adjacent_quarters_none_after_last_quarter_with_data():
    assert get_adjacent_quarters(2025, 1, FIRST, LAST) == ((2024, 4), None)


def test_parse_valid_params():
    assert parse_year_quarter({"year": "2024", "q": "2"}, FIRST, LAST) == (2024, 2)


def test_parse_missing_params_defaults_to_latest_quarter_with_data():
    assert parse_year_quarter({}, FIRST, LAST) == (2025, 1)


def test_parse_year_outside_db_range_defaults_to_latest():
    assert parse_year_quarter({"year": "2005", "q": "1"}, FIRST, LAST) == (2025, 1)


def test_parse_quarter_before_first_inspection_falls_back():
    assert parse_year_quarter({"year": "2010", "q": "1"}, FIRST, LAST) == (2010, 4)


def test_parse_non_numeric_params():
    assert parse_year_quarter({"year": "abc", "q": "xyz"}, FIRST, LAST) == (2025, 1)


def test_data_range_comes_from_db(empty_stats_cache):
    with patch("app.psycopg2.connect", return_value=stats_conn(10, FIRST, LAST)):
        assert get_data_range() == (FIRST, LAST)


def test_data_range_falls_back_when_db_empty(empty_stats_cache):
    with patch("app.psycopg2.connect", return_value=stats_conn(0, None, None)):
        assert get_data_range() == (DATA_START, date.today())


def test_data_range_falls_back_when_db_unreachable_and_does_not_cache(empty_stats_cache):
    with patch("app.psycopg2.connect", side_effect=psycopg2.OperationalError("down")):
        assert get_data_range() == (DATA_START, date.today())
    assert app_module._stats_cache["fetched_at"] is None


# Real infractions from the recent DineSafe feed, as (details, category, severity).
SANITIZE = ("FAIL TO ENSURE EQUIPMENT SURFACE SANITIZED AS NECESSARY - SEC. 22",
            "05. MAINTENANCE / SANITATION OF NON-FOOD CONTACT SURFACES / EQUIPMENT", "M - Minor")
FLOORS = ("FOOD PREMISE NOT MAINTAINED WITH CLEAN FLOORS IN FOOD-HANDLING ROOM - SEC. 7(1)(G)",
          "05. MAINTENANCE / SANITATION OF NON-FOOD CONTACT SURFACES / EQUIPMENT", "M - Minor")
THERMOMETER = ("FAIL TO PROVIDE THERMOMETER IN REFRIGERATION EQUIPMENT - SEC. 30(B)",
               "05. MAINTENANCE / SANITATION OF NON-FOOD CONTACT SURFACES / EQUIPMENT", "S - Significant")
HAIR = ("FAIL TO ENSURE FOOD HANDLER IN FOOD PREMISE PROTECTS AGAINST CONTAMINATION BY HAIR - SEC.  33(1)(D)",
        "03. EMPLOYEE HYGIENE AND HANDWASHING", "M - Minor")
HOT_HOLDING = ("Hot-holding potentially hazardous foods at internal temperature below 60°C - Sec. 30(a)",
               "01. FOOD TEMPERATURE CONTROL / FOOD PROCESSING", "C - Crucial")


def _infraction_row(day, infraction, status="Conditional Pass", **columns):
    """An inspection_row carrying one (details, category, severity) infraction."""
    details, category, severity = infraction
    return inspection_row(day, status=status, details=details, severity=severity,
                          infraction_category=category, **columns)


# A second real establishment, so two rows can land in different groups.
ALIS_WRAPS = {"establishment_id": REAL_EST_IDS[2], "name": "ALI'S WRAPS"}


def test_sort_rows_closed_first():
    rows = [
        {"establishment_status": "Pass", "action": "a"},
        {"establishment_status": "Closed", "action": "b"},
        {"establishment_status": "Conditional Pass", "action": "c"},
        {"establishment_status": "Temporarily Not Operating", "action": "e"},
        {"establishment_status": None, "action": "d"},
    ]
    result = sort_rows(rows)
    # Statuses the app doesn't rank (and no status) go after Pass, in their original order.
    assert [r["establishment_status"] for r in result] == [
        "Closed", "Conditional Pass", "Pass", "Temporarily Not Operating", None
    ]


def test_build_days_newest_first():
    rows = [
        inspection_row(date(2024, 1, 2), status="Pass"),
        inspection_row(date(2024, 1, 1), status="Closed", **ALIS_WRAPS),
    ]
    start = date(2024, 1, 1)
    end = date(2024, 1, 3)
    days = build_days(rows, start, end)
    assert len(days) == 3
    assert days[0][0] == date(2024, 1, 3)
    assert days[1][0] == date(2024, 1, 2)
    assert days[2][0] == date(2024, 1, 1)


def test_build_days_no_data_day_is_empty_list():
    rows = [inspection_row(date(2024, 1, 1), status="Pass")]
    start = date(2024, 1, 1)
    end = date(2024, 1, 2)
    days = build_days(rows, start, end)
    assert days[0][0] == date(2024, 1, 2)
    assert days[0][1] == []  # Jan 2 has no data


def test_build_days_establishments_sorted_within_day():
    rows = [
        inspection_row(date(2024, 1, 1), status="Pass"),
        inspection_row(date(2024, 1, 1), status="Closed", **ALIS_WRAPS),
    ]
    start = end = date(2024, 1, 1)
    days = build_days(rows, start, end)
    assert days[0][1][0]["establishment_status"] == "Closed"
    assert days[0][1][1]["establishment_status"] == "Pass"


def test_build_days_groups_infractions_by_establishment():
    d = date(2024, 1, 1)
    rows = [
        _infraction_row(d, SANITIZE),
        _infraction_row(d, HOT_HOLDING),
        inspection_row(d, status="Pass", **ALIS_WRAPS),
    ]
    days = build_days(rows, d, d)
    groups = days[0][1]
    assert len(groups) == 2
    first = groups[0]
    assert first["establishment_name"] == "#DESI"
    # infractions sorted most severe first
    assert [i["infraction_details"] for i in first["infractions"]] == [HOT_HOLDING[0], SANITIZE[0]]


def test_build_days_clean_pass_has_no_infractions():
    d = date(2024, 1, 1)
    days = build_days([inspection_row(d, status="Pass")], d, d)
    assert days[0][1][0]["infractions"] == []
    assert days[0][1][0]["infraction_groups"] == []


def test_sort_rows_ties_broken_by_name():
    rows = [
        {"establishment_status": "Pass", "establishment_name": "ALI'S WRAPS"},
        {"establishment_status": "Pass", "establishment_name": None},
        {"establishment_status": "Pass", "establishment_name": "#DESI"},
    ]
    assert [r["establishment_name"] for r in sort_rows(rows)] == [None, "#DESI", "ALI'S WRAPS"]


def test_build_days_infraction_ties_broken_by_category_then_details():
    d = date(2024, 1, 1)
    rows = [_infraction_row(d, FLOORS), _infraction_row(d, HAIR), _infraction_row(d, SANITIZE)]
    infractions = build_days(rows, d, d)[0][1][0]["infractions"]
    # Same severity: category 03 first, then category 05 in details order.
    assert [i["infraction_details"] for i in infractions] == [HAIR[0], SANITIZE[0], FLOORS[0]]


def test_build_days_groups_infractions_by_severity_and_category():
    d = date(2024, 1, 1)
    rows = [_infraction_row(d, FLOORS), _infraction_row(d, THERMOMETER),
            _infraction_row(d, SANITIZE), _infraction_row(d, HAIR)]
    groups = build_days(rows, d, d)[0][1][0]["infraction_groups"]
    assert [(g["severity"], g["category"], [i["infraction_details"] for i in g["infractions"]])
            for g in groups] == [
        ("S - Significant", THERMOMETER[1], [THERMOMETER[0]]),
        ("M - Minor", HAIR[1], [HAIR[0]]),
        ("M - Minor", SANITIZE[1], [SANITIZE[0], FLOORS[0]]),
    ]


def test_build_days_blank_category_forms_one_group():
    d = date(2024, 1, 1)
    rows = [
        inspection_row(d, details=SANITIZE[0], infraction_category=None, severity="M - Minor"),
        inspection_row(d, details=FLOORS[0], infraction_category="", severity="M - Minor"),
        inspection_row(d, details=HAIR[0], infraction_category=None, severity="M - Minor"),
    ]
    groups = build_days(rows, d, d)[0][1][0]["infraction_groups"]
    assert [[i["infraction_details"] for i in g["infractions"]] for g in groups] == [
        [SANITIZE[0], HAIR[0], FLOORS[0]]]
