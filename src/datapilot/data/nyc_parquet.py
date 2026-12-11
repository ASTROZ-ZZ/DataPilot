"""Sample, register, and independently verify the approved TLC Parquet."""

import argparse
import csv
import hashlib
import json
import math
import random
import resource
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pyarrow.parquet as pq

from datapilot.data.nyc_taxi import _AGGREGATE, _SCHEMAS, END, SOURCE_ID, START
from datapilot.engine import DuckDBEngine, QueryRequest
from datapilot.engine.clickhouse import ClickHouseEngine
from datapilot.engine.clickhouse_http import local_connections
from datapilot.engine.clickhouse_ingest import publish_clickhouse
from datapilot.engine.ingest import import_fixture
from datapilot.engine.models import QueryStatus, sql_fingerprint

SEED = 42
SAMPLE_LIMIT = 100_000
RSS_LIMIT = 512 * 1024**2
_COLUMNS = ["tpep_pickup_datetime", "fare_amount", "total_amount"]
_DAILY = (
    "SELECT pickup_date, COUNT(*) AS records, SUM(fare_cents) AS metered_fare_cents, "
    "SUM(total_cents) AS recorded_charge_cents FROM trips "
    "GROUP BY pickup_date ORDER BY pickup_date"
)


def _digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _rss():
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return value if sys.platform == "darwin" else value * 1024


def _amount(value):
    cents = Decimal(str(value)) * 100
    normalized = cents.to_integral_value(rounding=ROUND_HALF_UP)
    if abs(cents - normalized) > Decimal("0.0001"):
        raise ValueError("off_cent")
    return int(normalized), normalized != cents


def scan(path: Path, *, limit: int = SAMPLE_LIMIT, seed: int = SEED):
    if not 1 <= limit <= SAMPLE_LIMIT:
        raise ValueError("Invalid sample capacity.")
    stream = pq.ParquetFile(path, pre_buffer=False)
    picker = random.Random(seed)
    counters = Counter()
    population_days = Counter()
    reservoir = []
    for batch in stream.iter_batches(
        batch_size=32768, columns=_COLUMNS, use_threads=False
    ):
        if _rss() > RSS_LIMIT:
            raise MemoryError("Sampling exceeded the approved RSS soft stop.")
        for stamp, fare, total in zip(
            *(column.to_pylist() for column in batch.columns), strict=True
        ):
            counters["scanned"] += 1
            fields = set()
            day = stamp.date() if stamp else None
            if not day:
                fields.add("missing_pickup_date")
            elif not START <= day < END:
                fields.add("outside_january")
            if fare is None or total is None:
                fields.add("missing_amount")
            if any(
                value is not None and not math.isfinite(value)
                for value in (fare, total)
            ):
                fields.add("nonfinite_amount")
            finite = [
                value
                for value in (fare, total)
                if value is not None and math.isfinite(value)
            ]
            if any(value < 0 for value in finite):
                fields.add("negative_amount")
            if any(value > 100_000 for value in finite):
                fields.add("out_of_range_amount")
            if fields:
                counters.update(fields)
                counters["excluded"] += 1
                continue
            try:
                fare_cents, fare_adjusted = _amount(fare)
                total_cents, total_adjusted = _amount(total)
            except ValueError:
                counters.update(("precision_anomaly", "excluded"))
                continue
            counters["rounded_noise"] += fare_adjusted or total_adjusted
            counters["zero_amount"] += fare_cents == 0 or total_cents == 0
            counters["eligible"] += 1
            population_days[day.isoformat()] += 1
            row = (counters["scanned"], day.isoformat(), fare_cents, total_cents)
            if len(reservoir) < limit:
                reservoir.append(row)
            else:
                selected = picker.randrange(counters["eligible"])
                if selected < limit:
                    reservoir[selected] = row
    if _rss() > RSS_LIMIT:
        raise MemoryError("Sampling exceeded the approved RSS soft stop.")
    if counters["scanned"] != stream.metadata.num_rows or not reservoir:
        raise ValueError("Invalid scan coverage.")
    assert counters["eligible"] + counters["excluded"] == counters["scanned"]
    return sorted(reservoir), dict(counters), dict(sorted(population_days.items()))


def create_sample(root: Path):
    raw = root / "yellow_tripdata_2025-01.parquet"
    metadata = json.loads((root / "download.json").read_text())
    if raw.stat().st_size != metadata["bytes"] or _digest(raw) != metadata["sha256"]:
        raise ValueError("Raw snapshot differs from its observed download.")
    output = root / "sample"
    output.mkdir(mode=0o700)
    rows, quality, population_days = scan(raw)
    # Reproduce the selection without retaining another copy.
    repeated, repeated_quality, repeated_days = scan(raw)
    if (rows, quality, population_days) != (repeated, repeated_quality, repeated_days):
        raise ValueError("Sample could not be reproduced.")
    if raw.stat().st_size != metadata["bytes"] or _digest(raw) != metadata["sha256"]:
        raise ValueError("Raw snapshot changed during scanning.")
    csv_path = output / "trips.csv"
    with csv_path.open("x", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(_SCHEMAS["trips"].schema.names)
        writer.writerows(rows)
    manifest = {
        "source_id": SOURCE_ID,
        "synthetic": False,
        "currency": "USD",
        "scope": [START.isoformat(), END.isoformat()],
        "timezone": "America/New_York",
        "raw": metadata,
        "algorithm": "reservoir-r",
        "seed": SEED,
        "population_quality": quality,
        "quality_note": "Some exclusion categories overlap. Missing and zero counters are distinct.",
        "columns": _SCHEMAS["trips"].catalog_entry(),
        "eligible_by_date": population_days,
        "sample_by_date": dict(sorted(Counter(row[1] for row in rows).items())),
        "sample_rows": len(rows),
        "sample_sha256": _digest(csv_path),
        "sampling_peak_rss_bytes": _rss(),
        "reproduced": True,
    }
    serialized = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    (output / "manifest.json").write_text(serialized)
    (output / "expected.json").write_text(serialized)
    return manifest


def _sqlite(path):
    with (
        closing(sqlite3.connect(":memory:")) as database,
        path.open(newline="") as file,
    ):
        database.execute(
            "CREATE TABLE rows (pk INTEGER PRIMARY KEY, day TEXT, fare INTEGER, total INTEGER)"
        )
        reader = csv.DictReader(file)
        database.executemany(
            "INSERT INTO rows VALUES (?, ?, ?, ?)",
            (
                (
                    int(row["sample_row"]),
                    row["pickup_date"],
                    int(row["fare_cents"]),
                    int(row["total_cents"]),
                )
                for row in reader
            ),
        )
        whole = database.execute(
            "SELECT COUNT(*), SUM(fare), SUM(total), MIN(day), MAX(day) FROM rows"
        ).fetchall()
        daily = database.execute(
            "SELECT day, COUNT(*), SUM(fare), SUM(total) FROM rows GROUP BY day ORDER BY day"
        ).fetchall()
        return whole, daily


def verify_sample(root: Path, instance: Path):
    sample = root / "sample"
    manifest = json.loads((sample / "manifest.json").read_text())
    if manifest != json.loads((sample / "expected.json").read_text()) or manifest[
        "sample_sha256"
    ] != _digest(sample / "trips.csv"):
        raise ValueError("Sample checksum or import metadata differs.")
    sqlite = _sqlite(sample / "trips.csv")
    if sqlite[0][0][0] != manifest["sample_rows"]:
        raise ValueError("Sample row count differs from its manifest.")
    source = import_fixture(
        sample, root / "nyc.duckdb", SOURCE_ID, _SCHEMAS, synthetic=False
    )
    control, reader = local_connections(instance)
    published = publish_clickhouse(source, control)
    checks = {}
    try:
        with (
            DuckDBEngine([source]) as duck,
            ClickHouseEngine([published], reader, control) as click,
        ):
            for backend, engine in (("duckdb", duck), ("clickhouse", click)):
                items = {}
                for label, sql, expected in zip(
                    ("whole", "daily"), (_AGGREGATE, _DAILY), sqlite, strict=True
                ):
                    result = engine.execute_readonly(QueryRequest(SOURCE_ID, sql))
                    evidence = result.evidence
                    if (
                        evidence.status != QueryStatus.OK
                        or evidence.truncated
                        or evidence.snapshot_id != source.schema.snapshot_id
                        or evidence.source_id != SOURCE_ID
                        or not evidence.query_id
                        or not evidence.executed_sql_sha256
                        or evidence.executed_sql_sha256
                        != evidence.authorized_sql_sha256
                        or evidence.original_sql_sha256 != sql_fingerprint(sql)
                        or result.rows != tuple(expected)
                    ):
                        raise ValueError(
                            f"{backend} {label} failed evidence or independent SQL reconciliation."
                        )
                    items[label] = {
                        "query_id": evidence.query_id,
                        "snapshot_id": evidence.snapshot_id,
                        "sql_sha256": evidence.executed_sql_sha256,
                        "status": evidence.status,
                        "rows_returned": evidence.returned_rows,
                    }
                denied = engine.execute_readonly(
                    QueryRequest(SOURCE_ID, "DELETE FROM trips")
                )
                if (
                    denied.evidence.status != QueryStatus.REJECTED
                    or denied.evidence.execution_started
                ):
                    raise ValueError(
                        f"{backend} did not reject the verification write statement."
                    )
                checks[backend] = items
    finally:
        control.send(f"DROP DATABASE {published.database} SYNC")
    count, fare, total, start, end = sqlite[0][0]
    average = (Decimal(total) / count / 100).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    report = {
        "scope": "bounded sample only",
        "currency": "USD",
        "sample_rows": count,
        "metered_fare_cents": fare,
        "recorded_charge_cents": total,
        "average_charge_usd": str(average),
        "pickup_dates": [start, end],
        "daily": sqlite[1],
        "verification": checks,
        "sample_sha256": manifest["sample_sha256"],
    }
    (root / "verification.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    )
    formatted = f"""# NYC Yellow Taxi · 2025 年 1 月抽样报告

样本共 {count:,} 条通过质量检查的记录。接客日期覆盖 {start} 至 {end}。
计价器车费合计 {Decimal(fare) / 100:,.2f} USD。
记录收费合计 {Decimal(total) / 100:,.2f} USD，平均每条 {average:,.2f} USD。

记录收费未包含现金小费。数据不足以推定平台净收入。结果只描述抽中的记录。

SQLite、DuckDB 与 ClickHouse 对全样本及 {len(sqlite[1])} 个接客日逐项一致。
样本 SHA-256 为 `{manifest["sample_sha256"]}`。

| 引擎 | 全样本 Query ID | 按日 Query ID | 数据快照 |
|---|---|---|---|
"""
    for backend, evidence in checks.items():
        formatted += f"| {backend} | {evidence['whole']['query_id']} | {evidence['daily']['query_id']} | {evidence['whole']['snapshot_id']} |\n"
    (root / "report.md").write_text(formatted)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("sample", "verify"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--clickhouse-instance", type=Path)
    args = parser.parse_args()
    if args.phase == "sample":
        manifest = create_sample(args.root)
        print(
            json.dumps(
                {
                    k: manifest[k]
                    for k in (
                        "sample_rows",
                        "population_quality",
                        "sample_sha256",
                        "sampling_peak_rss_bytes",
                    )
                }
            )
        )
    else:
        if not args.clickhouse_instance:
            parser.error(
                "--clickhouse-instance is required for dual-engine verification."
            )
        report = verify_sample(args.root, args.clickhouse_instance)
        print(
            json.dumps(
                {
                    k: report[k]
                    for k in (
                        "sample_rows",
                        "metered_fare_cents",
                        "recorded_charge_cents",
                        "verification",
                    )
                }
            )
        )


if __name__ == "__main__":
    main()
