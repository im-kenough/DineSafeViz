"""Test doubles for psycopg2 connections, and the rows they return."""
from datetime import date
from unittest.mock import MagicMock, patch

from psycopg2.extensions import TRANSACTION_STATUS_IDLE

EST_ID = "001Vo000013QjdPIAS"


def inspection_row(day=date(2024, 2, 14), status="Pass", details=None, severity=None,
                   name="Pizza Pizza", street="123 Queen St W", unit=None, **columns):
    """One row as app._INSPECTION_SELECT returns it (the /inspections and
    restaurant page queries). columns overrides any other column by name."""
    row = {
        "inspection_date": day,
        "establishment_status": status,
        "action": None,
        "infraction_details": details,
        "establishment_name": name,
        "establishment_address": f"{street} M5V 2A1",
        "establishment_type": None,
        "street": street,
        "unit": unit,
        "postal_code": None,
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


def search_row(n=1, name="Pizza Pizza", status="Pass", est_type=None, unit=None):
    """One row as the search page query returns it."""
    return {
        "establishment_id": f"001Vo0000000000{n:03d}",
        "establishment_name": name,
        "street": "123 Queen St W",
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
    with patch("app.psycopg2.connect", return_value=conn):
        resp = client.get(url, query_string=query_string)
    assert resp.status_code == 200
    return resp.data.decode()
