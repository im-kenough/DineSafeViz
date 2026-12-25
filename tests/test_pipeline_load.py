"""pipeline.load() against the real Postgres image, with an in-memory raw zone."""
import datetime

import psycopg2
import pytest

from db_helpers import MIGRATOR_PW, connect
from fakes import FakeStore, dean_row, historical_csv, historical_row, recent_csv, recent_row
import pipeline
from data import DataError

HIST = "historical/20261014T153259Z/"
OLD = "recent/20261125T123840Z/Dinesafe.csv"
NEW = "recent/20261127T150600Z/Dinesafe.csv"
# Real recent rows: "RODEO" is the one on the recent CSV's earliest date; the other is the first row of the file.
RODEO, HASHTAG = "001Vo000013QgY0IAK", "001Vo000013QjdPIAS"
ACADEMIE = {"Establishment Name": "ACADÉMIE ALEXANDRE-DUMAS - SNP"}


@pytest.fixture
def conn(ready_db):
    c = connect(ready_db, "dinesafe_migrator", MIGRATOR_PW)
    with c.cursor() as cur:
        cur.execute("DELETE FROM inspections")
        cur.execute("DELETE FROM establishment_search")
        cur.execute("DELETE FROM load_log")
    c.commit()
    yield c
    c.close()


def csv_bytes(writer, rows, tmp_path, name):
    path = tmp_path / name
    writer(path, rows)
    return path.read_bytes()


@pytest.fixture
def store(tmp_path):
    s = FakeStore()
    s.put(HIST + "dinesafe_hist_2022.csv",
          csv_bytes(historical_csv, [historical_row("10752656", "2022-04-29")], tmp_path, "h22.csv"))
    # Like the real 2023 file: Windows-1252, MM/DD/YYYY dates. The second row is
    # on the recent CSV's first day, so a seed leaves it out.
    h23 = csv_bytes(historical_csv, [historical_row("10771847", "01/12/2023", **ACADEMIE),
                                     historical_row("10385317", "11/10/2023")], tmp_path, "h23.csv")
    s.put(HIST + "dinesafe_hist_2023.csv", h23.decode("utf-8").encode("cp1252"))
    s.put(HIST + "_SUCCESS", b"")
    s.put(OLD, csv_bytes(recent_csv, [recent_row(RODEO, "2023-11-10")], tmp_path, "old.csv"),
          source_last_modified="2026-10-09T08:00:00")
    return s


def count(conn, sql):
    with conn.cursor() as cur:
        cur.execute(sql)
        return cur.fetchone()[0]


def searchable(conn):
    """What search has: {establishment ID: (name, last inspected)}."""
    with conn.cursor() as cur:
        cur.execute("SELECT establishment_id, latest_name, last_inspected::text FROM establishment_search")
        return {est_id: (name, last) for est_id, name, last in cur.fetchall()}


def add_new(store, tmp_path, rows):
    store.put(NEW, csv_bytes(recent_csv, rows, tmp_path, "new.csv"),
              source_last_modified="2026-10-12T09:14:00")


def test_empty_table_seeds_and_logs(conn, store):
    assert pipeline.load(store, conn) == "seed"
    assert count(conn, "SELECT count(*) FROM inspections") == 3  # 2 historical + 1 recent
    assert count(conn, "SELECT kind || ' ' || recent_path || ' ' || historical_path FROM load_log") \
        == f"seed {OLD} {HIST}"


def test_2023_file_loads_with_accents_and_month_first_dates(conn, store):
    pipeline.load(store, conn)
    with conn.cursor() as cur:
        cur.execute("SELECT establishment_name, inspection_date FROM inspections WHERE establishment_id = '10771847'")
        assert cur.fetchall() == [("ACADÉMIE ALEXANDRE-DUMAS - SNP", datetime.date(2023, 1, 12))]


def test_address_parts_are_stored_for_both_address_formats(conn, store, tmp_path):
    store.put(HIST + "dinesafe_hist_2019.csv", csv_bytes(historical_csv, [historical_row(
        "10657713", "2019-02-04", **{"Establishment Name": "NEW KANTAMANTO MARKET",
                                     "Establishment Address": "266 EDDYSTONE AVE, Unit-0"})],
        tmp_path, "h19.csv"))
    add_new(store, tmp_path, [dean_row("001Vo000013Qna7IAC", "2024-08-14", "21 Dalhousie St Flr-MAIN M5B 2A5")])
    pipeline.load(store, conn)
    with conn.cursor() as cur:
        cur.execute("SELECT street, unit, postal_code FROM inspections WHERE establishment_name = '10 DEAN'")
        assert cur.fetchall() == [("21 Dalhousie St", "Flr-MAIN", "M5B 2A5")]
        cur.execute("SELECT street, unit, postal_code FROM inspections WHERE establishment_name = 'NEW KANTAMANTO MARKET'")
        assert cur.fetchall() == [("266 EDDYSTONE AVE", "Unit-0", None)]


# From Nov 2023 to Nov 2025 the feed listed some inspections twice: once under
# the old numeric ID, once under the new ID. A seed keeps only the new one.
def test_old_id_duplicates_end_up_as_one_row(conn, store, tmp_path):
    old_address = "21 DALHOUSIE ST, Flr-MAIN None M5B 2A5"
    add_new(store, tmp_path, [
        dean_row("10820991", "2024-08-14", old_address),
        dean_row("10820991", "2025-08-18", old_address),
        dean_row("001Vo000013Qna7IAC", "2024-08-14", "21 Dalhousie St Flr-MAIN M5B 2A5"),
        dean_row("001Vo000013Qna7IAC", "2025-08-18", "21 Dalhousie St Flr-MAIN M5B 2A5"),
        dean_row("001Vo000013Qna7IAC", "2026-09-03", "21 Dalhousie St Flr-MAIN M5B 2A5"),
    ])
    pipeline.load(store, conn)
    with conn.cursor() as cur:
        cur.execute("SELECT establishment_id, inspection_date FROM inspections "
                    "WHERE establishment_name = '10 DEAN' ORDER BY inspection_date")
        assert cur.fetchall() == [("001Vo000013Qna7IAC", datetime.date(2024, 8, 14)),
                                  ("001Vo000013Qna7IAC", datetime.date(2025, 8, 18)),
                                  ("001Vo000013Qna7IAC", datetime.date(2026, 9, 3))]


def test_second_load_is_already_current(conn, store, capsys):
    pipeline.load(store, conn)
    assert pipeline.load(store, conn) == "skip"
    assert "Already current" in capsys.readouterr().out
    assert count(conn, "SELECT count(*) FROM load_log") == 1


def test_new_recent_file_refreshes_the_window(conn, store, tmp_path):
    pipeline.load(store, conn)
    add_new(store, tmp_path, [recent_row(RODEO, "2023-11-10"), recent_row(HASHTAG, "2026-04-21")])
    assert pipeline.load(store, conn) == "refresh"
    assert count(conn, "SELECT count(*) FROM inspections") == 4
    assert count(conn, "SELECT rows_deleted || '/' || rows_inserted FROM load_log ORDER BY id DESC LIMIT 1") \
        == "1/2"


def test_search_table_follows_every_load(conn, store, tmp_path):
    name = "# HASHTAG INDIA RESTAURANT"
    history = {"10752656": (name, "2022-04-29"), "10771847": ("ACADÉMIE ALEXANDRE-DUMAS - SNP", "2023-01-12")}
    pipeline.load(store, conn)
    assert searchable(conn) == history | {RODEO: (name, "2023-11-10")}
    # RODEO is no longer in the feed, and HASHTAG is new.
    add_new(store, tmp_path, [recent_row(HASHTAG, "2023-11-10"), recent_row(HASHTAG, "2026-04-21", estName="NEW NAME")])
    assert pipeline.load(store, conn) == "refresh"
    assert searchable(conn) == history | {HASHTAG: ("NEW NAME", "2026-04-21")}


# The rebuild runs in the load's transaction, so an error after it undoes both.
def test_failed_load_keeps_the_old_search_table(conn, store, tmp_path, monkeypatch):
    pipeline.load(store, conn)
    before = searchable(conn)
    add_new(store, tmp_path, [recent_row(HASHTAG, "2023-11-10")])

    def no_log(*args):
        raise DataError("load_log broke")

    monkeypatch.setattr(pipeline.loader, "record_load", no_log)
    with pytest.raises(DataError, match="load_log broke"):
        pipeline.load(store, conn)
    conn.rollback()
    assert searchable(conn) == before
    assert count(conn, "SELECT count(*) FROM inspections WHERE establishment_id = '" + RODEO + "'") == 1


def test_new_historical_folder_reseeds(conn, store, tmp_path):
    pipeline.load(store, conn)
    hist2 = "historical/20261203T113000Z/"
    store.put(hist2 + "dinesafe_hist_2022.csv",
              csv_bytes(historical_csv, [historical_row("10752656", "2022-04-29"),
                                         historical_row("10657713", "2022-04-05")], tmp_path, "h22b.csv"))
    store.put(hist2 + "_SUCCESS", b"")
    assert pipeline.load(store, conn) == "seed"
    assert count(conn, "SELECT count(*) FROM inspections") == 3  # 2 from the new folder + 1 recent
    assert count(conn, "SELECT rows_deleted || ' ' || historical_path FROM load_log ORDER BY id DESC LIMIT 1") \
        == f"3 {hist2}"
    assert pipeline.load(store, conn) == "skip"


# A refresh inserts the recent CSV's undated rows again, so it must delete the
# previous copies, even with a blank unique_id, and keep undated historical rows.
def test_refresh_twice_keeps_one_copy_of_undated_rows(conn, store, tmp_path):
    store.put(HIST + "dinesafe_hist_2021.csv",
              csv_bytes(historical_csv, [historical_row("10657713", "")],
                        tmp_path, "h21.csv"))
    store.put(OLD, csv_bytes(recent_csv, [recent_row(RODEO, "2023-11-10"), recent_row(HASHTAG, "")],
                             tmp_path, "old.csv"),
              source_last_modified="2026-10-09T08:00:00")
    pipeline.load(store, conn)
    assert count(conn, "SELECT count(*) FROM inspections") == 5  # 3 historical + 2 recent
    pipeline.load(store, conn, force=True)
    pipeline.load(store, conn, force=True)
    assert count(conn, "SELECT count(*) FROM inspections") == 5
    assert count(conn, "SELECT count(*) FROM inspections WHERE inspection_date IS NULL") == 2


# One mistyped date upstream must not delete the history.
def test_refresh_with_a_far_too_early_date_keeps_the_history(conn, store, tmp_path):
    store.put(HIST + "dinesafe_hist_2021.csv",
              csv_bytes(historical_csv, [historical_row(est_id, "2021-06-01") for est_id in
                                          ("10500438", "10657713", "10752656", "10771847", "10699176")],
                        tmp_path, "h21.csv"))
    pipeline.load(store, conn)
    assert count(conn, "SELECT count(*) FROM inspections") == 8  # 7 historical + 1 recent
    add_new(store, tmp_path, [recent_row(RODEO, "2023-11-10"), recent_row(HASHTAG, "2001-05-01")])
    with pytest.raises(DataError, match="would delete 8 rows"):
        pipeline.load(store, conn)
    conn.rollback()
    assert count(conn, "SELECT count(*) FROM inspections") == 8
    assert count(conn, "SELECT count(*) FROM load_log") == 1


# A wrong date can also be close enough to pass the check above. The history
# it cuts off isn't in the recent CSV, so nothing would put it back.
def history_and_a_wrong_date(store, tmp_path):
    """Adds 5 historical rows from 2021, and returns recent rows of which one is wrongly dated before them."""
    store.put(HIST + "dinesafe_hist_2021.csv",
              csv_bytes(historical_csv, [historical_row(est_id, "2021-06-01") for est_id in
                                          ("10500438", "10657713", "10752656", "10771847", "10699176")],
                        tmp_path, "h21.csv"))
    return [recent_row(HASHTAG, "2021-05-01"), *(recent_row(RODEO, f"2026-04-{day}") for day in range(10, 18))]


def test_refresh_with_a_slightly_early_date_keeps_the_history(conn, store, tmp_path):
    rows = history_and_a_wrong_date(store, tmp_path)
    pipeline.load(store, conn)
    add_new(store, tmp_path, rows)
    with pytest.raises(DataError, match="7 historical rows.*2021-05-01"):
        pipeline.load(store, conn)
    conn.rollback()
    assert count(conn, "SELECT count(*) FROM inspections") == 8


def test_seed_with_a_wrong_early_date_is_refused(conn, store, tmp_path):
    add_new(store, tmp_path, history_and_a_wrong_date(store, tmp_path))
    with pytest.raises(DataError, match="historical rows.*2021-05-01"):
        pipeline.load(store, conn)
    conn.rollback()
    assert count(conn, "SELECT count(*) FROM inspections") == 0


# The checks above compare totals, so busy days can hide a gap of a few weeks.
# This one works day by day.
MARCH = [f"2023-03-{day:02}" for day in range(1, 31)]


def many_rows(make_row, days, each=20):
    """each rows from make_row for every day."""
    return [make_row(HASHTAG, day) for day in days for _ in range(each)]


def test_seed_with_a_gap_of_a_month_is_refused(conn, store, tmp_path):
    # The history overlaps the feed in November 2023, where both have plenty of rows.
    rows = [*many_rows(historical_row, MARCH), historical_row(RODEO, "2023-11-27")]
    store.put(HIST + "dinesafe_hist_2021.csv", csv_bytes(historical_csv, rows, tmp_path, "h.csv"))
    # The feed really starts on November 10. One wrong date moves that to March.
    add_new(store, tmp_path, [recent_row(RODEO, "2023-03-01"),
                              *many_rows(recent_row, [f"2023-11-{day}" for day in range(10, 28)], each=30)])
    with pytest.raises(DataError, match="would lose about 598 rows"):
        pipeline.load(store, conn)
    conn.rollback()
    assert count(conn, "SELECT count(*) FROM inspections") == 0


def test_refresh_keeps_rows_that_a_shorter_feed_no_longer_has(conn, store, tmp_path):
    may = [f"2026-05-{day:02}" for day in range(1, 31)]
    june = [f"2026-06-{day:02}" for day in range(1, 31)]
    store.put(OLD, csv_bytes(recent_csv, many_rows(recent_row, may + june), tmp_path, "old.csv"),
              source_last_modified="2026-10-09T08:00:00")
    pipeline.load(store, conn)
    # Toronto drops May from the feed: its rows stay, and the load works.
    add_new(store, tmp_path, many_rows(recent_row, june))
    assert pipeline.load(store, conn) == "refresh"
    assert count(conn, "SELECT count(*) FROM inspections WHERE inspection_date < '2026-06-01'") == 603
    # One wrong date in May would delete them.
    store.put("recent/20261128T150600Z/Dinesafe.csv",
              csv_bytes(recent_csv, [recent_row(RODEO, "2026-05-01"), *many_rows(recent_row, june)], tmp_path, "bad.csv"))
    with pytest.raises(DataError, match="would lose about 598 rows"):
        pipeline.load(store, conn)
    conn.rollback()
    assert count(conn, "SELECT count(*) FROM inspections WHERE inspection_date < '2026-06-01'") == 603


def test_reseed_that_loses_a_year_is_refused(conn, store, tmp_path):
    days = [f"2021-06-{day:02}" for day in range(1, 31)]
    store.put(HIST + "dinesafe_hist_2021.csv",
              csv_bytes(historical_csv, many_rows(historical_row, days, each=40), tmp_path, "h21.csv"))
    pipeline.load(store, conn)
    hist2 = "historical/20261203T113000Z/"
    store.put(hist2 + "dinesafe_hist_2022.csv",
              csv_bytes(historical_csv, [historical_row("10752656", "2022-04-29")], tmp_path, "h22b.csv"))
    store.put(hist2 + "_SUCCESS", b"")
    with pytest.raises(DataError, match="leave 0 rows for 2021, down from 1200"):
        pipeline.load(store, conn)
    conn.rollback()
    assert count(conn, "SELECT count(*) FROM inspections") == 1203


def test_date_python_cannot_read_keeps_the_old_data(conn, store, tmp_path):
    pipeline.load(store, conn)
    add_new(store, tmp_path, [recent_row(RODEO, "2023-11-10"), recent_row(HASHTAG, "20245-04-21")])
    with pytest.raises(DataError, match="20245-04-21"):
        pipeline.load(store, conn)
    conn.rollback()
    assert count(conn, "SELECT max(inspection_date) FROM inspections") == datetime.date(2023, 11, 10)


def test_force_reloads_the_current_file(conn, store):
    pipeline.load(store, conn)
    assert pipeline.load(store, conn, force=True) == "refresh"
    assert count(conn, "SELECT count(*) FROM load_log") == 2


# Review focus 3: COPY fails after the DELETE has run.
def test_failed_load_keeps_old_data_and_logs_nothing(conn, store, tmp_path):
    pipeline.load(store, conn)
    add_new(store, tmp_path, [recent_row(RODEO, "2023-11-10", latitude="not-a-number")])
    with pytest.raises(psycopg2.Error):
        pipeline.load(store, conn)
    conn.rollback()
    assert count(conn, "SELECT count(*) FROM inspections") == 3
    assert count(conn, "SELECT count(*) FROM load_log") == 1


def test_empty_raw_zone_is_an_error(conn):
    with pytest.raises(DataError, match="recent/ is empty"):
        pipeline.load(FakeStore(), conn)


def test_seed_without_complete_historical_is_an_error(conn, store):
    del store.blobs[HIST + "_SUCCESS"]
    with pytest.raises(DataError, match="historical/"):
        pipeline.load(store, conn)
    conn.rollback()
    assert count(conn, "SELECT count(*) FROM inspections") == 0


# Final review: a deploy's load overlapping the timer's load must not both
# seed or both refresh. The second waits, then finds the data current.
def test_concurrent_loads_wait_for_each_other(ready_db, conn, store):
    import threading

    other = connect(ready_db, "dinesafe_migrator", MIGRATOR_PW)
    try:
        with other.cursor() as cur:
            cur.execute("SELECT pg_advisory_lock(%s)", (pipeline.LOAD_LOCK,))
        result = {}
        worker = threading.Thread(target=lambda: result.setdefault("action", pipeline.load(store, conn)))
        worker.start()
        worker.join(timeout=1)
        assert worker.is_alive(), "load didn't wait for the lock"
        with other.cursor() as cur:
            cur.execute("SELECT pg_advisory_unlock(%s)", (pipeline.LOAD_LOCK,))
        worker.join(timeout=30)
        assert result["action"] == "seed"
    finally:
        other.close()
    assert pipeline.load(store, conn) == "skip"
    assert count(conn, "SELECT count(*) FROM inspections") == 3


# COPY's text format treats a backslash as an escape: "\n" would load as a
# newline, "\N" as NULL, and a trailing "\" would swallow the next tab.
@pytest.mark.parametrize("value", [r"C:\new\table", r"A \N B", "ends in \\", "\\\\"])
def test_backslashes_load_unchanged(conn, value):
    import loader

    row = {col: None for col in loader.INSPECTIONS_COLUMNS} | {
        "establishment_name": value, "establishment_type": "after",
    }
    assert loader.bulk_insert(conn, [row]) == 1
    with conn.cursor() as cur:
        cur.execute("SELECT establishment_name, establishment_type FROM inspections")
        assert cur.fetchall() == [(value, "after")]
    conn.rollback()
