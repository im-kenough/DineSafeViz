import os
from datetime import date, datetime
import pytest

# app.py reads it when a page builds the DB pool; the DB host isn't reachable
# in tests, so the pages fall back to their no-data views.
os.environ.setdefault("DSV_DB_PASSWORD", "test-password")
import app as app_module


@pytest.fixture
def client():
    app_module.app.config["TESTING"] = True
    return app_module.app.test_client()


@pytest.fixture(autouse=True)
def seeded_stats_cache():
    """Fill the stats cache with a 2001-01-01..today range so nav rendering never hits a real DB."""
    app_module._pool = None
    app_module._stats_cache["data"] = {
        "total_inspections": 1, "years_of_data": 1,
        "min_date": date(2001, 1, 1), "max_date": date.today(),
    }
    app_module._stats_cache["fetched_at"] = datetime.now()
    app_module._stats_cache["failed_at"] = None


@pytest.fixture
def empty_stats_cache():
    """Empty the stats cache that seeded_stats_cache filled, so the next lookup queries the DB."""
    app_module._stats_cache["data"] = None
    app_module._stats_cache["fetched_at"] = None
