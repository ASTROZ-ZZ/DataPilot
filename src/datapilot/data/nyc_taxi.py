"""Verify an approved, bounded NYC TLC public sample through the governed engine."""

import argparse
import csv
import json
import sqlite3
from contextlib import closing
from dataclasses import asdict
from datetime import date
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

import pyarrow as pa

from datapilot.data.schema import TableSpec
from datapilot.engine import DuckDBEngine, QueryRequest
from datapilot.engine.ingest import import_fixture
from datapilot.engine.models import QueryStatus

DATASET = "https://data.cityofnewyork.us/resource/irx2-vgm4.json"
SOURCE_ID = "nyc_taxi_yellow_sample"
MAX_BYTES = 10 * 1024**2
MAX_ROWS = 10_000
START = date(2025, 1, 1)
END = date(2025, 2, 1)
_PARAMETERS = {
    "$select": "date_trunc_ymd(tpep_pickup_datetime) AS pickup_date, fare_amount, total_amount",
    "$where": "tpep_pickup_datetime >= '2025-01-01T00:00:00' AND tpep_pickup_datetime < '2025-02-01T00:00:00'",
    "$order": ":id",
    "$limit": str(MAX_ROWS),
}
_SCHEMAS = {
    "trips": TableSpec(
        pa.schema(
            [
                pa.field("sample_row", pa.int64(), nullable=False),
                pa.field("pickup_date", pa.date32(), nullable=False),
                pa.field("fare_cents", pa.int64(), nullable=False),
                pa.field("total_cents", pa.int64(), nullable=False),
            ]
        ),
        ("sample_row",),
        "one normalized published trip record in the bounded public sample",
    )
}
_AGGREGATE = (
    "SELECT COUNT(*) AS records, SUM(fare_cents) AS metered_fare_cents, "
    "SUM(total_cents) AS recorded_charge_cents, MIN(pickup_date) AS first_day, "
    "MAX(pickup_date) AS last_day FROM trips WHERE pickup_date >= DATE '2025-01-01' "
    "AND pickup_date < DATE '2025-02-01'"
)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


def fetch(path: Path) -> None:
    if path.exists() or path.is_symlink():
        raise ValueError("Sample path already exists. Reuse the saved download.")
    request = Request(
        f"{DATASET}?{urlencode(_PARAMETERS)}", headers={"Accept": "application/json"}
    )
    with build_opener(_NoRedirect()).open(request, timeout=45) as response:
        content_length = response.headers.get("Content-Length")
        if content_length and int(content_length) >= MAX_BYTES:
            raise ValueError("Response advertises a size above the approved limit.")
        raw = response.read(MAX_BYTES)
    if len(raw) >= MAX_BYTES:
        raise ValueError("Response reached the approved transfer cap.")
    _records(raw)
    with path.open("xb") as file:
        file.write(raw)


def _records(raw):
    if len(raw) >= MAX_BYTES:
        raise ValueError("Sample exceeds transfer cap.")
    records = json.loads(raw, parse_float=Decimal)
    if not isinstance(records, list) or not 1 <= len(records) <= MAX_ROWS:
        raise ValueError("Unexpected sample size or response.")
    return records


def _cents(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        raise ValueError("Currency field missing.")
    cents = Decimal(value) * 100
    if (
        not cents.is_finite()
        or cents != cents.to_integral_value()
        or not 0 <= cents <= 10_000_000
    ):
        raise ValueError("Currency must be nonnegative, finite and cent-aligned.")
    return int(cents)


def verify(sample: Path) -> dict:
    with sample.open("rb") as stream:
        raw = stream.read(MAX_BYTES)
    records = _records(raw)
    rows = []
    dropped = {"malformed_or_outside_period": 0, "invalid_or_negative_amount": 0}
    for index, item in enumerate(records, 1):
        if not isinstance(item, dict) or item.keys() - {
            "pickup_date",
            "fare_amount",
            "total_amount",
        }:
            raise ValueError("Unexpected field in approved sample projection.")
        try:
            day = date.fromisoformat(item["pickup_date"].split("T", 1)[0])
            if not START <= day < END:
                raise ValueError
        except (KeyError, AttributeError, ValueError):
            dropped["malformed_or_outside_period"] += 1
            continue
        try:
            fare, total = (
                _cents(item.get("fare_amount")),
                _cents(item.get("total_amount")),
            )
        except (InvalidOperation, ValueError, TypeError):
            dropped["invalid_or_negative_amount"] += 1
            continue
        rows.append((index, day.isoformat(), fare, total))
    if not rows:
        raise ValueError("The sample contains no valid records.")

    with TemporaryDirectory(prefix="datapilot-nyc-") as directory:
        root = Path(directory)
        with (root / "trips.csv").open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(_SCHEMAS["trips"].schema.names)
            writer.writerows(rows)
        (root / "expected.json").write_text(
            json.dumps(
                {
                    "source_id": SOURCE_ID,
                    "synthetic": False,
                    "raw_sha256": sha256(raw).hexdigest(),
                }
            )
        )
        source = import_fixture(
            root, root / "nyc.duckdb", SOURCE_ID, _SCHEMAS, synthetic=False
        )
        with DuckDBEngine([source]) as engine:
            result = engine.execute_readonly(QueryRequest(SOURCE_ID, _AGGREGATE))

    with closing(sqlite3.connect(":memory:")) as db:
        db.execute(
            "CREATE TABLE sample (sample_row INTEGER PRIMARY KEY, day TEXT, fare INTEGER, total INTEGER)"
        )
        db.executemany("INSERT INTO sample VALUES (?, ?, ?, ?)", rows)
        expected = db.execute(
            "SELECT COUNT(*), SUM(fare), SUM(total), MIN(day), MAX(day) FROM sample"
        ).fetchone()
    if result.evidence.status != QueryStatus.OK or result.rows != (expected,):
        raise ValueError("Governed aggregate does not match the SQLite check.")
    return {
        "source": SOURCE_ID,
        "provider_url": DATASET,
        "provider_projection": _PARAMETERS,
        "currency": "USD",
        "sample_sha256": sha256(raw).hexdigest(),
        "sample_bytes": len(raw),
        "downloaded_rows": len(records),
        "accepted_rows": len(rows),
        "excluded": dropped,
        "metered_fare_cents": expected[1],
        "recorded_charge_cents": expected[2],
        "observed_pickup_days": [expected[3], expected[4]],
        "evidence": asdict(result.evidence),
        "verification": "independent_sqlite_aggregate",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fetch-approved", action="store_true")
    args = parser.parse_args()
    if args.fetch_approved:
        fetch(args.sample)
    report = verify(args.sample)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(
        json.dumps(
            {
                key: report[key]
                for key in ("accepted_rows", "sample_bytes", "verification")
            }
        )
    )


if __name__ == "__main__":
    main()
