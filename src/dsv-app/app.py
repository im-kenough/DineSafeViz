"""Flask application for visualizing DineSafe food inspection data.

Reads inspection records from Postgres (via psycopg2) and renders Jinja2 templates.
Organises inspections into year/quarter/month views; a quarter page loads its most
recent month up front, then serves older months as HTML fragments via
/inspections/month so the browser fetches them on demand. Establishments within
a day are grouped from their per-infraction rows and sorted by closure severity.
Homepage stats (total inspections, date range) are cached in-process for 1 hour
to avoid a DB round-trip on every page load.
"""
import calendar
import os
import re
import threading
import collections
import itertools
import math
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple

import psycopg2
from psycopg2 import sql
from psycopg2.errors import QueryCanceled
from psycopg2.extensions import TRANSACTION_STATUS_IDLE, cursor as _BaseCursor
from psycopg2.pool import PoolError
from flask import Flask, abort, render_template, request, url_for
from jinja2.ext import Extension
from werkzeug.utils import safe_join

app = Flask(__name__)


# ---------------------------------------------------------------------------
# Smaller pages and browser caching
# ---------------------------------------------------------------------------

class _StripIndent(Extension):
    """Drop the leading spaces and tabs of every template line when it is compiled,
    so indentation isn't sent to browsers. A <pre> or <textarea> would lose its
    indentation too."""

    def preprocess(self, source, name, filename=None):
        return re.sub(r"^[ \t]+", "", source, flags=re.M)


# Both apply when a template is compiled, so set them before any page renders.
app.jinja_env.add_extension(_StripIndent)
# No blank line where a {% ... %} tag was. It also drops the newline after a line
# that ends in a tag, so don't rely on that newline to put a space between words.
app.jinja_env.trim_blocks = True

def _static_version(filename: str) -> str:
    """A static file's version: the time it last changed, in hex. As a plain number,
    the ZAP scan (dast.yml) reports it as a leaked timestamp on every page, then crashes."""
    return f"{int(os.path.getmtime(safe_join(app.static_folder, filename))):x}"


@app.url_defaults
def _version_static_urls(endpoint, values):
    """Make url_for() add ?v=<version> to static files, so a changed file gets a new URL."""
    if endpoint == "static":
        values["v"] = _static_version(values["filename"])


@app.after_request
def _cache_static_files(response):
    """Let browsers and Cloudflare keep a static file for a year, but only under its
    own ?v=. Otherwise a visitor could ask for the next release's URL early and
    get today's file cached under it. Other URLs keep Flask's default, no-cache:
    check for a newer file each time."""
    if (request.endpoint == "static" and response.status_code in (200, 304)
            and request.args.get("v") == _static_version(request.view_args["filename"])):
        response.headers["Cache-Control"] = "public, max-age=31536000"
    return response


# ---------------------------------------------------------------------------
# Configuration and constants
# ---------------------------------------------------------------------------

def db_config() -> dict:
    """Return the Postgres connection settings from the environment.

    Keep in sync with db_config() in src/dsv-pipeline/loader.py.

    Read when the connection pool connects, not at import, so tests that never connect
    need no DB settings. DSV_DB_PASSWORD has no default: if it is missing, the
    first connection fails with KeyError instead of using a known password.
    gunicorn.conf.py checks it at startup so a missing password stops the container.
    """
    return {
        "host": os.environ.get("DSV_DB_HOST", "dsv-db"),
        "port": os.environ.get("DSV_DB_PORT", "5432"),
        "dbname": os.environ.get("DSV_DB_NAME", "dinesafe"),
        "user": os.environ.get("DSV_DB_USER", "dinesafe"),
        "password": os.environ["DSV_DB_PASSWORD"],
    }

# Sized to gunicorn.conf.py (1 worker, 4 gthread threads). Connections open on
# demand and stay open. The pool is created lazily on the first query so
# preload_app=True doesn't share connections across fork().
POOL_MAXCONN = 4
_pool: Optional["_ConnectionPool"] = None
_pool_lock = threading.Lock()

# Fallback range start, used only when the DB is unreachable or empty
DATA_START = date(2001, 1, 1)
_QUARTER_MONTHS = {1: (1, 3), 2: (4, 6), 3: (7, 9), 4: (10, 12)}
STATUS_ORDER = {
    "Closed": 0,
    "Conditional Pass": 1,
    "Pass": 2,
}
# CSS class for each status: the card accent (_days.html, search.html) and the
# map pin colour (map_pin, static/map.js).
STATUS_CLASS = {
    "Closed": "status-closed",
    "Conditional Pass": "status-conditional",
    "Pass": "status-pass",
}
SEVERITY_ORDER = {
    "C - Crucial": 0,
    "S - Significant": 1,
    "M - Minor": 2,
}
RECENT_YEARS = 4

# Search: query length cap, shortest word a trigram index can help with,
# most words matched, most results shown per page, and most pins on the map.
SEARCH_MAX_LEN = 100
SEARCH_MIN_TERM = 3
SEARCH_MAX_TERMS = 5
SEARCH_LIMIT = 50
SEARCH_MAP_LIMIT = 1000

_stats_cache = {"data": None, "fetched_at": None, "failed_at": None}
_stats_cache_lock = threading.Lock()
# Under a day, so a daily load's new months reach the nav within the hour.
_STATS_TTL = timedelta(hours=1)
# After the stats query fails, pages use the fallback range for this long,
# instead of each one running the query again while the DB is down or slow.
_STATS_RETRY_AFTER = timedelta(seconds=30)

# Numeric IDs (historical rows) or 18-character IDs (2023 onward). Anything
# else 404s before it reaches the database.
_ESTABLISHMENT_ID_RE = re.compile(r"[A-Za-z0-9]{1,32}")

# C0 and C1 control characters, stripped from search queries. psycopg2 refuses
# a NUL in a parameter (ValueError, so a 500), and none belong in a name.
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")


# ---------------------------------------------------------------------------
# Database access
# ---------------------------------------------------------------------------

class _DictCursor(_BaseCursor):
    """A cursor whose fetchall() and fetchone() return plain dicts keyed by column
    name. Much faster than psycopg2's RealDictCursor."""

    def fetchall(self):
        names = [column.name for column in self.description]
        return [dict(zip(names, row, strict=True)) for row in super().fetchall()]

    def fetchone(self):
        row = super().fetchone()
        if row is None:
            return None
        return dict(zip([column.name for column in self.description], row, strict=True))


class _ConnectionPool:
    """Thread-safe pool that keeps up to ``maxconn`` connections open, idle or in use.

    Used instead of psycopg2.pool.ThreadedConnectionPool, which closes any returned
    connection beyond ``minconn``, opens connections while holding its lock (so a slow
    connect blocks every thread, including /readyz), and fixes connect_timeout per pool.
    Here new connections are opened outside the lock with the caller's timeout.
    """

    def __init__(self, maxconn: int, **dsn_kwargs):
        self.maxconn = maxconn
        self._dsn_kwargs = dsn_kwargs
        self._idle: List = []
        self._size = 0  # idle + checked out
        self._lock = threading.Lock()

    def getconn(self, connect_timeout: int):
        """Return an open connection: a healthy idle one, or a new one."""
        while True:
            with self._lock:
                if self._idle:
                    conn = self._idle.pop()
                elif self._size < self.maxconn:
                    self._size += 1
                    break
                else:
                    raise PoolError("connection pool exhausted")
            if not conn.closed:
                return conn
            self._discard(conn)  # died while idle, e.g. dsv-db restarted

        try:
            conn = psycopg2.connect(**self._dsn_kwargs, connect_timeout=connect_timeout)
        except BaseException:
            with self._lock:
                self._size -= 1
            raise
        try:
            # SELECT-only app: autocommit skips the ROLLBACK otherwise needed on return.
            conn.autocommit = True
        except BaseException:
            self._discard(conn)
            raise
        return conn

    def putconn(self, conn, close: bool = False):
        """Return a connection. Closes it if asked to, or if it isn't clean and idle."""
        if (not close and not conn.closed
                and conn.get_transaction_status() == TRANSACTION_STATUS_IDLE):
            with self._lock:
                self._idle.append(conn)
        else:
            self._discard(conn)

    def discard_idle(self):
        """Close every idle connection. When one turns out dead after a dsv-db
        restart, the rest are too: psycopg2 only notices when one is used."""
        with self._lock:
            idle, self._idle = self._idle, []
        for conn in idle:
            self._discard(conn)

    def _discard(self, conn):
        with self._lock:
            self._size -= 1
        try:
            conn.close()
        except psycopg2.Error:
            pass


def _get_pool() -> _ConnectionPool:
    """Return the pool, creating it lazily in the worker (after fork)."""
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                _pool = _ConnectionPool(POOL_MAXCONN, **db_config())
    return _pool


class _PoolCursor:
    """Cursor wrapper that always returns its connection to the pool, and retries
    a query once if the pooled connection turns out to have died while idle."""

    def __init__(self, pool: _ConnectionPool, connect_timeout: int, cursor_kwargs: dict):
        self._pool = pool
        self._connect_timeout = connect_timeout
        self._cursor_kwargs = cursor_kwargs
        self.conn = None
        self.cur = None
        self._checkout()

    def _checkout(self):
        conn = self._pool.getconn(self._connect_timeout)
        try:
            self.cur = conn.cursor(**self._cursor_kwargs)
        except BaseException:
            self._pool.putconn(conn, close=True)
            raise
        self.conn = conn

    def release(self, close: bool = False):
        """Close the cursor and return the connection. Safe to call more than once."""
        cur, conn = self.cur, self.conn
        self.cur = self.conn = None
        try:
            if cur is not None:
                cur.close()
        except BaseException:
            close = True
            raise
        finally:
            if conn is not None:
                self._pool.putconn(conn, close=close)

    def execute(self, *args, **kwargs):
        try:
            return self.cur.execute(*args, **kwargs)
        except QueryCanceled:
            # statement_timeout: the connection is fine and retrying would double the load.
            raise
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            # Retry only if the connection itself is dead, not on query errors.
            if not self.conn.closed:
                raise
            self.release(close=True)
            # After a dsv-db restart the other idle connections are dead too,
            # so drop them all and retry on a new one.
            self._pool.discard_idle()
            self._checkout()
            return self.cur.execute(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self.cur, name)


@contextmanager
def _db_cursor(connect_timeout: int = 5, **cursor_kwargs):
    """Borrow a pooled connection and open a cursor, returning the connection on exit."""
    cursor = _PoolCursor(_get_pool(), connect_timeout, cursor_kwargs)
    try:
        yield cursor
    finally:
        cursor.release()


# Every column _days.html renders, plus the map's coordinates, for the
# date-range and per-establishment fetches.
_INSPECTION_SELECT = (
    "SELECT inspection_date, establishment_status, action, infraction_details,"
    "       establishment_name, establishment_address, establishment_type,"
    "       street, unit, postal_code, latitude, longitude,"
    "       outcome, outcome_date, amount_fined,"
    "       establishment_id, severity,"
    "       infraction_category"
    " FROM inspections"
)


def _fetch_inspections(start: date, end: date) -> List[Dict]:
    """Fetch inspection rows between start and end (inclusive)."""
    with _db_cursor(cursor_factory=_DictCursor) as cur:
        cur.execute(
            _INSPECTION_SELECT + " WHERE inspection_date BETWEEN %s AND %s",
            (start, end),
        )
        return cur.fetchall()


def _fetch_establishment(establishment_id: str) -> List[Dict]:
    """Fetch every row for one establishment, in any order."""
    with _db_cursor(cursor_factory=_DictCursor) as cur:
        cur.execute(
            _INSPECTION_SELECT + " WHERE establishment_id = %s",
            (establishment_id,),
        )
        return cur.fetchall()


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------

# One per search word: the word is in the name or the address.
_SEARCH_MATCH = sql.SQL("(establishment_name ILIKE %s OR establishment_address ILIKE %s)")

# How many establishments match, for the heading, when the page query returns
# no rows to read the total from (a page past the end).
_SEARCH_COUNT_QUERY = sql.SQL(
    "SELECT COUNT(DISTINCT establishment_id) AS total FROM establishment_search WHERE {match}"
)

# The matching establishments. The page and map queries both start with this,
# so they see the same matches. establishment_search (migrations/007) has one
# row for each name and address an establishment has had, and the latest_*
# columns are the same on all of them, so any of its matching rows will do.
_SEARCH_MATCHES = sql.SQL("""
WITH matches AS (
    SELECT DISTINCT ON (establishment_id)
           establishment_id, latest_name AS establishment_name,
           latest_street AS street, latest_unit AS unit,
           latest_status AS establishment_status, last_inspected,
           inspection_count, first_inspected, establishment_type,
           latitude, longitude
    FROM establishment_search
    WHERE {match}
)""")

# Results order, for the list and the map: names starting with the first word
# first, then the most recently inspected, then name and ID so the order is
# stable.
_SEARCH_RANK = sql.SQL(
    "COALESCE(establishment_name ILIKE %s, false) DESC,"
    " last_inspected DESC, establishment_name, establishment_id"
)

# One page of results. Each row also carries total, every match counted before
# LIMIT, so the heading needs no separate count query.
_SEARCH_QUERY = sql.SQL("""{matches}
SELECT establishment_id, establishment_name, street, unit, establishment_status,
       last_inspected, inspection_count, first_inspected, establishment_type,
       COUNT(*) OVER () AS total
FROM matches
ORDER BY {rank}
LIMIT %s OFFSET %s
""")


# Every matching establishment with coordinates, for the map.
_SEARCH_MAP_QUERY = sql.SQL("""{matches}
SELECT establishment_id, establishment_name, street, unit, establishment_status,
       last_inspected, latitude, longitude
FROM matches
WHERE latitude IS NOT NULL
ORDER BY {rank}
LIMIT %s
""")


def clean_query(raw: Optional[str]) -> str:
    """The ?q= search text: control characters turned into spaces, trimmed,
    and cut to SEARCH_MAX_LEN. Trimmed again after the cut, so it never ends
    in a space."""
    return _CONTROL_CHARS_RE.sub(" ", raw or "").strip()[:SEARCH_MAX_LEN].rstrip()


def search_terms(raw: Optional[str]) -> List[str]:
    """Split a search query into the words to match.

    Lowercases, caps the query at SEARCH_MAX_LEN characters, drops duplicate
    words and words shorter than SEARCH_MIN_TERM (a trigram index can't help
    with them), and keeps at most SEARCH_MAX_TERMS words, in query order.
    """
    terms: List[str] = []
    for word in (raw or "")[:SEARCH_MAX_LEN].lower().split():
        if len(word) >= SEARCH_MIN_TERM and word not in terms:
            terms.append(word)
    return terms[:SEARCH_MAX_TERMS]


def like_pattern(term: str, prefix: bool = False) -> str:
    """Return an ILIKE pattern for term: anywhere, or with prefix, at the start.

    Escapes LIKE's own wildcards and escape character, so they match literally.
    """
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"{escaped}%" if prefix else f"%{escaped}%"


def _search_match(terms: List[str]) -> Tuple[sql.Composed, List]:
    """The WHERE clause for terms (the constant _SEARCH_MATCH once per term) and its params."""
    match = sql.SQL(" AND ").join([_SEARCH_MATCH] * len(terms))
    params: List = []
    for term in terms:
        pattern = like_pattern(term)
        params += [pattern, pattern]
    return match, params


def search_count_query(terms: List[str]) -> Tuple[sql.Composed, List]:
    """Build the SQL and parameters counting the establishments that match terms."""
    match, params = _search_match(terms)
    return _SEARCH_COUNT_QUERY.format(match=match), params


def _ranked_search(template: sql.Composable, terms: List[str], *tail) -> Tuple[sql.Composed, List]:
    """Fill template's {matches} and {rank}; return it with params for terms, rank and tail.

    The rank parameter (the first term as a prefix) comes right after the
    match parameters, so the page and map queries stay on the same rows.
    """
    match, params = _search_match(terms)
    params += [like_pattern(terms[0], prefix=True), *tail]
    return template.format(matches=_SEARCH_MATCHES.format(match=match), rank=_SEARCH_RANK), params


def search_query(terms: List[str], page: int = 1) -> Tuple[sql.Composed, List]:
    """Build the search SQL and its parameters for one page of results.

    The SQL repeats the constant _SEARCH_MATCH once per term; the terms, the
    page size and the offset travel only as parameters.
    """
    return _ranked_search(_SEARCH_QUERY, terms, SEARCH_LIMIT, (page - 1) * SEARCH_LIMIT)


def search_map_query(terms: List[str]) -> Tuple[sql.Composed, List]:
    """Build the map SQL and its parameters: up to SEARCH_MAP_LIMIT located matches."""
    return _ranked_search(_SEARCH_MAP_QUERY, terms, SEARCH_MAP_LIMIT)


def street_line(row: Dict) -> str:
    """A row's street and unit, like "123 Queen St W Unit 2", skipping empty parts."""
    return " ".join(part for part in (row.get("street"), row.get("unit")) if part)


def map_pin(row: Dict) -> Dict:
    """One map pin for static/map.js: where, what the popup card shows, and its link."""
    return {
        "lat": row["latitude"],
        "lng": row["longitude"],
        "name": row["establishment_name"] or "—",
        "addr": street_line(row),
        "status": row["establishment_status"],
        "cls": STATUS_CLASS.get(row["establishment_status"], ""),
        "last": longdate(row["last_inspected"]) if row["last_inspected"] else "—",
        "url": url_for("establishment", establishment_id=row["establishment_id"]),
    }


def page_count(total: int) -> int:
    """Number of SEARCH_LIMIT-sized pages that hold total results."""
    return -(-total // SEARCH_LIMIT)


def parse_page(raw: Optional[str]) -> int:
    """Return the page number in raw, or 1 if it is missing, 0, or not plain ASCII digits."""
    raw = raw or ""
    if not (raw.isascii() and raw.isdigit()):
        return 1
    try:
        return int(raw) or 1
    except ValueError:  # longer than sys.get_int_max_str_digits()
        return 1


def page_window(page: int, pages: int) -> List[Optional[int]]:
    """Page numbers for the pager: the first, the last, and page's neighbours.

    None marks a gap of two or more pages; a gap of one page shows that page.
    """
    shown = sorted(p for p in {1, page - 1, page, page + 1, pages} if 1 <= p <= pages)
    window: List[Optional[int]] = []
    for p in shown:
        if window and p - window[-1] == 2:
            window.append(p - 1)
        elif window and p - window[-1] > 2:
            window.append(None)
        window.append(p)
    return window


def _search_establishments(terms: List[str], page: int) -> Tuple[int, List[Dict], List[Dict]]:
    """Return how many establishments match every term, the page's rows, best
    first, and the map's rows.

    Runs the page query first and reads the total from its rows. Then runs
    the map query only on page 1 with matches (map.js keeps page 1's pins),
    and the count query only when a later page has no rows (past the end).
    """
    with _db_cursor(cursor_factory=_DictCursor) as cur:
        rows = []
        # An OFFSET past Postgres' bigint is an error: such a page is past the
        # end anyway, so skip straight to the count.
        if (page - 1) * SEARCH_LIMIT <= 2**63 - 1:
            cur.execute(*search_query(terms, page))
            rows = cur.fetchall()
        if rows:
            pins = []
            if page == 1:
                cur.execute(*search_map_query(terms))
                pins = cur.fetchall()
            return rows[0]["total"], rows, pins
        if page == 1:
            return 0, [], []
        cur.execute(*search_count_query(terms))
        return cur.fetchone()["total"], [], []


# ---------------------------------------------------------------------------
# Home stats cache
# ---------------------------------------------------------------------------

def _cached_stats(now: datetime):
    """Return cached stats if still fresh, else None."""
    fetched_at = _stats_cache["fetched_at"]
    if fetched_at is not None and now - fetched_at <= _STATS_TTL:
        return _stats_cache["data"]
    return None


def _get_home_stats() -> Optional[Dict]:
    """Return the home stats, or None when the DB is unreachable or a date is unreadable."""
    now = datetime.now()
    cached = _cached_stats(now)
    if cached is not None:
        return cached

    # Serialize cache fills so concurrent gthread workers don't stampede the DB.
    with _stats_cache_lock:
        cached = _cached_stats(now)
        if cached is not None:
            return cached
        # The pages that waited behind a failed query don't run it again.
        failed_at = _stats_cache["failed_at"]
        if failed_at is not None and now - failed_at < _STATS_RETRY_AFTER:
            return None

        try:
            with _db_cursor() as cur:
                # establishment_search is much smaller than inspections. It repeats an
                # establishment's totals on each of its rows, so take them once each.
                # An inspection is an (establishment, date) pair: recent rows have
                # no inspection_id. The Grafana dashboard counts the same way.
                cur.execute(
                    "SELECT COALESCE(SUM(inspection_count), 0), MIN(first_inspected), MAX(last_inspected)"
                    " FROM (SELECT DISTINCT establishment_id, inspection_count, first_inspected, last_inspected"
                    " FROM establishment_search) v"
                )
                total, min_date, max_date = cur.fetchone()
        except (psycopg2.Error, ValueError):  # ValueError: a date Python can't hold
            _stats_cache["failed_at"] = datetime.now()
            return None

        # Clip to today: a future-dated row upstream must not become the
        # default quarter or stretch the year count.
        if max_date is not None:
            max_date = min(max_date, date.today())

        years_of_data = 0
        if min_date is not None and max_date is not None:
            years_of_data = max_date.year - min_date.year + 1

        stats = {
            "total_inspections": total, "years_of_data": years_of_data,
            "min_date": min_date, "max_date": max_date,
        }
        # Empty table means the first seed hasn't committed yet; don't cache it.
        if total:
            _stats_cache["data"] = stats
            _stats_cache["fetched_at"] = now
        return stats


def get_data_range() -> Tuple[date, date]:
    """Get the first and last inspection dates loaded in the database.

    Uses the cached home stats query. Falls back to DATA_START..today when the
    DB is unreachable (retried after _STATS_RETRY_AFTER) or empty.

    Returns:
        A tuple of (first_date, last_date).
    """
    stats = _get_home_stats()
    if stats is None or stats["min_date"] is None:
        return DATA_START, date.today()
    return stats["min_date"], stats["max_date"]


# ---------------------------------------------------------------------------
# Year / quarter / month helpers
# ---------------------------------------------------------------------------

def quarter_of(month: int) -> int:
    """Get the quarter number (1-4) containing a month (1-12)."""
    return (month - 1) // 3 + 1


def _month_end(year: int, month: int) -> date:
    """Return the last day of the given month."""
    return date(year, month, calendar.monthrange(year, month)[1])


def get_valid_years(first: date, last: date) -> List[int]:
    """Get all years from the first to the last inspection date.

    Returns:
        A list of years for which DineSafe data is available.
    """
    return list(range(first.year, last.year + 1))


def get_valid_quarters(year: int, first: date, last: date) -> List[int]:
    """Get valid quarters for a given year based on data availability.

    The first and last years are trimmed to the quarters that contain the
    first and last inspection dates. Other years have all four quarters.

    Args:
        year: The calendar year to query.
        first: The first inspection date in the database.
        last: The last inspection date in the database.

    Returns:
        A list of valid quarter numbers (1-4) for the given year.
    """
    lo = quarter_of(first.month) if year == first.year else 1
    hi = quarter_of(last.month) if year == last.year else 4
    return list(range(lo, hi + 1))


def get_quarter_bounds(year: int, q: int, first: date) -> Tuple[date, date]:
    """Get the start and end dates for a given year and quarter.

    The returned dates are clipped to the first inspection date and today.

    Args:
        year: The calendar year (e.g., 2023).
        q: The quarter number (1-4, where 1 = Q1 Jan-Mar, 4 = Q4 Oct-Dec).
        first: The first inspection date in the database.

    Returns:
        A tuple of (start_date, end_date) for the quarter, clipped to valid range.
    """
    month_start, month_end = _QUARTER_MONTHS[q]
    start = date(year, month_start, 1)
    end = _month_end(year, month_end)
    return max(start, first), min(end, date.today())


def get_quarter_months(year: int, q: int, first: date) -> List[Tuple[date, date]]:
    """Split a quarter into per-month (start, end) ranges, newest first.

    Each range is clipped to the quarter bounds from get_quarter_bounds.
    """
    start, end = get_quarter_bounds(year, q, first)
    months = []
    for m in range(end.month, start.month - 1, -1):
        months.append((max(date(year, m, 1), start), min(_month_end(year, m), end)))
    return months


def get_adjacent_quarters(
    year: int, q: int, first: date, last: date
) -> Tuple[Optional[Tuple[int, int]], Optional[Tuple[int, int]]]:
    """Get the (year, quarter) before and after the given quarter.

    Either side is None when it falls outside the quarters with data.

    Returns:
        A tuple of (previous, next), each a (year, quarter) pair or None.
    """
    prev = (year, q - 1) if q > 1 else (year - 1, 4)
    nxt = (year, q + 1) if q < 4 else (year + 1, 1)
    first_q = (first.year, quarter_of(first.month))
    last_q = (last.year, quarter_of(last.month))
    return (prev if prev >= first_q else None, nxt if nxt <= last_q else None)


# ---------------------------------------------------------------------------
# Request argument parsing
# ---------------------------------------------------------------------------

def parse_year_quarter(args: Dict[str, str], first: date, last: date) -> Tuple[int, int]:
    """Parse and validate year and quarter from request arguments.

    Handles invalid or missing values by defaulting to the latest year/quarter
    with data. Invalid values (out of range, non-integer) are silently replaced
    with defaults.

    Args:
        args: Dictionary of request arguments (typically from Flask request.args).
        first: The first inspection date in the database.
        last: The last inspection date in the database.

    Returns:
        A tuple of (year, quarter) with validated values.
    """
    # Default to the latest year with data, then its latest valid quarter
    year = _pick(args, "year", get_valid_years(first, last))
    q = _pick(args, "q", get_valid_quarters(year, first, last))
    return year, q


def _pick(args: Dict[str, str], key: str, valid: List[int]) -> int:
    """Return int(args[key]) if it is in valid, else the last valid value."""
    try:
        value = int(args[key])
    except (KeyError, ValueError, TypeError):
        return valid[-1]
    return value if value in valid else valid[-1]


# ---------------------------------------------------------------------------
# Inspection grouping and sorting
# ---------------------------------------------------------------------------

def _rows_by_date(rows: List[Dict]) -> Dict[date, List[Dict]]:
    """Bucket rows by their inspection_date."""
    by_date = collections.defaultdict(list)
    for row in rows:
        by_date[row["inspection_date"]].append(row)
    return by_date


def build_days(rows: List[Dict], start: date, end: date) -> List[Tuple[date, List[Dict]]]:
    """Group inspections by date and establishment, newest date first.

    Creates one entry for every date in the range, even if no inspections occurred
    on that date. Establishments on the same date are sorted by status.

    Args:
        rows: List of inspection record dictionaries with "inspection_date" key.
        start: The earliest date to include.
        end: The latest date to include (search is inclusive).

    Returns:
        A list of (date, inspections) tuples ordered from end to start (newest first).
        Each tuple contains a date and a status-sorted list of establishments for that date.
    """
    by_date = _rows_by_date(rows)

    days = []
    d = end
    while d >= start:
        days.append((d, sort_rows(group_establishments(by_date.get(d, [])))))
        d -= timedelta(days=1)
    return days


def build_history(rows: List[Dict]) -> List[Tuple[date, List[Dict]]]:
    """Group one establishment's rows into one entry per inspection, newest first.

    Same shape as build_days, so _days.html renders it, but with only the
    dates that have an inspection.

    Args:
        rows: Every row for a single establishment.

    Returns:
        A list of (date, [establishment]) tuples ordered newest first. Each
        list holds the one grouped establishment from group_establishments.
    """
    by_date = _rows_by_date(rows)
    return [(d, group_establishments(by_date[d])) for d in sorted(by_date, reverse=True)]


def has_position(row: Dict) -> bool:
    """True if a row's coordinates are a real position: not empty, NaN or
    infinity. The same rule as in migrations/007."""
    lat, lng = row.get("latitude"), row.get("longitude")
    return lat is not None and lng is not None and math.isfinite(lat) and math.isfinite(lng)


def establishment_pin(rows: List[Dict]) -> Optional[Dict]:
    """The map pin for one establishment's rows: its newest row with
    coordinates, or None when no row has them."""
    located = [r for r in rows if has_position(r)]
    if not located:
        return None
    newest = max(located, key=lambda r: r["inspection_date"])
    return map_pin({**newest, "last_inspected": newest["inspection_date"]})


def group_establishments(rows: List[Dict]) -> List[Dict]:
    """Group one day's infraction rows into one entry per establishment.

    The dataset has one row per infraction; an establishment's rows on a given
    date form a single inspection with a single status. Rows with no
    infraction details (clean passes) contribute no infractions.

    Args:
        rows: Inspection record dictionaries for a single date.

    Returns:
        A list of establishment dicts in input order. Each has the
        establishment fields plus:

        - "infractions": sorted most severe first, then by category and
          details for a stable order.
        - "severity_counts": a Counter of those infractions by severity.
        - "infraction_groups": those infractions grouped by severity and
          category, in the same order.
    """
    def category_key(r):
        return (
            SEVERITY_ORDER.get(r.get("severity"), 3),
            r.get("severity") or "",
            r.get("infraction_category") or "",
        )

    groups = {}
    for row in rows:
        group = groups.setdefault(row["establishment_id"], {**row, "infractions": []})
        if row.get("infraction_details"):
            group["infractions"].append(row)
    for group in groups.values():
        group["infractions"].sort(key=lambda r: category_key(r) + (r.get("infraction_details") or "",))
        group["severity_counts"] = collections.Counter(r.get("severity") for r in group["infractions"])
        # Sorted by category_key first, so groupby sees each pair contiguously.
        group["infraction_groups"] = [
            {"severity": severity, "category": category, "infractions": list(items)}
            for (_, severity, category), items in itertools.groupby(group["infractions"], key=category_key)
        ]
    return list(groups.values())


def sort_rows(rows: List[Dict]) -> List[Dict]:
    """Sort inspection records by establishment status.

    Uses STATUS_ORDER to rank inspections from most to least severe.
    Unknown status values are sorted to the end (order value 5). Ties are
    broken by name then address so the order is stable across page loads.

    Args:
        rows: List of inspection record dictionaries.

    Returns:
        The same list sorted by status in ascending order (most severe first).
    """
    return sorted(rows, key=lambda r: (
        STATUS_ORDER.get(r.get("establishment_status"), 5),
        r.get("establishment_name") or "",
        r.get("establishment_address") or "",
    ))


# ---------------------------------------------------------------------------
# Template globals
# ---------------------------------------------------------------------------

def _read_version() -> str:
    try:
        with open(os.path.join(os.path.dirname(__file__), "VERSION.txt"), "r") as f:
            return f.read().strip()
    except Exception:
        return "0.0.0"


_VERSION = _read_version()


@app.context_processor
def inject_globals():
    """Inject global variables into all templates."""
    first, last = get_data_range()
    years = get_valid_years(first, last)
    year_quarters = [
        (y, get_valid_quarters(y, first, last))
        for y in sorted(years, reverse=True)
    ]
    recent, archive = year_quarters[:RECENT_YEARS], year_quarters[RECENT_YEARS:]
    return {
        "current_year": date.today().year,
        "version": _VERSION,
        "recent_year_quarters": recent,
        "archive_year_quarters": archive,
        # index() overrides these; other pages have no quarter to highlight.
        "selected_year": None,
        "selected_q": None,
    }


# Constants, as globals so imported macros (_search.html) see them too.
app.jinja_env.globals.update(
    status_class=STATUS_CLASS,
    search_min_term=SEARCH_MIN_TERM,
    search_max_len=SEARCH_MAX_LEN,
)


def longdate(d: date) -> str:
    """Format d like "October 3, 2026"."""
    return d.strftime("%B %-d, %Y")


app.jinja_env.filters["longdate"] = longdate
app.jinja_env.filters["street_line"] = street_line


# ---------------------------------------------------------------------------
# Page routes
# ---------------------------------------------------------------------------

@app.route("/")
def home():
    return render_template("home.html", stats=_get_home_stats())


@app.route("/inspections")
def index():
    """Render the main inspection visualization page.

    Renders one collapsible section per month of the requested year/quarter.
    Only the latest month's inspections are queried and rendered; older
    months are fetched from inspections_month when first expanded.

    Query Parameters:
        year (optional): The calendar year to display (defaults to current year).
        q (optional): The quarter to display (defaults to the latest valid quarter).

    Returns:
        Rendered HTML template with the latest month's inspections grouped by date.
    """
    first, last = get_data_range()
    year, q = parse_year_quarter(request.args, first, last)
    months = get_quarter_months(year, q, first)
    start, end = get_quarter_bounds(year, q, first)
    latest_start, latest_end = months[0]
    rows = _fetch_inspections(latest_start, latest_end)
    prev_q, next_q = get_adjacent_quarters(year, q, first, last)

    return render_template(
        "index.html",
        days=build_days(rows, latest_start, latest_end),
        months=months,
        start=start,
        end=end,
        prev_q=prev_q,
        next_q=next_q,
        selected_year=year,
        selected_q=q,
    )


@app.route("/inspections/month")
def inspections_month():
    """Render one month's day boxes as an HTML fragment.

    Query Parameters:
        year: The calendar year.
        m: The month number (1-12).

    Returns:
        The day boxes for that month, or 404 if the month is malformed or
        outside the data range.
    """
    try:
        year, m = int(request.args["year"]), int(request.args["m"])
    except (KeyError, ValueError):
        abort(404)
    first, last = get_data_range()
    q = quarter_of(m)
    if year not in get_valid_years(first, last) or q not in get_valid_quarters(year, first, last):
        abort(404)
    months = {s.month: (s, e) for s, e in get_quarter_months(year, q, first)}
    if m not in months:
        abort(404)
    start, end = months[m]
    rows = _fetch_inspections(start, end)
    return render_template("_days.html", days=build_days(rows, start, end))


@app.route("/establishment/<establishment_id>")
def establishment(establishment_id):
    """Render every inspection for one establishment, newest first.

    Returns:
        The history page, or 404 if the ID is malformed (checked before any
        query) or has no dated rows.
    """
    if not _ESTABLISHMENT_ID_RE.fullmatch(establishment_id):
        abort(404)
    # A row with no inspection_date can't be placed in the history.
    rows = [r for r in _fetch_establishment(establishment_id) if r["inspection_date"] is not None]
    if not rows:
        abort(404)
    days = build_history(rows)
    pin = establishment_pin(rows)
    # Opened from the search results: link back to the same query and page.
    # The target is always /search, never a user URL.
    q = clean_query(request.args.get("q"))
    back_url = url_for("search", q=q, page=parse_page(request.args.get("page"))) if q else None
    return render_template(
        "establishment.html", est=days[0][1][0], days=days, map_pins=[pin] if pin else [],
        back_url=back_url,
    )


@app.route("/search")
def search():
    """Render restaurant search results for ?q=, SEARCH_LIMIT per ?page=.

    Queries the database only when q has a word of SEARCH_MIN_TERM or more
    characters; otherwise the page shows a hint.
    """
    q = clean_query(request.args.get("q"))
    terms = search_terms(q)
    page = parse_page(request.args.get("page"))
    total, results, pins = _search_establishments(terms, page) if terms else (0, [], [])
    pages = page_count(total)
    return render_template(
        "search.html",
        q=q,
        terms=terms,
        total=total,
        results=results,
        page=page,
        pages=pages,
        window=page_window(page, pages),
        map_pins=[map_pin(r) for r in pins],
    )


@app.route("/dashboard")
def dashboard():
    """Render the Grafana dashboard iframe page."""
    return render_template("dashboard.html")


@app.route("/info")
def info():
    """Render the information page about DineSafe and the dataset."""
    return render_template("info.html", stats=_get_home_stats())


# ---------------------------------------------------------------------------
# Error pages
# ---------------------------------------------------------------------------

@app.errorhandler(404)
def not_found(_error):
    """Render the site-styled 404 page instead of Werkzeug's default."""
    return render_template(
        "error.html",
        heading="Page not found",
        message="The page you're looking for doesn't exist or has moved.",
    ), 404


@app.errorhandler(500)
def server_error(_error):
    """Render the site-styled 500 page instead of Werkzeug's default."""
    return render_template(
        "error.html",
        heading="Something went wrong",
        message="The server hit an error loading this page. Please try again in a moment.",
    ), 500


# ---------------------------------------------------------------------------
# Health checks
# ---------------------------------------------------------------------------

@app.route("/healthz")
def healthz():
    return "ok", 200


@app.route("/readyz")
def readyz():
    try:
        with _db_cursor(connect_timeout=1) as cur:
            cur.execute("SELECT 1")
        return "ok", 200
    except Exception:
        return "db unreachable", 503
