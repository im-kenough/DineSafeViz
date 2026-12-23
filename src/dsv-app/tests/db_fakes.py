"""Test doubles for psycopg2 connections, and the rows they return."""
from datetime import date
from unittest.mock import MagicMock, patch

from psycopg2.extensions import TRANSACTION_STATUS_IDLE

# Real IDs from the DineSafe feed (18 characters in the recent feed). In order: #DESI (EST_ID),
# AMANO ITALIAN KITCHEN, ALI'S WRAPS, then other restaurants.
EST_ID = "001Vo000013QjzHIAS"
REAL_EST_IDS = [
    EST_ID, "001Vo000013QhC8IAK", "001Vo000013QhYwIAK", "001Vo000013QjdPIAS", "001Vo000013PqI3IAK",
    "001Vo000013R0nXIAS", "001Vo000013QpkqIAC", "001Vo000013QglTIAS", "001Vo000013R0HqIAK",
    "001Vo000013QoC2IAK", "001Vo000013QSCiIAO", "001Vo000013QrGHIA0",
]
# Historical rows have numeric IDs, like 10325728 (1-SATELLITE KITCHEN).
HISTORICAL_EST_ID = "10325728"


def inspection_row(day=date(2024, 2, 14), status="Pass", details=None, severity=None,
                   name="#DESI", street="65 Front St W", unit="Unit-442", **columns):
    """One row as app._INSPECTION_SELECT returns it (the /inspections and
    restaurant page queries), shaped like a recent-feed row: action and
    establishment_type are NULL. columns overrides any other column by name."""
    postal_code = "M5J 1E6"
    row = {
        "inspection_date": day,
        "establishment_status": status,
        "action": None,
        "infraction_details": details,
        "establishment_name": name,
        "establishment_address": " ".join(part for part in (street, unit, postal_code) if part),
        "establishment_type": None,
        "street": street,
        "unit": unit,
        "postal_code": postal_code,
        "latitude": None,
        "longitude": None,
        "outcome": None,
        "outcome_date": None,
        "amount_fined": None,
        "establishment_id": EST_ID,
        "severity": severity,
        "infraction_category": None,
    }
    assert columns.keys() <= row.keys(), f"unknown columns: {sorted(columns.keys() - row.keys())}"
    return row | columns


def search_row(n=1, name="#DESI", status="Pass", est_type=None, unit="Unit-442"):
    """One row as the search page query returns it. n picks a real ID (n=1 is EST_ID);
    past the real list it falls back to a numeric ID shaped like the historical ones."""
    return {
        "establishment_id": REAL_EST_IDS[n - 1] if n <= len(REAL_EST_IDS) else str(10000000 + n),
        "establishment_name": name,
        "street": "65 Front St W",
        "unit": unit,
        "establishment_status": status,
        "last_inspected": date(2026, 10, 3),
        "inspection_count": 14,
        "first_inspected": date(2019, 3, 4),
        "establishment_type": est_type,
    }


def fake_conn(cursor=None):
    """A MagicMock shaped like an open, idle psycopg2 connection.

    A bare MagicMock() has a truthy ``closed`` attribute, so the pool would treat it
    as dead. Set ``conn.closed = 1`` (or 2) in a test to simulate a dropped connection.
    """
    conn = MagicMock()
    conn.closed = 0
    conn.get_transaction_status.return_value = TRANSACTION_STATUS_IDLE
    if cursor is not None:
        conn.cursor.return_value = cursor
    return conn


def rows_conn(rows):
    """A fake connection whose cursor's fetchall() returns rows."""
    conn = fake_conn()
    conn.cursor.return_value.fetchall.return_value = rows
    return conn


def search_conn(rows, total=None, pins=(), page=1):
    """A fake connection answering /search: fetchall() for the page query's
    rows (each with the total column), then fetchall() for the map pins (page 1
    with rows only), and fetchone() for the count query past the end.

    total defaults to len(rows), as for a search with one page of results.
    """
    total = len(rows) if total is None else total
    page_rows = [row | {"total": total} for row in rows]
    conn = fake_conn()
    cur = conn.cursor.return_value
    cur.fetchone.return_value = {"total": total}
    cur.fetchall.side_effect = [page_rows, list(pins)] if page == 1 and rows else [page_rows]
    return conn


def stats_conn(total, min_date, max_date):
    """A fake connection answering the home-stats query with one row."""
    conn = fake_conn()
    conn.cursor.return_value.fetchone.return_value = (total, min_date, max_date)
    return conn


def get_html(client, url, conn, query_string=None):
    """GET url (plus query_string, if given) with the database faked by conn,
    like rows_conn(...) or search_conn(...); assert 200, return the HTML."""
    resp, _ = get_page(client, url, conn, query_string)
    assert resp.status_code == 200
    return resp.data.decode()


def get_page(client, url, conn, query_string=None):
    """GET url (plus query_string, if given) with the database faked by conn;
    return (response, connect mock) without checking the status."""
    with patch("app.psycopg2.connect", return_value=conn) as connect:
        resp = client.get(url, query_string=query_string)
    return resp, connect


def executed_sql(cursor):
    """The SQL text of each query a mock cursor ran, in order."""
    return [c.args[0].as_string(None) for c in cursor.execute.call_args_list]
