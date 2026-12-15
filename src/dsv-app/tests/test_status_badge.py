"""The inspection status on inspection and search result cards sits in a
bordered .status-badge, coloured by the card's status-* class (issue #355)."""
import pytest

from db_fakes import EST_ID, get_html, inspection_row, rows_conn, search_conn, search_row


@pytest.mark.parametrize("url", [
    "/inspections/month?year=2024&m=2",
    f"/establishment/{EST_ID}",
])
def test_inspection_card_status_in_badge(client, url):
    html = get_html(client, url, rows_conn([inspection_row(status="Conditional Pass")]))
    assert ('<span class="label">Inspection Status</span> '
            '<strong class="status-badge">CONDITIONAL PASS</strong>') in html
    assert 'class="est-card status-conditional"' in html


@pytest.mark.parametrize("status", ["Pass", "Conditional Pass", "Closed"])
def test_search_result_status_in_badge(client, status):
    html = get_html(client, "/search?q=pizza", search_conn([search_row(status=status)]))
    assert f'<strong class="status-badge">{status.upper()}</strong>' in html


def test_search_result_card_keeps_status_class(client):
    html = get_html(client, "/search?q=pizza", search_conn([search_row(status="Conditional Pass")]))
    assert 'class="result-card status-conditional"' in html


# Unknown statuses (a real one from the recent feed) get no status-* class, so the badge keeps the var(--border) fallback.
def test_unknown_status_inspection_card_renders_in_badge(client):
    html = get_html(client, "/inspections/month?year=2024&m=2", rows_conn([inspection_row(status="Temporarily Not Operating")]))
    assert '<strong class="status-badge">TEMPORARILY NOT OPERATING</strong>' in html
    assert 'class="est-card "' in html


def test_unknown_status_search_result_renders_in_badge(client):
    html = get_html(client, "/search?q=pizza", search_conn([search_row(status="Temporarily Not Operating")]))
    assert '<strong class="status-badge">TEMPORARILY NOT OPERATING</strong>' in html
    assert 'class="result-card "' in html


def test_null_status_renders_dash_in_badge(client):
    html = get_html(client, "/inspections/month?year=2024&m=2", rows_conn([inspection_row(status=None)]))
    assert '<strong class="status-badge">—</strong>' in html
