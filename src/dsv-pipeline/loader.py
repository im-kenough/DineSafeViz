"""DineSafe data loader: transforms and the seed and refresh SQL.

pipeline.py downloads the raw-zone files into a temp directory, then calls
seed() or refresh() with their paths. bulk_insert() sorts each CSV by date, so
memory holds one file's finished COPY lines. Neither commits: pipeline.py records
the load in load_log and commits once, so the data and its log row land
together.
"""

import collections
import csv
import io
import itertools
import os
import re
from typing import NamedTuple

import psycopg2

from data import DataError
from dinesafe_csv import HISTORICAL_COLUMN_MAP, RECENT_COLUMN_MAP, csv_encoding, open_csv

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def db_config() -> dict:
    """Return the Postgres connection settings from the environment.

    Keep in sync with db_config() in src/dsv-app/app.py.

    Read when the pipeline connects, not at import, so tests that never connect
    need no DB settings. DSV_DB_PASSWORD has no default: if it is missing, the
    first connection fails with KeyError instead of using a known password.
    """
    return {
        "host": os.environ.get("DSV_DB_HOST", "dsv-db"),
        "port": os.environ.get("DSV_DB_PORT", "5432"),
        "dbname": os.environ.get("DSV_DB_NAME", "dinesafe"),
        "user": os.environ.get("DSV_DB_USER", "dinesafe"),
        "password": os.environ["DSV_DB_PASSWORD"],
    }

# Rows per COPY. Bounds memory; the whole load is still one transaction.
COPY_BATCH = 10000

# refresh stops if it would delete more than this many times the rows in the
# recent CSV. The two are normally about equal; far more means the cutoff
# reached into the history, for example from one mistyped date upstream.
# check_history_is_replaced uses the same ratio for the historical rows alone.
MAX_DELETE_RATIO = 2

# A load also stops if more rows than this, about five days of inspections,
# would go missing on days that the recent CSV doesn't cover.
MAX_LOST_ROWS = 500

# A seed stops if a year with at least this many rows loses more than half.
MIN_YEAR_ROWS = 1000

# Column order for COPY into the inspections table (excludes serial `id`)
INSPECTIONS_COLUMNS = [
    "establishment_id",
    "inspection_id",
    "establishment_name",
    "establishment_type",
    "establishment_address",
    "infraction_details",
    "infraction_category",
    "inspection_date",
    "severity",
    "action",
    "outcome",
    "outcome_date",
    "amount_fined",
    "latitude",
    "longitude",
    "unique_id",
    "establishment_status",
    "min_inspections_per_year",
    "street",
    "unit",
    "postal_code",
]


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def normalize(value):
    """Convert the string 'None' and empty strings to Python None."""
    if value in ("None", ""):
        return None
    return value


# Recent-feed addresses end in a postal code or the literal "None".
_POSTAL_RE = re.compile(r"^(?P<rest>.*) (?:(?P<postal>[A-Z]\d[A-Z] \w+)|None)$")
# A unit starts at the first "Word-" token (Unit-, Bldg-, Flr-, Rm-, ...).
# Units without a marker can't be told apart from the street, so they stay in it.
_UNIT_RE = re.compile(r"^(?P<street>[^,]*?),? (?P<unit>[A-Za-z]+-.*)$")


def split_address(address):
    """Split a DineSafe address into (street, unit, postal_code).

    Handles the recent "{street} {unit} {postal}" format (with "None" for
    missing parts) and the historical "{street}, {unit}" format.
    """
    if address is None:
        return None, None, None
    m = _POSTAL_RE.match(address)
    street, postal = (m["rest"], m["postal"]) if m else (address, None)
    street = street.removesuffix(" None")
    u = _UNIT_RE.match(street)
    if u:
        return u["street"], u["unit"], postal
    street, _, unit = street.partition(", ")
    return street, unit or None, postal


_DATE_RE = re.compile(r"(19|20)[0-9]{2}-[0-9]{2}-[0-9]{2}")


def normalize_date(value):
    """Return an inspection_date string as ISO YYYY-MM-DD, or raise DataError.

    Every DineSafe CSV uses YYYY-MM-DD except dinesafe_hist_2023.csv, which
    uses MM/DD/YYYY. Converting to one format keeps string comparisons
    (cutoffs, sorting) correct regardless of source file. Postgres accepts
    years past 9999, but the app can't read them back, so any other shape
    stops the load.
    """
    if value is None:
        return None
    iso = value
    if value.count("/") == 2:
        month, day, year = value.split("/")
        iso = f"{year}-{month.zfill(2)}-{day.zfill(2)}"
    if not _DATE_RE.fullmatch(iso):
        raise DataError(f"unexpected inspection date: {value!r}")
    return iso


def exclude_on_or_after(rows, cutoff, left_out):
    """Yield rows whose inspection_date is before cutoff (None dates are kept).
    Counts the others in left_out, a Counter, by date."""
    for r in rows:
        if r["inspection_date"] is None or r["inspection_date"] < cutoff:
            yield r
        else:
            left_out[r["inspection_date"]] += 1


def drop_old_id_duplicates(rows, keys):
    """Drop recent rows filed under an old establishment ID when the same
    inspection is also listed under the new ID.

    Between Nov 2023 and Nov 2025 the recent feed lists some inspections twice:
    once under the old numeric estId and once under the new estId, whose
    oldEstId points back to the old one. Keeping both double-counts them.
    keys holds the (old ID, date) pairs listed under a new ID; scan_recent
    collects them in a first pass, so this pass can stream.
    """
    return (r for r in rows if (r["establishment_id"], r["inspection_date"]) not in keys)


def map_row(row, column_map):
    """Map a CSV row dict to the unified inspections schema using the given column map."""
    mapped = {col: None for col in INSPECTIONS_COLUMNS}
    for csv_col, db_col in column_map.items():
        mapped[db_col] = normalize(row.get(csv_col))
    mapped["inspection_date"] = normalize_date(mapped["inspection_date"])
    mapped["street"], mapped["unit"], mapped["postal_code"] = split_address(mapped["establishment_address"])
    return mapped


# ---------------------------------------------------------------------------
# Database utilities
# ---------------------------------------------------------------------------


def get_connection():
    """Return a psycopg2 connection using db_config()."""
    try:
        config = db_config()
    except KeyError as e:
        raise DataError(f"{e.args[0]} isn't set") from e
    return psycopg2.connect(**config)


def is_empty(conn):
    """Return True if the inspections table has zero rows."""
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM inspections LIMIT 1")
        return cur.fetchone() is None


def _copy_escape(value):
    """Escape a value for COPY's text format: double backslashes, which COPY
    reads as escapes, and turn tabs, carriage returns, and newlines into
    spaces. Chained replace() is several times faster here than
    str.translate with a dict table, which runs once per field per row.
    """
    return value.replace("\\", "\\\\").replace("\t", " ").replace("\r", " ").replace("\n", " ")


def bulk_insert(conn, rows):
    """Insert mapped row dicts into inspections via COPY, COPY_BATCH at a time,
    in inspection_date order.

    The order puts each month's rows next to each other on disk, so
    /inspections reads few pages. Takes any iterable, and turns each row into
    a tab-separated line in COPY's text format as it arrives: sorting lines
    takes far less memory than sorting dicts. None values become \\N (the null
    marker), and the rest go through _copy_escape. Returns the row count.
    """
    lines = [
        "\t".join(
            "\\N" if row[col] is None else _copy_escape(str(row[col]))
            for col in INSPECTIONS_COLUMNS
        ) + "\n"
        for row in rows
    ]
    # Rows with the same date keep the CSV's order. \N sorts after every date.
    date_field = INSPECTIONS_COLUMNS.index("inspection_date")
    lines.sort(key=lambda line: line.split("\t", date_field + 1)[date_field])
    with conn.cursor() as cur:
        for batch in itertools.batched(lines, COPY_BATCH, strict=False):
            cur.copy_from(io.StringIO("".join(batch)), "inspections", columns=INSPECTIONS_COLUMNS)
    return len(lines)


# ---------------------------------------------------------------------------
# Seed and refresh — called by pipeline.py, which commits
# ---------------------------------------------------------------------------


def _read_csv_rows(csv_path, column_map, encoding=None):
    """Yield mapped rows from a DineSafe CSV file, one at a time."""
    with open_csv(csv_path, encoding) as f:
        for r in csv.DictReader(f):
            yield map_row(r, column_map)


def _insert_historical_csv(conn, csv_path, cutoff, left_out, encoding=None):
    """Stream one historical CSV file into inspections. Counts the rows it
    leaves out in left_out, by date. encoding None means detect it.

    Drops rows on or after cutoff: newer historical archives now extend into
    the recent CSV's date window (for example a 2023 historical file
    alongside a recent feed that also starts in 2023), and inserting both
    would double-count the overlapping inspections.
    """
    rows = _read_csv_rows(csv_path, HISTORICAL_COLUMN_MAP, encoding)
    inserted = bulk_insert(conn, exclude_on_or_after(rows, cutoff, left_out))
    print(f"  Loaded {os.path.basename(csv_path)}: {inserted} rows")
    return inserted


class RecentScan(NamedTuple):
    """What the insert pass over the recent CSV needs from the first pass."""
    encoding: str
    cutoff: str   # earliest inspection_date
    dates: collections.Counter  # rows per inspection_date
    keys: set     # (old ID, date) pairs that drop_old_id_duplicates drops
    total: int    # row count


# The recent CSV's header for each column scan_recent reads.
_RECENT_HEADER = {db_col: csv_col for csv_col, db_col in RECENT_COLUMN_MAP.items()}


def scan_recent(csv_path, encoding=None):
    """First pass over the recent CSV, so the insert pass can stream. Reads
    only the four columns it needs, rather than mapping whole rows.
    encoding None means detect it."""
    print(f"Reading recent data from {csv_path} ...")
    if encoding is None:
        encoding = csv_encoding(csv_path)
    est_col, old_col, date_col, address_col = (_RECENT_HEADER[c] for c in (
        "establishment_id", "old_establishment_id", "inspection_date", "establishment_address"))
    dates, keys, total, unparsed = collections.Counter(), set(), 0, 0
    with open_csv(csv_path, encoding) as f:
        for r in csv.DictReader(f):
            total += 1
            date = normalize_date(normalize(r.get(date_col)))
            if date is not None:
                dates[date] += 1
            old_id = normalize(r.get(old_col))
            if old_id and old_id != normalize(r.get(est_col)):
                keys.add((old_id, date))
            address = normalize(r.get(address_col))
            unparsed += bool(address) and not _POSTAL_RE.match(address)
    if not dates:
        raise DataError(f"{csv_path} has no inspection dates")
    # Non-zero means the upstream address format changed; the raw address is kept in street.
    print(f"  Unparsed recent addresses: {unparsed}")
    return RecentScan(encoding, min(dates), dates, keys, total)


def check_history_is_replaced(historical_rows, last_date, scan):
    """Raise DataError if the recent CSV doesn't put back about as many rows as
    it pushes out of the history.

    historical_rows is how many historical rows fall on or after the cutoff,
    and last_date is the newest of their dates. The recent CSV should cover
    those same days. If it has far fewer rows there, its earliest date is a
    mistake, and those years would vanish from the site.
    """
    replaced = sum(rows for date, rows in scan.dates.items() if date <= last_date)
    if historical_rows > MAX_DELETE_RATIO * replaced:
        raise DataError(
            f"the load would drop {historical_rows} historical rows, but the recent CSV has only "
            f"{replaced} for the same days. Its earliest date, {scan.cutoff}, is probably wrong "
            "upstream. Nothing was changed."
        )


def check_days_are_replaced(dropped, scan):
    """Raise DataError if the load would remove rows from days that the recent
    CSV doesn't cover. dropped maps each date to the rows to remove.

    Counts day by day, so days with plenty of rows can't hide a gap of a few
    weeks, as they can in the totals of the checks above.
    """
    lost = sum(max(0, rows - MAX_DELETE_RATIO * scan.dates[date]) for date, rows in dropped.items())
    if lost > MAX_LOST_ROWS:
        raise DataError(
            f"the load would lose about {lost} rows on days that the recent CSV doesn't cover. "
            f"Its earliest date, {scan.cutoff}, is probably wrong upstream. Nothing was changed."
        )


def rows_per_year(conn):
    """Return {year: rows in inspections}."""
    with conn.cursor() as cur:
        cur.execute("SELECT extract(year FROM inspection_date)::int, count(*) FROM inspections "
                    "WHERE inspection_date IS NOT NULL GROUP BY 1")
        return dict(cur.fetchall())


def check_years_are_kept(before, after):
    """Raise DataError if a seed lost most of a year. before and after are
    rows_per_year() from before the delete and after the inserts."""
    for year, rows in sorted(before.items()):
        kept = after.get(year, 0)
        if rows >= MIN_YEAR_ROWS and kept < rows / 2:
            raise DataError(
                f"the seed would leave {kept} rows for {year}, down from {rows}. Nothing was changed. "
                "If the newest folder in historical/ is incomplete, delete it from the raw zone, then load again."
            )


def _insert_recent(conn, csv_path, scan):
    """Stream the recent CSV into inspections, without old-ID duplicates."""
    rows = _read_csv_rows(csv_path, RECENT_COLUMN_MAP, scan.encoding)
    inserted = bulk_insert(conn, drop_old_id_duplicates(rows, scan.keys))
    print(f"  Dropped old-ID duplicate rows: {scan.total - inserted}")
    print(f"  Loaded recent CSV: {inserted} rows")
    return inserted


def seed(conn, recent_csv, historical_csvs, recent_encoding=None):
    """Full seed: empty the table, load historical data before the recent
    CSV's date window, then the recent data, so overlapping inspections
    aren't double-counted. historical_csvs is an iterable of (path,
    encoding) pairs, read one at a time, so the caller can fetch each just
    before it's needed. An encoding of None means detect it, which costs
    one more read of the file. Raises DataError if the recent CSV doesn't
    cover the historical rows it leaves out, or if a year loses most of its
    rows. Doesn't commit. Returns (rows deleted, rows inserted).
    """
    scan = scan_recent(recent_csv, recent_encoding)
    before = rows_per_year(conn)
    with conn.cursor() as cur:
        cur.execute("DELETE FROM inspections")
        deleted = cur.rowcount
    left_out = collections.Counter()
    inserted = sum(_insert_historical_csv(conn, path, scan.cutoff, left_out, encoding)
                   for path, encoding in historical_csvs)
    if left_out:
        check_history_is_replaced(left_out.total(), max(left_out), scan)
        check_days_are_replaced(left_out, scan)
    inserted += _insert_recent(conn, recent_csv, scan)
    check_years_are_kept(before, rows_per_year(conn))
    return deleted, inserted


def refresh(conn, recent_csv, recent_encoding=None):
    """Replace all recent data: delete every row on or after the earliest
    date in the fresh CSV, then insert the CSV. The cutoff tracks the
    upstream data window automatically. Recent rows with no date are deleted
    too, since the insert adds them again. Recent rows never have an
    inspection_id (the recent feed has no such column), and historical rows
    always do, so that tells them apart. Raises DataError, before inserting,
    if the delete removed more than MAX_DELETE_RATIO times the CSV's rows,
    historical rows that the CSV doesn't cover, or days that it doesn't cover.
    Doesn't commit, so the caller's single transaction covers the delete,
    the insert, and the log row. recent_encoding None means detect it.
    Returns (rows deleted, rows inserted).
    """
    scan = scan_recent(recent_csv, recent_encoding)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT count(*), max(inspection_date)::text FROM inspections "
            "WHERE inspection_date >= %s AND inspection_id IS NOT NULL",
            (scan.cutoff,),
        )
        historical_rows, last_date = cur.fetchone()
        cur.execute(
            "SELECT inspection_date::text, count(*) FROM inspections "
            "WHERE inspection_date >= %s GROUP BY 1",
            (scan.cutoff,),
        )
        to_delete = dict(cur.fetchall())
        cur.execute(
            "DELETE FROM inspections WHERE inspection_date >= %s "
            "OR (inspection_date IS NULL AND inspection_id IS NULL)",
            (scan.cutoff,),
        )
        deleted = cur.rowcount
    if deleted > MAX_DELETE_RATIO * scan.total:
        raise DataError(
            f"refresh would delete {deleted} rows, but the recent CSV has only {scan.total}. "
            f"Its earliest date, {scan.cutoff}, is probably wrong upstream. Nothing was changed."
        )
    if historical_rows:
        check_history_is_replaced(historical_rows, last_date, scan)
    check_days_are_replaced(to_delete, scan)
    return deleted, _insert_recent(conn, recent_csv, scan)


# ---------------------------------------------------------------------------
# After the rows: the search table, and which raw-zone files are loaded
# ---------------------------------------------------------------------------


def rebuild_search(conn):
    """Refill establishment_search from inspections (migrations/007). Doesn't commit."""
    with conn.cursor() as cur:
        cur.execute("SELECT rebuild_establishment_search()")


def last_load(conn):
    """Return (recent path of the newest load, historical path of the newest
    seed). Either is None when there's no such load."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT (SELECT recent_path FROM load_log ORDER BY id DESC LIMIT 1), "
            "(SELECT historical_path FROM load_log WHERE kind = 'seed' ORDER BY id DESC LIMIT 1)"
        )
        return cur.fetchone()


def record_load(conn, kind, recent_path, historical_path, deleted, inserted):
    """Insert one load_log row. Doesn't commit."""
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO load_log (kind, recent_path, historical_path, rows_deleted, rows_inserted) "
            "VALUES (%s, %s, %s, %s, %s)",
            (kind, recent_path, historical_path, deleted, inserted),
        )
