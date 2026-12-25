"""Fakes and CSV builders shared by the dsv-pipeline tests."""
import base64
import csv
import hashlib
import io
import os
from email.message import Message
from urllib.error import HTTPError

from data import BlobInfo, DataError
from dinesafe_csv import EncodingDetector

# The header lines of the real files, written out in full on purpose: if
# Toronto changes a header, the tests should break, not follow the code.
# Recent Dinesafe.csv:
RECENT_HEADER = ("_id,unique_id,estId,oldEstId,estName,address,inspectionStatus,phone,inspectionDate,"
                 "observation,typeDesc,deficiencyDesc,severity,OutcomeDate,OutcomeDesc,amountFined,"
                 "latitude,longitude")
# Historical 2001 to 2019: every name in quotes.
HIST_HEADER = ('"Rec #","Establishment ID","Inspection ID","Establishment Name","Establishment Type",'
               '"Establishment Address","Latitude","Longitude","Establishment Status",'
               '"Min. Inspections Per Year","Infraction Details","Inspection Date","Severity","Action",'
               '"Outcome","Amount Fined"')
# Historical 2020 to 2022: the first name has a stray extra quote.
HIST_HEADER_2020_2022 = '"' + HIST_HEADER
# Historical 2023: no quotes at all.
HIST_HEADER_2023 = HIST_HEADER.replace('"', "")
RECENT_FIELDS = RECENT_HEADER.split(",")
HISTORICAL_FIELDS = HIST_HEADER_2023.split(",")


def b64md5(data):
    return base64.b64encode(hashlib.md5(data).digest()).decode()


def write_csv(path, header, rows, encoding="utf-8"):
    """A CSV with the given header and `rows` rows of "x" (for validate_csv)."""
    width = header.count(",") + 1
    lines = [header] + [",".join(["x"] * width) for _ in range(rows)]
    path.write_bytes(("\n".join(lines) + "\n").encode(encoding))
    return path


def _write_dicts(path, fields, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return path


def recent_row(est_id, date, **extra):
    """A recent-feed row shaped like the real one (8-decimal coordinates,
    "None" for empty values). Pass any column to override it."""
    return {"_id": "1", "unique_id": "0e2432862e567ea16f7020ed88c7776c", "estId": est_id, "oldEstId": "None",
            "estName": "# HASHTAG INDIA RESTAURANT", "address": "1871 O'Connor Dr None M4A 1X1",
            "inspectionStatus": "Pass", "phone": "4167522786", "inspectionDate": date,
            "observation": "One or more minor infractions were observed under the Food Premises Regulation during an inspection.",
            "typeDesc": "FAIL TO ENSURE EQUIPMENT SURFACE SANITIZED AS NECESSARY - SEC. 22",
            "deficiencyDesc": "05. MAINTENANCE / SANITATION OF NON-FOOD CONTACT SURFACES / EQUIPMENT",
            "severity": "M - Minor", "OutcomeDate": "", "OutcomeDesc": "None", "amountFined": "",
            "latitude": "43.72198563", "longitude": "-79.30349182", **extra}


def historical_row(est_id, date, **extra):
    """A historical row shaped like the real 2022 one (5-decimal coordinates,
    empty strings for empty values). Pass any column to override it."""
    return {"Rec #": "2", "Establishment ID": est_id, "Inspection ID": "104965345",
            "Establishment Name": "# HASHTAG INDIA RESTAURANT", "Establishment Type": "Food Take Out",
            "Establishment Address": "1871 O'CONNOR DR", "Latitude": "43.72199", "Longitude": "-79.30349",
            "Establishment Status": "Conditional Pass", "Min. Inspections Per Year": "3",
            "Infraction Details": "FOOD PREMISE NOT MAINTAINED WITH FOOD HANDLING ROOM IN SANITARY CONDITION - SEC. 7(1)(E) ",
            "Inspection Date": date, "Severity": "M - Minor", "Action": "Notice to Comply",
            "Outcome": "", "Amount Fined": "", **extra}


def dean_row(est_id, date, address, **extra):
    """A real "10 DEAN" row: a pass with no infractions. Its old ID is 10820991."""
    return recent_row(est_id, date, oldEstId="10820991", estName="10 DEAN", address=address,
                      phone="4166693025", typeDesc="None", deficiencyDesc="None", severity="None",
                      observation="No infractions were observed under the Food Premises Regulation during an inspection.",
                      latitude="43.654", longitude="-79.3751", **extra)


def recent_csv(path, rows):
    return _write_dicts(path, RECENT_FIELDS, rows)


def historical_csv(path, rows):
    return _write_dicts(path, HISTORICAL_FIELDS, rows)


class FakeResponse(io.BytesIO):
    length = None  # like a response with no Content-Length

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeOpener:
    """Records requests, reading a streamed body into req.body. Answers from {(method, suffix): FakeResponse | int},
    where suffix is the URL after the container URL, for example
    "/recent/x/Dinesafe.csv" or "?restype=container&comp=list&...".
    Unknown requests get 404."""

    CONTAINER = "https://a.blob.core.windows.net/dinesafe"

    def __init__(self, answers):
        self.answers = answers
        self.requests = []

    def __call__(self, req, timeout=None):
        req.body = req.data.read() if hasattr(req.data, "read") else req.data
        self.requests.append(req)
        suffix = req.full_url[len(self.CONTAINER):]
        answer = self.answers.get((req.get_method(), suffix), 404)
        if isinstance(answer, int):
            raise HTTPError(req.full_url, answer, "error", Message(), io.BytesIO(b""))
        return answer


class FakeStore:
    """In-memory raw zone with BlobStore's interface. Refuses overwrites,
    because the raw zone is append-only."""

    def __init__(self):
        self.blobs = {}  # {name: (bytes, metadata)}
        self.uploads = []
        self.deleted = []

    def put(self, name, data, **metadata):
        self.blobs[name] = (data, dict(metadata))

    def list(self, prefix):
        return {n: BlobInfo(dict(m), b64md5(b))
                for n, (b, m) in self.blobs.items() if n.startswith(prefix)}

    def download_to(self, name, path):
        if name not in self.blobs:
            raise DataError(f"{name} isn't in the container")
        body = self.blobs[name][0]
        with open(path, "wb") as f:
            f.write(body)
        detector = EncodingDetector()
        detector.feed(body)
        return detector.result()

    def upload(self, name, source, md5, metadata=None, length=None):
        assert name not in self.blobs, f"overwrote {name}"
        if isinstance(source, (str, os.PathLike)):
            with open(source, "rb") as f:
                body = f.read()
        else:
            body = source.read()
            assert length == len(body), f"wrong length for {name}"
        assert b64md5(body) == md5, f"wrong MD5 for {name}"
        self.blobs[name] = (body, dict(metadata or {}))
        self.uploads.append(name)

    def set_metadata(self, name, metadata):
        self.blobs[name] = (self.blobs[name][0], dict(metadata))

    def delete(self, name):
        del self.blobs[name]
        self.deleted.append(name)
