import datetime
import http.server
import io
import json
import shutil
import struct
import threading
import zipfile as _zipfile
from email.message import Message
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

import pytest

import data
from fakes import (
    HIST_HEADER, HIST_HEADER_2020_2022, HIST_HEADER_2023, RECENT_HEADER,
    FakeOpener, FakeResponse, FakeStore, b64md5, write_csv,
)
from data import (
    KEEP_RECENT, MIN_HISTORICAL_ROWS, MIN_RECENT_ROWS, BlobStore, DataError, _open_member,
    _download_historical, _stage_recent, _upload_historical,
    check_fresh, folders, http_download, ingest, md5_b64, newest_historical, newest_recent,
    prune_recent, resolve_resources, validate_csv,
)
from dinesafe_csv import HISTORICAL_COLUMN_MAP, RECENT_COLUMN_MAP

# Real blob names from the raw zone.
STAMP = "20261012T113012Z"
RECENT_BLOB = f"recent/{STAMP}/Dinesafe.csv"
HIST_BLOB = "historical/20261014T153259Z/dinesafe_hist_2001.csv"
LIST = "?restype=container&comp=list&prefix=recent%2F&include=metadata"


def listing(blobs, next_marker=""):
    """Blob service List Blobs XML for {name: (md5, {metadata})}."""
    items = "".join(
        f"<Blob><Name>{n}</Name><Properties><Content-MD5>{md5}</Content-MD5></Properties>"
        f"<Metadata>{''.join(f'<{k}>{v}</{k}>' for k, v in meta.items())}</Metadata></Blob>"
        for n, (md5, meta) in blobs.items()
    )
    return FakeResponse((
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<EnumerationResults ContainerName="dinesafe"><Blobs>{items}</Blobs>'
        f"<NextMarker>{next_marker}</NextMarker></EnumerationResults>"
    ).encode())


class StallingResponse(FakeResponse):
    """A response whose body read times out, like a stalled Blob transfer."""

    def read(self, *args):
        raise TimeoutError("timed out")


class TestMd5:
    # Fixed answers, so the test doesn't just compare the code with itself.
    # The empty one is the checksum of the _SUCCESS marker.
    @pytest.mark.parametrize("data,expected", [
        (b"", "1B2M2Y8AsgTpgAmY7PhCfg=="),
        (b"hello", "XUFAKrxLKna5cZ2REBfFkg=="),
    ])
    def test_is_base64_digest(self, data, expected):
        assert md5_b64(data) == expected


class TestValidateCsv:
    def test_valid_recent_returns_row_count(self, tmp_path):
        p = write_csv(tmp_path / "r.csv", RECENT_HEADER, 3)
        assert validate_csv(str(p), RECENT_COLUMN_MAP, min_rows=3) == 3

    # The three header styles Toronto has used for the historical files.
    @pytest.mark.parametrize("header", [HIST_HEADER, HIST_HEADER_2020_2022, HIST_HEADER_2023],
                             ids=["2001-2019", "2020-2022", "2023"])
    def test_valid_historical_headers(self, tmp_path, header):
        p = write_csv(tmp_path / "h.csv", header, 2)
        assert validate_csv(str(p), HISTORICAL_COLUMN_MAP, min_rows=1) == 2

    def test_valid_cp1252_historical(self, tmp_path):
        # A real row of dinesafe_hist_2023.csv, the one file saved as Windows-1252.
        row = ('694,10771847,105098629,ACADÉMIE ALEXANDRE-DUMAS - SNP,Student Nutrition Site,'
               '"255 CORONATION DR, Rm-124",43.76243,-79.17977,Pass,1,,01/12/2023,,,,')
        p = tmp_path / "dinesafe_hist_2023.csv"
        p.write_bytes(f"{HIST_HEADER_2023}\n{row}\n".encode("cp1252"))
        assert validate_csv(str(p), HISTORICAL_COLUMN_MAP, min_rows=1) == 1

    def test_valid_text_stream(self):
        stream = io.StringIO(f"{HIST_HEADER}\n" + "x," * 15 + "x\n")
        assert validate_csv(stream, HISTORICAL_COLUMN_MAP, min_rows=1, name="h.csv") == 1

    def test_missing_column_names_it(self, tmp_path):
        p = write_csv(tmp_path / "r.csv", RECENT_HEADER.replace("severity", "sev"), 3)
        with pytest.raises(DataError, match="severity"):
            validate_csv(str(p), RECENT_COLUMN_MAP, min_rows=1)

    def test_too_few_rows(self, tmp_path):
        p = write_csv(tmp_path / "r.csv", RECENT_HEADER, 2)
        with pytest.raises(DataError, match="2 rows"):
            validate_csv(str(p), RECENT_COLUMN_MAP, min_rows=3)


@pytest.fixture
def redirecting_url():
    """The URL of a local server that answers one request with a redirect."""
    class Redirect(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/metadata")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Redirect)
    threading.Thread(target=server.handle_request, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/f.csv"
    server.server_close()


@pytest.fixture
def cut_off_url():
    """The URL of a local server that promises 10 bytes, sends 4 and closes."""
    class CutOff(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "10")
            self.end_headers()
            self.wfile.write(b"1234")

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), CutOff)
    threading.Thread(target=server.handle_request, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/f.csv"
    server.server_close()


class TestCutOffDownload:
    def test_from_toronto(self, tmp_path, cut_off_url):
        with pytest.raises(DataError, match="cut off: 6 bytes are missing"):
            http_download(cut_off_url, str(tmp_path / "f"))

    def test_from_the_raw_zone(self, tmp_path, cut_off_url):
        store = BlobStore("a", "dinesafe", "tok", opener=lambda req, timeout=None: urlopen(cut_off_url))
        with pytest.raises(DataError, match="cut off: 6 bytes are missing"):
            store.download_to(RECENT_BLOB, str(tmp_path / "f"))


class TestHttpDownload:
    def test_passes_a_timeout_and_writes_the_body(self, tmp_path):
        seen = {}

        def opener(url, timeout=None):
            seen["timeout"] = timeout
            return FakeResponse(b"body")

        http_download("https://example.test/f.csv", str(tmp_path / "f"), opener=opener)
        assert (tmp_path / "f").read_bytes() == b"body"
        assert seen["timeout"] and seen["timeout"] <= 300

    @pytest.mark.parametrize("error", [
        URLError("timed out"),
        HTTPError("https://example.test/f.csv", 503, "Unavailable", Message(), io.BytesIO(b"")),
        TimeoutError("timed out"),
    ])
    def test_network_errors_are_data_errors(self, tmp_path, error):
        def opener(url, timeout=None):
            raise error

        with pytest.raises(DataError, match="example.test"):
            http_download("https://example.test/f.csv", str(tmp_path / "f"), opener=opener)

    def test_redirects_are_refused(self, tmp_path, redirecting_url):
        """A redirect could send the download to a host resolve_resources never checked."""
        with pytest.raises(DataError, match="302"):
            http_download(redirecting_url, str(tmp_path / "f"))

    def test_stops_past_the_size_limit(self, tmp_path, monkeypatch):
        monkeypatch.setattr(data, "MAX_DOWNLOAD_BYTES", 4)
        url = "https://example.test/f.csv"
        http_download(url, str(tmp_path / "ok"), opener=lambda u, timeout=None: FakeResponse(b"1234"))
        with pytest.raises(DataError, match="4 byte limit"):
            http_download(url, str(tmp_path / "f"), opener=lambda u, timeout=None: FakeResponse(b"12345"))


def package(*resources):
    return FakeResponse(json.dumps({"success": True, "result": {"resources": list(resources)}}).encode())


CKAN = "https://ckan0.cf.opendata.inter.prod-toronto.ca"
# The download URLs in the backup's manifest.json.
DATASET = f"{CKAN}/dataset/b6b4f3fb-2e2c-47e7-931d-b87d22806948/resource"
RECENT_URL = f"{DATASET}/af0f5b8a-4b73-4a50-8781-65e949792b40/download/dinesafe.csv"
HIST_URL = f"{DATASET}/c0a5f6b0-534a-47c3-867d-d4b5cc84a656/download/Dinesafe%20Historical%20Data.zip"
RECENT_RES = {"name": "Dinesafe.csv", "format": "CSV", "url": RECENT_URL,
              "last_modified": "2026-10-11T08:18:39.697474"}
HIST_RES = {"name": "Dinesafe Historical Data", "format": "ZIP", "url": HIST_URL,
            "last_modified": "2026-07-06T13:07:17.168414"}
TM_RES = {"name": "Dinesafe™.csv", "format": "CSV", "url": f"{CKAN}/old.csv",
          "last_modified": "2026-07-08T21:00:32.773986"}


class TestResolveResources:
    def test_picks_recent_and_historical_by_name(self):
        found = resolve_resources(opener=lambda url, timeout=None: package(RECENT_RES, HIST_RES))
        assert found == {
            "recent": {"url": RECENT_URL, "last_modified": "2026-10-11T08:18:39.697474"},
            "historical": {"url": HIST_URL, "last_modified": "2026-07-06T13:07:17.168414"},
        }

    @pytest.mark.parametrize("last_modified, message", [
        ("9999-01-01T00:00:00", "in the future"),
        ("yesterday", "unreadable"),
        ("", "unreadable"),
        (None, "unreadable"),
    ])
    def test_bad_recent_last_modified_is_a_data_error(self, last_modified, message):
        bad = {**RECENT_RES, "last_modified": last_modified}
        with pytest.raises(DataError, match=message):
            resolve_resources(opener=lambda url, timeout=None: package(bad, HIST_RES), now=NOW)

    # Review focus 2: the package still lists the old-schema Dinesafe™.csv.
    def test_ignores_the_trademark_variant(self):
        found = resolve_resources(opener=lambda url, timeout=None: package(TM_RES, RECENT_RES, HIST_RES))
        assert found["recent"]["url"] == RECENT_URL

    def test_missing_resource_names_it(self):
        with pytest.raises(DataError, match="Dinesafe Historical Data"):
            resolve_resources(opener=lambda url, timeout=None: package(RECENT_RES))

    def test_network_error_is_a_data_error(self):
        def opener(url, timeout=None):
            raise URLError("down")

        with pytest.raises(DataError, match="package_show"):
            resolve_resources(opener=opener)

    def test_redirects_are_refused(self, monkeypatch, redirecting_url):
        monkeypatch.setattr(data, "CKAN_PACKAGE_URL", redirecting_url)
        with pytest.raises(DataError, match="302"):
            resolve_resources()

    def test_non_json_is_a_data_error(self):
        with pytest.raises(DataError, match="JSON"):
            resolve_resources(opener=lambda url, timeout=None: FakeResponse(b"<html>"))

    # A bad or spoofed CKAN answer must not point the download at local
    # files or internal hosts, such as the storage token or Azure IMDS.
    @pytest.mark.parametrize("url", [
        "file:///run/secrets/storage-token",
        "http://169.254.169.254/metadata/identity/oauth2/token",
        RECENT_URL.replace("https", "http"),
        "https://example.test/recent.csv",
    ])
    def test_unexpected_download_url_is_a_data_error(self, url):
        bad = {**RECENT_RES, "url": url}
        with pytest.raises(DataError, match="unexpected download URL"):
            resolve_resources(opener=lambda u, timeout=None: package(bad, HIST_RES))


class TestBlobStore:
    def store(self, answers):
        opener = FakeOpener(answers)
        return BlobStore("a", "dinesafe", "tok", opener=opener), opener

    def test_requests_carry_bearer_token_and_version(self):
        store, opener = self.store({("GET", LIST): listing({})})
        store.list("recent/")
        req = opener.requests[0]
        assert req.get_header("Authorization") == "Bearer tok"
        assert req.get_header("X-ms-version") == "2023-11-03"

    def test_list_returns_metadata_and_md5(self):
        store, _ = self.store({("GET", LIST): listing({
            "recent/20261009T113005Z/Dinesafe.csv": ("abc=", {"source_last_modified": "2026-10-09T08:00:00"}),
        })})
        blobs = store.list("recent/")
        info = blobs["recent/20261009T113005Z/Dinesafe.csv"]
        assert info.md5 == "abc="
        assert info.metadata == {"source_last_modified": "2026-10-09T08:00:00"}

    def test_list_follows_next_marker(self):
        store, _ = self.store({
            ("GET", LIST): listing({"recent/20261009T113005Z/Dinesafe.csv": ("1=", {})}, next_marker="m2"),
            ("GET", LIST + "&marker=m2"): listing({RECENT_BLOB: ("2=", {})}),
        })
        assert set(store.list("recent/")) == {"recent/20261009T113005Z/Dinesafe.csv", RECENT_BLOB}

    def test_list_of_missing_container_is_an_error(self):
        store, _ = self.store({})
        with pytest.raises(DataError, match="container"):
            store.list("recent/")

    def test_other_http_errors_raise_data_error(self):
        store, _ = self.store({("GET", LIST): 403})
        with pytest.raises(DataError, match="403"):
            store.list("recent/")

    def test_upload_sends_block_blob_md5_and_metadata(self, tmp_path):
        p = tmp_path / "f.csv"
        p.write_bytes(b"data")
        store, opener = self.store({("PUT", "/" + RECENT_BLOB): FakeResponse()})
        store.upload(RECENT_BLOB, str(p), b64md5(b"data"),
                     metadata={"source_last_modified": "2026-10-11T08:18:39"})
        req = opener.requests[0]
        assert req.get_method() == "PUT"
        assert req.get_header("X-ms-blob-type") == "BlockBlob"
        assert req.get_header("Content-md5") == b64md5(b"data")
        assert req.get_header("X-ms-meta-source_last_modified") == "2026-10-11T08:18:39"
        assert req.get_header("Content-length") == "4"
        assert req.body == b"data"

    def test_upload_never_replaces_an_existing_blob(self):
        # The raw zone is append-only: Put Blob with If-None-Match: * fails
        # if the blob exists, for example two ingests in the same second.
        store, opener = self.store({("PUT", "/" + RECENT_BLOB): 409})
        with pytest.raises(DataError, match="409"):
            store.upload(RECENT_BLOB, io.BytesIO(b"data"), b64md5(b"data"), length=4)
        assert opener.requests[0].get_header("If-none-match") == "*"

    def test_set_metadata_replaces_the_blob_metadata(self):
        store, opener = self.store({("PUT", f"/{RECENT_BLOB}?comp=metadata"): FakeResponse()})
        store.set_metadata(RECENT_BLOB, {"source_last_modified": "2026-10-12T09:14:00"})
        req = opener.requests[0]
        assert req.get_method() == "PUT"
        assert req.get_header("X-ms-meta-source_last_modified") == "2026-10-12T09:14:00"

    def test_metadata_survives_the_trip_through_real_http(self):
        # urllib capitalizes header names as it sends them, and Azure keeps
        # that spelling: source_last_modified is stored and listed as
        # Source_Last_Modified. A real local server sees the names as sent.
        stored = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_PUT(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                stored.update({key[len("x-ms-meta-"):]: value for key, value in self.headers.items()
                               if key.lower().startswith("x-ms-meta-")})
                self.send_response(201)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        with http.server.HTTPServer(("127.0.0.1", 0), Handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            sender = BlobStore("a", "dinesafe", "tok")
            sender.container_url = f"http://127.0.0.1:{server.server_port}/dinesafe"
            sender.upload(RECENT_BLOB, io.BytesIO(b"data"), b64md5(b"data"), length=4,
                          metadata={"source_last_modified": "2026-10-12T09:14:00"})
            server.shutdown()
        assert stored == {"Source_Last_Modified": "2026-10-12T09:14:00"}

        reader, _ = self.store({("GET", LIST): listing({RECENT_BLOB: ("abc=", stored)})})
        check_fresh(reader, now=NOW)  # fails if it can't find the date

    def test_upload_of_a_stream_without_length_is_refused(self):
        store, opener = self.store({})
        with pytest.raises(ValueError, match="length"):
            store.upload(HIST_BLOB, io.BytesIO(b"data"), b64md5(b"data"))
        assert opener.requests == []

    def test_upload_streams_body_with_explicit_length(self):
        store, opener = self.store({("PUT", "/" + HIST_BLOB): FakeResponse()})
        store.upload(HIST_BLOB, io.BytesIO(b"data"), b64md5(b"data"), length=4)
        req = opener.requests[0]
        assert req.get_header("Content-length") == "4"
        assert req.body == b"data"

    def test_download_to_writes_file(self, tmp_path):
        store, _ = self.store({("GET", "/" + RECENT_BLOB): FakeResponse(b"csv")})
        store.download_to(RECENT_BLOB, str(tmp_path / "out"))
        assert (tmp_path / "out").read_bytes() == b"csv"

    @pytest.mark.parametrize("body,encoding", [
        (b"a,b\n", "utf-8-sig"),
        (b"\xef\xbb\xbfa,b\n", "utf-8-sig"),
        ("CAFÉ MONTRÉAL\n".encode("cp1252"), "cp1252"),
    ])
    def test_download_to_returns_the_encoding(self, tmp_path, body, encoding):
        # load reuses it, so it doesn't read each file again to detect it.
        store, _ = self.store({("GET", "/" + RECENT_BLOB): FakeResponse(body)})
        assert store.download_to(RECENT_BLOB, str(tmp_path / "out")) == encoding
        assert (tmp_path / "out").read_bytes() == body

    def test_download_that_stalls_mid_body_is_a_data_error(self, tmp_path):
        store, _ = self.store({("GET", "/" + RECENT_BLOB): StallingResponse()})
        with pytest.raises(DataError, match="Dinesafe.csv"):
            store.download_to(RECENT_BLOB, str(tmp_path / "out"))

    def test_list_that_stalls_mid_body_is_a_data_error(self):
        store, _ = self.store({("GET", LIST): StallingResponse()})
        with pytest.raises(DataError, match="timed out"):
            store.list("recent/")

    def test_upload_that_times_out_is_a_data_error(self):
        def opener(req, timeout=None):
            raise TimeoutError("timed out")

        store = BlobStore("a", "dinesafe", "tok", opener=opener)
        with pytest.raises(DataError, match="PUT"):
            store.upload(HIST_BLOB, io.BytesIO(b"data"), b64md5(b"data"), length=4)

    def test_download_of_missing_blob_is_an_error(self, tmp_path):
        store, _ = self.store({})
        with pytest.raises(DataError, match="isn't in the container"):
            store.download_to(RECENT_BLOB, str(tmp_path / "out"))

    def test_delete_sends_delete(self):
        store, opener = self.store({("DELETE", "/" + RECENT_BLOB): FakeResponse()})
        store.delete(RECENT_BLOB)
        assert opener.requests[0].get_method() == "DELETE"


class TestNewest:
    def test_folders_are_sorted_and_unique(self):
        names = [RECENT_BLOB, "recent/20261009T113005Z/Dinesafe.csv",
                 "recent/20261009T113005Z/other", "recent/loose"]
        assert folders(names, "recent/") == ["20261009T113005Z", "20261012T113012Z"]

    def test_newest_recent_is_the_last_folder(self):
        store = FakeStore()
        store.put("recent/20261009T113005Z/Dinesafe.csv", b"old", source_last_modified="2026-10-09")
        store.put(RECENT_BLOB, b"new", source_last_modified="2026-10-12")
        path, info = newest_recent(store)
        assert path == RECENT_BLOB
        assert info.metadata["source_last_modified"] == "2026-10-12"

    def test_newest_recent_of_empty_zone_is_none(self):
        assert newest_recent(FakeStore()) is None

    def test_newest_historical_lists_its_csvs(self):
        store = FakeStore()
        for name in ("dinesafe_hist_2001.csv", "dinesafe_hist_2002.csv", "_SUCCESS"):
            store.put(f"historical/20261012T113012Z/{name}", b"x")
        folder, names = newest_historical(store)
        assert folder == "historical/20261012T113012Z/"
        assert names == ["historical/20261012T113012Z/dinesafe_hist_2001.csv",
                         "historical/20261012T113012Z/dinesafe_hist_2002.csv"]

    # Review focus 1: an ingest that died partway leaves a folder without _SUCCESS.
    def test_newest_historical_ignores_folders_without_success(self):
        store = FakeStore()
        for name in ("dinesafe_hist_2001.csv", "_SUCCESS"):
            store.put(f"historical/20260601T113002Z/{name}", b"x")
        store.put("historical/20261012T113012Z/dinesafe_hist_2001.csv", b"partial")
        folder, _ = newest_historical(store)
        assert folder == "historical/20260601T113002Z/"

    def test_newest_historical_of_empty_zone_is_none(self):
        assert newest_historical(FakeStore()) is None


NOW = datetime.datetime(2026, 10, 12, 11, 30, 12, tzinfo=datetime.timezone.utc)


def resolver(recent_modified="2026-10-12T09:14:00"):
    def resolve():
        return {"recent": {"url": RECENT_URL, "last_modified": recent_modified},
                "historical": {"url": HIST_URL, "last_modified": "2026-07-06T13:07:17"}}
    return resolve


# Member names as in the real ZIP.
HIST_MEMBERS = ("Dinesafe Historical data/dinesafe_hist_2001.csv",
                "Dinesafe Historical data/dinesafe_hist_2002.csv")


def downloader(tmp_path, recent_header=RECENT_HEADER, recent_extra=b"",
               hist_members=HIST_MEMBERS, compression=_zipfile.ZIP_STORED, patch_zip=None):
    """Serves a valid recent CSV and a 2-file historical ZIP. Records URLs.
    patch_zip, if given, rewrites the ZIP's bytes (a bytearray) in place."""
    src = tmp_path / "src"
    src.mkdir(exist_ok=True)
    recent = write_csv(src / "dinesafe.csv", recent_header, MIN_RECENT_ROWS)
    if recent_extra:
        recent.write_bytes(recent.read_bytes() + recent_extra)
    zpath = src / "hist.zip"
    with _zipfile.ZipFile(zpath, "w", compression) as zf:
        for i, member in enumerate(hist_members):
            h = write_csv(src / f"member_{i}.csv", HIST_HEADER, MIN_HISTORICAL_ROWS)
            zf.write(h, member)
        zf.writestr("Dinesafe Historical data/", "")  # the ZIP also lists the folder itself
        zf.writestr("readme.txt", "not a csv")
    if patch_zip:
        raw = bytearray(zpath.read_bytes())
        patch_zip(raw)
        zpath.write_bytes(bytes(raw))
    calls = []

    def download(url, path):
        calls.append(url)
        shutil.copy(recent if url.endswith("dinesafe.csv") else zpath, path)

    download.calls = calls
    return download


def seeded(tmp_path):
    """A raw zone after one ingest on October 9."""
    store = FakeStore()
    ingest(store, resolve=resolver("2026-10-09T08:00:00"), download=downloader(tmp_path),
           now=datetime.datetime(2026, 10, 9, 11, 30, 5, tzinfo=datetime.timezone.utc))
    store.uploads.clear()
    return store


class TestIngest:
    def test_first_ingest_uploads_historical_then_success_then_recent(self, tmp_path):
        store = FakeStore()
        path = ingest(store, resolve=resolver(), download=downloader(tmp_path), now=NOW)
        assert path == RECENT_BLOB
        assert store.uploads == [
            f"historical/{STAMP}/dinesafe_hist_2001.csv",
            f"historical/{STAMP}/dinesafe_hist_2002.csv",
            f"historical/{STAMP}/_SUCCESS",
            RECENT_BLOB,
        ]
        assert store.blobs[path][1] == {"source_last_modified": "2026-10-12T09:14:00"}

    def test_not_newer_downloads_nothing(self, tmp_path):
        store = seeded(tmp_path)
        dl = downloader(tmp_path)
        assert ingest(store, resolve=resolver("2026-10-09T08:00:00"), download=dl, now=NOW) is None
        assert dl.calls == []
        assert store.uploads == []

    def test_newer_uploads_a_new_recent_folder_only(self, tmp_path):
        store = seeded(tmp_path)
        dl = downloader(tmp_path, recent_extra=b"x\n")
        assert ingest(store, resolve=resolver(), download=dl, now=NOW) == RECENT_BLOB
        assert dl.calls == [RECENT_URL]
        assert store.uploads == [RECENT_BLOB]

    def test_force_with_same_content_uploads_nothing(self, tmp_path):
        store = seeded(tmp_path)
        dl = downloader(tmp_path)
        assert ingest(store, force=True, resolve=resolver("2026-10-09T08:00:00"),
                      download=dl, now=NOW) is None
        assert dl.calls == [RECENT_URL]
        assert store.uploads == []

    def test_republished_same_content_records_the_newer_date(self, tmp_path):
        # Toronto can publish the same file again with a newer last_modified.
        # Recording that date on the newest blob stops every later run from
        # downloading it again, and check_fresh sees Toronto still publishes.
        store = seeded(tmp_path)
        newest = "recent/20261009T113005Z/Dinesafe.csv"
        assert ingest(store, resolve=resolver(), download=downloader(tmp_path), now=NOW) is None
        assert store.uploads == []
        assert store.blobs[newest][1] == {"source_last_modified": "2026-10-12T09:14:00"}
        dl = downloader(tmp_path)
        ingest(store, resolve=resolver(), download=dl, now=NOW)
        assert dl.calls == []

    def test_stored_future_date_does_not_block_new_data(self, tmp_path):
        store = seeded(tmp_path)
        newest = "recent/20261009T113005Z/Dinesafe.csv"
        store.set_metadata(newest, {"source_last_modified": "9999-01-01T00:00:00"})
        # Even when Toronto's file is the same, the wrong date is replaced.
        assert ingest(store, resolve=resolver(), download=downloader(tmp_path), now=NOW) is None
        assert store.blobs[newest][1] == {"source_last_modified": "2026-10-12T09:14:00"}

    def test_force_with_new_content_uploads(self, tmp_path):
        store = seeded(tmp_path)
        dl = downloader(tmp_path, recent_extra=b"x\n")
        path = ingest(store, force=True, resolve=resolver("2026-10-09T08:00:00"), download=dl, now=NOW)
        assert path == RECENT_BLOB

    def test_historical_flag_redownloads_the_zip(self, tmp_path):
        store = seeded(tmp_path)
        dl = downloader(tmp_path)
        ingest(store, historical=True, resolve=resolver("2026-10-09T08:00:00"), download=dl, now=NOW)
        assert dl.calls == [HIST_URL]
        assert f"historical/{STAMP}/_SUCCESS" in store.uploads

    # The next load would delete the years of a file that's missing. Members
    # that don't end in .csv are skipped, so a renamed file is missing too.
    @pytest.mark.parametrize("members", [
        ("dinesafe_hist_2001.csv",),
        ("dinesafe_hist_2001.csv", "dinesafe_hist_2002.CSV"),
    ])
    def test_historical_zip_without_an_earlier_file_uploads_nothing(self, tmp_path, members):
        store = seeded(tmp_path)
        with pytest.raises(DataError, match="has no dinesafe_hist_2002.csv, but historical/20261009T113005Z/ does"):
            ingest(store, historical=True, resolve=resolver("2026-10-09T08:00:00"),
                   download=downloader(tmp_path, hist_members=members), now=NOW)
        assert store.uploads == []

    def test_incomplete_historical_folder_is_downloaded_again(self, tmp_path):
        store = FakeStore()
        store.put("recent/20261009T113005Z/Dinesafe.csv", b"r", source_last_modified="2026-10-12T09:14:00")
        store.put("historical/20261009T113005Z/dinesafe_hist_2001.csv", b"partial")
        dl = downloader(tmp_path)
        ingest(store, resolve=resolver(), download=dl, now=NOW)
        assert dl.calls == [HIST_URL]

    def test_failed_validation_uploads_nothing(self, tmp_path):
        store = FakeStore()
        bad = RECENT_HEADER.replace("estId", "establishmentId")
        with pytest.raises(DataError, match="estId"):
            ingest(store, resolve=resolver(), download=downloader(tmp_path, recent_header=bad), now=NOW)
        assert store.uploads == []

    def test_bad_zip_is_a_data_error_and_uploads_nothing(self, tmp_path):
        good = downloader(tmp_path)

        def download(url, path):
            good(url, path)
            if url.endswith(".zip"):
                with open(path, "wb") as f:
                    f.write(b"<html>maintenance</html>")

        store = FakeStore()
        with pytest.raises(DataError, match="ZIP"):
            ingest(store, resolve=resolver(), download=download, now=NOW)
        assert store.uploads == []

    # Review finding: ZipFile() only parses the central directory, so member
    # corruption shows up only once a member is read.
    @pytest.mark.parametrize("patch_zip, compression", [
        (lambda z: flip_member_byte(z, 200), _zipfile.ZIP_STORED),       # CRC mismatch
        (lambda z: flip_member_byte(z, 20), _zipfile.ZIP_DEFLATED),      # corrupt deflate stream
        (lambda z: patch_central(z, 8, "<H", 0x1), _zipfile.ZIP_STORED),  # encrypted
        (lambda z: patch_central(z, 10, "<H", 99), _zipfile.ZIP_STORED),  # unknown compression
        (lambda z: z.__setitem__(slice(0, 4), b"XXXX"), _zipfile.ZIP_STORED),  # bad local header
    ], ids=["crc", "deflate", "encrypted", "compression", "local-header"])
    def test_corrupt_member_is_a_data_error_and_uploads_nothing(self, tmp_path, patch_zip, compression):
        store = FakeStore()
        with pytest.raises(DataError, match="dinesafe_hist_2001.csv"):
            ingest(store, resolve=resolver(), now=NOW,
                   download=downloader(tmp_path, compression=compression, patch_zip=patch_zip))
        assert store.uploads == []

    def test_open_member_passes_body_errors_through(self, tmp_path):
        # Only zf.open is translated; a RuntimeError from the caller's body
        # (e.g. a failed Blob upload) must not be reported as a bad ZIP member.
        zpath = tmp_path / "z.zip"
        with _zipfile.ZipFile(zpath, "w") as zf:
            zf.writestr("a.csv", "x")
        with _zipfile.ZipFile(zpath) as zf, pytest.raises(RuntimeError, match="upload failed"):
            with _open_member(zf, zf.getinfo("a.csv")):
                raise RuntimeError("upload failed")

    def test_member_shorter_than_its_header_is_a_data_error(self, tmp_path):
        # A stored member whose central file_size overstates its data: zipfile
        # returns the real bytes without complaint, so ingest must count them.
        def grow_file_size(z):
            size = struct.unpack_from("<I", z, central_offset(z) + 24)[0]
            patch_central(z, 24, "<I", size + 10)

        store = FakeStore()
        with pytest.raises(DataError, match="ZIP header says"):
            ingest(store, resolve=resolver(), now=NOW, download=downloader(tmp_path, patch_zip=grow_file_size))
        assert store.uploads == []

    def test_member_over_the_size_cap_is_a_data_error(self, tmp_path, monkeypatch):
        monkeypatch.setattr("data.MAX_HISTORICAL_BYTES", 1000)
        store = FakeStore()
        with pytest.raises(DataError, match="limit"):
            ingest(store, resolve=resolver(), download=downloader(tmp_path), now=NOW)
        assert store.uploads == []

    def test_duplicate_member_names_are_a_data_error(self, tmp_path):
        store = FakeStore()
        members = ("2020/dinesafe.csv", "2021/dinesafe.csv")
        with pytest.raises(DataError, match="more than one dinesafe.csv"):
            ingest(store, resolve=resolver(), download=downloader(tmp_path, hist_members=members), now=NOW)
        assert store.uploads == []

    def test_unchanged_recent_is_deleted_before_historical_upload(self, tmp_path):
        store = seeded(tmp_path)
        tmp_dirs = []
        dl = downloader(tmp_path)

        def download(url, path):
            tmp_dirs.append(tmp_path.__class__(path).parent)
            dl(url, path)

        seen = []
        orig_upload = store.upload

        def check_upload(*args, **kwargs):
            seen.extend(p.name for p in tmp_dirs[-1].iterdir())
            return orig_upload(*args, **kwargs)

        store.upload = check_upload
        assert ingest(store, force=True, historical=True, resolve=resolver("2026-10-09T08:00:00"),
                      download=download, now=NOW) is None
        assert seen and "Dinesafe.csv" not in seen

    def test_historical_never_writes_member_files_to_tmp(self, tmp_path, monkeypatch):
        store = seeded(tmp_path)
        dl = downloader(tmp_path)
        tmp_dirs = []
        seen_files = []

        def snapshot():
            seen_files.extend(p.name for p in tmp_dirs[-1].rglob("*") if p.is_file())

        def download(url, path):
            tmp_dirs.append(tmp_path.__class__(path).parent)
            dl(url, path)

        orig_validate = validate_csv

        def check_validate(*args, **kwargs):
            snapshot()
            return orig_validate(*args, **kwargs)

        orig_upload = store.upload

        def check_upload(*args, **kwargs):
            snapshot()
            return orig_upload(*args, **kwargs)

        monkeypatch.setattr("data.validate_csv", check_validate)
        store.upload = check_upload
        ingest(store, historical=True, resolve=resolver("2026-10-09T08:00:00"), download=download, now=NOW)
        assert set(seen_files) == {"historical.zip"}


def _first_header(z, signature):
    return bytes(z).index(signature)


def central_offset(z):
    """Offset of the first central directory header, for dinesafe_hist_2001.csv."""
    return _first_header(z, b"PK\x01\x02")


def patch_central(z, field, fmt, value):
    struct.pack_into(fmt, z, central_offset(z) + field, value)


def flip_member_byte(z, at):
    """Corrupt byte `at` of the first member's data."""
    local = _first_header(z, b"PK\x03\x04")
    name_len, extra_len = struct.unpack_from("<HH", z, local + 26)
    z[local + 30 + name_len + extra_len + at] ^= 0xFF


class TestPrune:
    def fill(self, count):
        store = FakeStore()
        for day in range(count):
            store.put(f"recent/202601{day + 1:02d}T000000Z/Dinesafe.csv", b"x")
        return store

    def test_keeps_the_newest(self):
        store = self.fill(KEEP_RECENT + 2)
        prune_recent(store)
        assert store.deleted == ["recent/20260101T000000Z/Dinesafe.csv",
                                 "recent/20260102T000000Z/Dinesafe.csv"]
        assert len(store.list("recent/")) == KEEP_RECENT

    def test_ingest_prunes_after_upload(self, tmp_path):
        store = self.fill(KEEP_RECENT)
        for name in ("dinesafe_hist_2001.csv", "_SUCCESS"):
            store.put(f"historical/20260101T000000Z/{name}", b"x")
        ingest(store, resolve=resolver(), download=downloader(tmp_path), now=NOW)
        assert store.deleted == ["recent/20260101T000000Z/Dinesafe.csv"]


class TestCheckFresh:
    def store(self, modified):
        store = FakeStore()
        store.put(RECENT_BLOB, b"x", source_last_modified=modified)
        return store

    def test_ten_days_is_fresh(self):
        check_fresh(self.store("2026-10-02T11:30:12"), now=NOW)

    def test_older_than_ten_days_is_stale(self):
        with pytest.raises(DataError, match="10 days"):
            check_fresh(self.store("2026-10-02T11:30:11"), now=NOW)

    def test_missing_metadata_is_an_error(self):
        store = FakeStore()
        store.put(RECENT_BLOB, b"x")
        with pytest.raises(DataError, match="source_last_modified"):
            check_fresh(store, now=NOW)

    # Clocks can differ a little, but a later date than that is a mistake that
    # would hide stale data until it passes.
    def test_date_up_to_a_day_ahead_is_fresh(self):
        check_fresh(self.store("2026-10-13T11:30:12"), now=NOW)

    def test_date_more_than_a_day_ahead_is_an_error(self):
        with pytest.raises(DataError, match="in the future"):
            check_fresh(self.store("2026-10-13T11:30:13"), now=NOW)

    def test_unparseable_metadata_is_an_error(self):
        with pytest.raises(DataError, match="not-a-date"):
            check_fresh(self.store("not-a-date"), now=NOW)

    def test_empty_zone_is_an_error(self):
        with pytest.raises(DataError, match="recent/ is empty"):
            check_fresh(FakeStore(), now=NOW)


class TestIngestSteps:
    def test_stage_recent_returns_path_and_md5_for_a_changed_file(self, tmp_path):
        store = seeded(tmp_path)
        tmp = tmp_path / "tmp"
        tmp.mkdir()
        staged = _stage_recent(RECENT_URL, str(tmp), newest_recent(store),
                               downloader(tmp_path, recent_extra=b"x\n"))
        path, md5 = staged
        assert path == str(tmp / "Dinesafe.csv")
        with open(path, "rb") as f:
            assert md5 == b64md5(f.read())

    def test_stage_recent_deletes_an_unchanged_file(self, tmp_path):
        store = seeded(tmp_path)
        tmp = tmp_path / "tmp"
        tmp.mkdir()
        assert _stage_recent(RECENT_URL, str(tmp), newest_recent(store),
                             downloader(tmp_path)) is None
        assert list(tmp.iterdir()) == []

    def test_upload_historical_uploads_members_then_success_and_removes_zip(self, tmp_path):
        tmp = tmp_path / "tmp"
        tmp.mkdir()
        zip_path, staged = _download_historical(HIST_URL, str(tmp), downloader(tmp_path))
        store = FakeStore()
        _upload_historical(store, STAMP, zip_path, staged)
        assert store.uploads == [
            f"historical/{STAMP}/dinesafe_hist_2001.csv",
            f"historical/{STAMP}/dinesafe_hist_2002.csv",
            f"historical/{STAMP}/_SUCCESS",
        ]
        assert list(tmp.iterdir()) == []
