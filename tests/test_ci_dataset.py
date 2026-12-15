"""tests/e2e/ci-dataset/inspections.csv.gz: the small sample of real
inspections the browser tests run on in CI (scripts/e2e.sh run --ci-dataset)."""
import csv
import gzip
import io
import re
from datetime import date

import pytest

from helpers import ROOT

DATASET = ROOT / "tests" / "e2e" / "ci-dataset" / "inspections.csv.gz"
MAX_BYTES = 2097152  # scripts/e2e.sh MAX_CI_DATASET_BYTES
SEARCH_LIMIT = 50  # src/dsv-app/app.py: one page of search results


def init_sql_columns():
    """The inspections columns in src/dsv-db/init.sql, without the SERIAL id."""
    table = re.search(r"CREATE TABLE inspections \((.*?)\n\);", (ROOT / "src/dsv-db/init.sql").read_text(), re.S)[1]
    names = [line.split()[0] for line in table.splitlines() if line.strip() and not line.strip().startswith("--")]
    return [name for name in names if name != "id"]


@pytest.fixture(scope="module")
def rows():
    with gzip.open(DATASET, "rt", newline="") as f:
        return list(csv.DictReader(f))


def test_dataset_is_small_gzip():
    assert DATASET.stat().st_size <= MAX_BYTES
    with gzip.open(DATASET) as f:
        f.read()  # raises if it isn't valid gzip


def test_header_is_the_inspections_columns():
    with gzip.open(DATASET, "rt", newline="") as f:
        header = next(csv.reader(io.StringIO(f.readline())))
    assert len(init_sql_columns()) == 21
    assert header == init_sql_columns()


def test_more_than_a_page_of_pizza_places_with_a_map_pin(rows):
    pizza = {r["establishment_id"] for r in rows
             if "pizza" in r["establishment_name"].lower() and r["latitude"] and r["longitude"]}
    assert len(pizza) > SEARCH_LIMIT


def test_every_quarter_has_rows(rows):
    dates = [date.fromisoformat(r["inspection_date"]) for r in rows if r["inspection_date"]]
    quarters = {(d.year, (d.month - 1) // 3 + 1) for d in dates}
    first, last = min(quarters), max(quarters)
    year, quarter = first
    while (year, quarter) <= last:
        assert (year, quarter) in quarters, f"no rows in {year} Q{quarter}"
        year, quarter = (year + 1, 1) if quarter == 4 else (year, quarter + 1)
