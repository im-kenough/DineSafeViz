import pytest

import fakes
import pipeline
from data import DataError


R1, R2 = "recent/20261125T123840Z/Dinesafe.csv", "recent/20261127T150600Z/Dinesafe.csv"
H1, H2 = "historical/20261014T153259Z/", "historical/20261203T113000Z/"
HIST_2001, HIST_2023 = "dinesafe_hist_2001.csv", "dinesafe_hist_2023.csv"


# loaded: (recent path of the last load, historical path of the last seed).
# newest: (newest recent file, newest complete historical folder) in Blob.
@pytest.mark.parametrize("empty,loaded,newest,force,expected", [
    (True, (None, None), (R2, H1), False, "seed"),
    (True, (R2, H1), (R2, H1), False, "seed"),
    (False, (R2, H1), (R2, H1), False, "skip"),
    (False, (R1, H1), (R2, H1), False, "refresh"),
    (False, (R2, H1), (R2, H1), True, "refresh"),
    # A new historical folder reseeds, even when the recent file is current.
    (False, (R2, H1), (R2, H2), False, "seed"),
    (False, (R1, H1), (R2, H2), True, "seed"),
    (False, (R2, None), (R2, H1), False, "seed"),
    # No historical folder in Blob: nothing to reseed from.
    (False, (R1, H1), (R2, None), False, "refresh"),
])
def test_decide(empty, loaded, newest, force, expected):
    assert pipeline.decide(empty, loaded, newest, force) == expected


class Recorder:
    def __init__(self, monkeypatch, fail=None):
        self.calls = []
        self.fail = fail
        for name in ("ingest", "check_fresh"):
            monkeypatch.setattr(pipeline.data, name, self.make(name))
        monkeypatch.setattr(pipeline, "load", self.make("load"))

    def make(self, name):
        def fn(*args, **kwargs):
            self.calls.append((name, kwargs))
            if name == self.fail:
                raise DataError(f"{name} broke")
        return fn


class FakeConn:
    closed = False

    def close(self):
        self.closed = True


def run_main(argv, **kwargs):
    conn = FakeConn()
    code = pipeline.main(argv, store_factory=lambda: "store", connect=lambda: conn, **kwargs)
    return code, conn


def test_run_ingests_loads_then_checks_freshness(monkeypatch):
    rec = Recorder(monkeypatch)
    code, conn = run_main(["run", "--force"])
    assert code == 0
    assert [c[0] for c in rec.calls] == ["ingest", "load", "check_fresh"]
    assert rec.calls[0][1] == {"force": True, "historical": False}
    assert rec.calls[1][1] == {"force": False}  # --force applies to ingest only
    assert conn.closed


def test_load_passes_force_and_never_ingests(monkeypatch):
    rec = Recorder(monkeypatch)
    assert run_main(["load", "--force"])[0] == 0
    assert rec.calls == [("load", {"force": True})]


def test_ingest_does_not_connect_to_the_database(monkeypatch):
    rec = Recorder(monkeypatch)

    def no_db():
        raise AssertionError("connected")

    assert pipeline.main(["ingest", "--historical"], store_factory=lambda: "s", connect=no_db) == 0
    assert rec.calls == [("ingest", {"force": False, "historical": True})]


def test_failed_ingest_stops_the_run(monkeypatch, capsys):
    rec = Recorder(monkeypatch, fail="ingest")
    assert run_main(["run"])[0] == 1
    assert [c[0] for c in rec.calls] == ["ingest"]
    assert "pipeline: ingest broke" in capsys.readouterr().err


def test_stale_data_fails_the_run(monkeypatch):
    Recorder(monkeypatch, fail="check_fresh")
    assert run_main(["run"])[0] == 1


def test_load_rejects_historical(capsys):
    with pytest.raises(SystemExit) as exc:
        pipeline.main(["load", "--historical"])
    assert exc.value.code == 2


def test_missing_account_is_a_clear_error(tmp_path, monkeypatch, capsys):
    token = tmp_path / "token"
    token.write_text("t")
    monkeypatch.delenv("DSV_STORAGE_ACCOUNT", raising=False)
    monkeypatch.setenv("DSV_TOKEN_FILE", str(token))
    assert pipeline.main(["load"]) == 1
    assert "DSV_STORAGE_ACCOUNT" in capsys.readouterr().err


def test_missing_token_file_is_a_clear_error(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DSV_STORAGE_ACCOUNT", "stdsvstg01")
    monkeypatch.setenv("DSV_TOKEN_FILE", str(tmp_path / "nope"))
    assert pipeline.main(["load"]) == 1
    assert "token" in capsys.readouterr().err


class SeedConn:
    """Just enough of a connection for pipeline.load."""

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        pass

    commits = 0

    def commit(self):
        self.commits += 1


class LockConn(SeedConn):
    """Runs on_lock when load takes the advisory lock, like another load
    finishing while this one waits for it."""

    def __init__(self, on_lock):
        self.on_lock = on_lock

    def execute(self, sql, params=None):
        if "pg_advisory_xact_lock" in sql:
            self.on_lock()

    def rollback(self):
        pass


def test_load_lists_the_raw_zone_after_taking_the_lock(monkeypatch):
    # A deploy's load waits on the lock while the timer's load ingests R2 and
    # loads it. A listing taken before the lock still says R1, the older file.
    store = fakes.FakeStore()
    store.put(R1, b"r1")
    store.put(H1 + HIST_2001, b"h")
    store.put(H1 + "_SUCCESS", b"")
    loaded = {"last": (R1, H1)}

    def other_load_finishes():
        store.put(R2, b"r2")
        loaded["last"] = (R2, H1)

    monkeypatch.setattr(pipeline.loader, "is_empty", lambda conn: False)
    monkeypatch.setattr(pipeline.loader, "last_load", lambda conn: loaded["last"])
    monkeypatch.setattr(pipeline.loader, "refresh", lambda *args, **kwargs: (0, 0))
    monkeypatch.setattr(pipeline.loader, "record_load", lambda *args: None)
    assert pipeline.load(store, LockConn(other_load_finishes)) == "skip"


@pytest.mark.parametrize("empty", [True, False])
def test_load_passes_the_downloaded_encodings_to_the_loader(monkeypatch, empty):
    store = fakes.FakeStore()
    store.put(R1, b"\xef\xbb\xbfrecent")
    store.put(H1 + HIST_2001, b"plain")
    store.put(H1 + HIST_2023, "ACADÉMIE ALEXANDRE-DUMAS - SNP".encode("cp1252"))
    store.put(H1 + "_SUCCESS", b"")
    calls = {}

    def seed(conn, recent_csv, historical_csvs, recent_encoding=None):
        calls["seed"] = (recent_encoding, [(p.rsplit("/", 1)[-1], e) for p, e in historical_csvs])
        return 0, 0

    def refresh(conn, recent_csv, recent_encoding=None):
        calls["refresh"] = recent_encoding
        return 0, 0

    monkeypatch.setattr(pipeline.loader, "seed", seed)
    monkeypatch.setattr(pipeline.loader, "refresh", refresh)
    monkeypatch.setattr(pipeline.loader, "is_empty", lambda conn: empty)
    monkeypatch.setattr(pipeline.loader, "last_load", lambda conn: (None, H1))
    monkeypatch.setattr(pipeline.loader, "record_load", lambda *args: None)
    conn = SeedConn()
    action = pipeline.load(store, conn)
    assert conn.commits == 1
    if empty:
        assert action == "seed"
        assert calls == {"seed": ("utf-8-sig", [(HIST_2001, "utf-8-sig"), (HIST_2023, "cp1252")])}
    else:
        assert action == "refresh"
        assert calls == {"refresh": "utf-8-sig"}


def test_seed_without_a_complete_historical_folder_is_an_error(monkeypatch):
    # An ingest that died partway leaves a historical folder with no _SUCCESS.
    store = fakes.FakeStore()
    store.put(R1, b"recent")
    store.put(H1 + HIST_2001, b"partial")
    monkeypatch.setattr(pipeline.loader, "is_empty", lambda conn: True)
    monkeypatch.setattr(pipeline.loader, "last_load", lambda conn: (None, None))
    conn = SeedConn()
    with pytest.raises(DataError, match="no complete folder"):
        pipeline.load(store, conn)
    assert conn.commits == 0


@pytest.mark.parametrize("empty", [True, False])
def test_load_that_fails_in_the_loader_does_not_commit_or_log(monkeypatch, empty):
    store = fakes.FakeStore()
    store.put(R1, b"recent")
    store.put(H1 + HIST_2001, b"plain")
    store.put(H1 + "_SUCCESS", b"")
    logged = []

    def fail(*args, **kwargs):
        raise DataError("loader broke")

    monkeypatch.setattr(pipeline.loader, "seed", fail)
    monkeypatch.setattr(pipeline.loader, "refresh", fail)
    monkeypatch.setattr(pipeline.loader, "is_empty", lambda conn: empty)
    monkeypatch.setattr(pipeline.loader, "last_load", lambda conn: (R1, H1) if not empty else (None, None))
    monkeypatch.setattr(pipeline.loader, "record_load", lambda *args: logged.append(args))
    conn = SeedConn()
    with pytest.raises(DataError, match="loader broke"):
        pipeline.load(store, conn, force=True)
    assert conn.commits == 0
    assert logged == []
