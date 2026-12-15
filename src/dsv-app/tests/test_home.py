from datetime import date, datetime, timedelta
from unittest.mock import patch

import psycopg2

import app as app_module
from db_fakes import stats_conn
from style_css import STYLE_CSS


def test_get_home_stats_fetches_and_caches_results(empty_stats_cache):
    now = datetime(2026, 5, 7, 12, 0, 0)
    mock_conn = stats_conn(12345, date(2001, 1, 1), date(2025, 12, 31))
    mock_cur = mock_conn.cursor.return_value

    with patch("app.psycopg2.connect", return_value=mock_conn), patch("app.datetime") as mock_datetime:
        mock_datetime.now.return_value = now
        stats = app_module._get_home_stats()

    assert stats == {
        "total_inspections": 12345, "years_of_data": 25,
        "min_date": date(2001, 1, 1), "max_date": date(2025, 12, 31),
    }
    assert app_module._stats_cache["data"] == stats
    assert app_module._stats_cache["fetched_at"] == now
    assert mock_cur.execute.call_count == 1
    assert "SELECT DISTINCT establishment_id, inspection_date" in mock_cur.execute.call_args.args[0]
    mock_conn.close.assert_not_called()
    mock_cur.close.assert_called_once()


def test_get_home_stats_uses_cache_within_ttl():
    now = datetime(2026, 5, 7, 12, 0, 0)
    app_module._stats_cache["data"] = {"total_inspections": 77, "years_of_data": 9}
    app_module._stats_cache["fetched_at"] = now - timedelta(minutes=30)

    with patch("app.psycopg2.connect") as mock_connect, patch("app.datetime") as mock_datetime:
        mock_datetime.now.return_value = now
        stats = app_module._get_home_stats()

    assert stats == {"total_inspections": 77, "years_of_data": 9}
    mock_connect.assert_not_called()


def test_get_home_stats_refreshes_expired_cache():
    now = datetime(2026, 5, 7, 12, 0, 0)
    app_module._stats_cache["data"] = {"total_inspections": 10, "years_of_data": 1}
    app_module._stats_cache["fetched_at"] = now - app_module._STATS_TTL - timedelta(seconds=1)
    mock_conn = stats_conn(54321, date(2010, 6, 1), date(2026, 1, 10))

    with patch("app.psycopg2.connect", return_value=mock_conn), patch("app.datetime") as mock_datetime:
        mock_datetime.now.return_value = now
        stats = app_module._get_home_stats()

    assert stats["total_inspections"] == 54321
    assert stats["years_of_data"] == 17


def test_get_home_stats_clips_future_dates_to_today(empty_stats_cache):
    """A future-dated row upstream must not become the default quarter or stretch the year count."""
    today = date.today()
    mock_conn = stats_conn(5, date(2010, 1, 1), date(today.year + 1, 6, 1))

    with patch("app.psycopg2.connect", return_value=mock_conn):
        stats = app_module._get_home_stats()

    assert stats["max_date"] == today
    assert stats["years_of_data"] == today.year - 2010 + 1


def test_failed_stats_query_is_not_rerun_by_each_waiting_page(empty_stats_cache):
    """Every page waits on the stats lock. After the query fails, the pages
    queued behind it use the fallback instead of each running it again."""
    with patch("app.psycopg2.connect", side_effect=psycopg2.OperationalError("down")) as mock_connect:
        assert app_module._get_home_stats_or_none() is None
        assert app_module._get_home_stats_or_none() is None
    assert mock_connect.call_count == 1


def test_stats_query_is_retried_after_a_failure_pause(empty_stats_cache):
    app_module._stats_cache["failed_at"] = (
        datetime.now() - app_module._STATS_RETRY_AFTER - timedelta(seconds=1))
    with patch("app.psycopg2.connect", return_value=stats_conn(5, date(2010, 1, 1), date(2020, 1, 1))):
        assert app_module._get_home_stats_or_none()["total_inspections"] == 5


def test_get_home_stats_does_not_cache_empty_table(empty_stats_cache):
    """An empty table (seed still running) must not be cached, so the next request picks up the seed."""
    mock_conn = stats_conn(0, None, None)

    with patch("app.psycopg2.connect", return_value=mock_conn):
        stats = app_module._get_home_stats()

    assert stats["total_inspections"] == 0
    assert app_module._stats_cache["fetched_at"] is None


def test_home_route_renders_stats(client):
    stats = {
        "total_inspections": 12345, "years_of_data": 25,
        "min_date": date(2001, 1, 1), "max_date": date.today(),
    }
    with patch("app._get_home_stats", return_value=stats):
        resp = client.get("/")

    assert resp.status_code == 200
    assert b"Find restaurants that pass inspection" in resp.data
    assert b"12,345" in resp.data
    assert b"over 25 years" in resp.data
    assert b'href="/inspections"' in resp.data


def test_home_renders_about_card(client):
    html = client.get("/").data.decode()

    card = html[html.index('<section class="day-box about"'):]
    card = card[:card.index("</section>")]
    assert 'aria-labelledby="about-heading"' in card
    assert 'href="https://github.com/im-kenough/DineSafeViz" target="_blank" rel="noopener"' in card
    assert 'href="https://kennethho.ca" target="_blank" rel="noopener"' in card
    assert 'href="https://www.linkedin.com/in/kenneth-yyz" target="_blank" rel="noopener"' in card
    assert '<use href="#icon-linkedin"/>' in card
    assert card.count("(opens in new tab)") == 3
    assert "(opens in new tab)" in card
    assert "Not affiliated with the City of Toronto." in card
    # sits under Search and Explore
    assert (
        html.index('class="hero"')
        < html.index('id="search-heading"')
        < html.index('id="explore-heading"')
        < html.index('id="about-heading"')
    )


def test_about_heading_is_centred():
    css = STYLE_CSS.read_text()
    rule = css[css.rindex(".about h2 {"):]
    rule = rule[:rule.index("}")]
    assert "justify-content: center" in rule
    assert "text-align: center" in rule


def test_home_route_renders_without_db(client):
    with patch("app._get_home_stats", side_effect=psycopg2.OperationalError):
        resp = client.get("/")

    assert resp.status_code == 200
    assert b"Find restaurants that pass inspection" in resp.data
    assert b"hero-stats" not in resp.data


# ── Search card ───────────────────────────────────────────


def test_home_search_form_sits_in_its_own_search_card(client):
    html = client.get("/").data.decode()

    card = html[html.index('<section class="day-box search-card" aria-labelledby="search-heading">'):]
    card = card[:card.index("</section>")]
    assert '<h2 id="search-heading">Search</h2>' in card
    assert 'class="search-form hero-search"' in card
    assert 'id="hero-q"' in card

    hero = html[html.index('<section class="hero">'):]
    hero = hero[:hero.index("</section>")]
    assert "search-form" not in hero
    assert html.count('<form class="search-form') == 1


def test_search_card_shares_explore_card_css():
    css = STYLE_CSS.read_text()
    assert ".search-card,\n.explore,\n.about {\n    margin-bottom: 0;\n    border-left: 4px solid var(--accent);" in css
    assert ".search-card h2,\n.explore h2,\n.about h2 {" in css
    assert ".search-card,\n.explore {\n    padding: 1.5rem;" in css
    assert ".search-card h2,\n.explore h2 {\n    margin: 0 0 1rem;\n    text-align: center;" in css
    assert "    .search-card,\n    .explore,\n    .about {\n        padding: 1.25rem 1rem;" in css
    assert ".hero-search { max-width: 36rem; margin: 0 auto; }" in css
