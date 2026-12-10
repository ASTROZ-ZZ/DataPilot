import json
from collections import defaultdict
from collections.abc import Iterable
from contextlib import ExitStack
from datetime import date
from hashlib import file_digest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as arrow_csv
import pyarrow.parquet as pq

from datapilot.data.schema import RETAIL_TABLES

type FileFormat = Literal["csv", "parquet", "both", "monthly_parquet"]
type Row = dict[str, int | str | date]
type RetailBatch = tuple[str, list[Row]]


def write_retail_dataset(
    destination: Path,
    batches: Iterable[RetailBatch],
    metadata: dict[str, object],
    file_format: FileFormat,
) -> dict[str, object]:
    """Write complete batches to a staging directory and publish a manifest last."""
    if file_format not in ("csv", "parquet", "both", "monthly_parquet"):
        raise ValueError("Unsupported retail file format")
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"output already exists: {destination}")

    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".retail-", dir=destination.parent) as temporary:
        staging = Path(temporary)
        manifest = {
            **metadata,
            "file_format": file_format,
            "tables": _write_batches(staging, batches, file_format),
        }
        manifest_file = staging / "manifest.json"
        manifest_file.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

        destination.mkdir()
        published = []
        try:
            for file in staging.iterdir():
                if file != manifest_file:
                    published.append(file.rename(destination / file.name))
            manifest_file.rename(destination / manifest_file.name)
        except BaseException:
            for file in published:
                file.unlink(missing_ok=True)
            destination.rmdir()
            raise
    return manifest


def _write_batches(
    staging: Path, batches: Iterable[RetailBatch], file_format: FileFormat
) -> dict[str, dict[str, object]]:
    monthly = file_format == "monthly_parquet"
    formats = (
        ("csv", "parquet")
        if file_format == "both"
        else ("parquet",)
        if monthly
        else (file_format,)
    )
    paths = {
        table: {
            suffix: staging / f"{table}.{suffix}"
            for suffix in formats
            if not (table == "orders" and monthly)
        }
        for table in RETAIL_TABLES
    }
    counts = dict.fromkeys(RETAIL_TABLES, 0)
    min_date = max_date = None
    partitions = {}
    with ExitStack() as stack:
        month_writer = _MonthlyOrders(staging, stack) if monthly else None
        writers = {}
        for table, spec in RETAIL_TABLES.items():
            writers[table] = [
                stack.enter_context(
                    arrow_csv.CSVWriter(path, spec.schema)
                    if suffix == "csv"
                    else pq.ParquetWriter(path, spec.schema, compression="snappy")
                )
                for suffix, path in paths[table].items()
            ]
        for table, rows in batches:
            batch = pa.RecordBatch.from_pylist(rows, schema=RETAIL_TABLES[table].schema)
            for writer in writers[table]:
                writer.write_batch(batch)
            if table == "orders" and month_writer is not None:
                month_writer.write(rows)
            counts[table] += batch.num_rows
            if table == "orders" and batch.num_rows:
                limits = pc.min_max(batch.column("order_date")).as_py()
                min_date = min(min_date, limits["min"]) if min_date else limits["min"]
                max_date = max(max_date, limits["max"]) if max_date else limits["max"]
        if month_writer is not None:
            month_writer.flush()
            partitions = month_writer.counts

    tables = {}
    for table, spec in RETAIL_TABLES.items():
        tables[table] = {
            **spec.catalog_entry(),
            "row_count": counts[table],
            "files": {kind: _file_info(path) for kind, path in paths[table].items()},
        }
    tables["orders"]["date_sample"] = (
        {"min": min_date.isoformat(), "max": max_date.isoformat()} if min_date else None
    )
    if monthly:
        tables["orders"]["partitions"] = {
            month: {
                "row_count": count,
                **_file_info(staging / f"orders-{month}.parquet"),
            }
            for month, count in sorted(partitions.items())
        }
    return tables


class _MonthlyOrders:
    """One stable file per month, buffering at most 1,023 rows per open month."""

    def __init__(self, staging: Path, stack: ExitStack):
        self.staging = staging
        self.stack = stack
        self.schema = RETAIL_TABLES["orders"].schema
        self.buffers: dict[str, list[Row]] = defaultdict(list)
        self.writers: dict[str, pq.ParquetWriter] = {}
        self.counts: dict[str, int] = {}

    def write(self, rows: list[Row]) -> None:
        for row in rows:
            order_date = row["order_date"]
            assert isinstance(order_date, date)
            month = order_date.isoformat()[:7]
            self.buffers[month].append(row)
            if len(self.buffers) > 36:
                raise ValueError(
                    "Monthly Parquet supports at most 36 populated months."
                )
            if len(self.buffers[month]) == 1024:
                self._write_group(month)

    def _write_group(self, month: str) -> None:
        if month not in self.writers:
            path = self.staging / f"orders-{month}.parquet"
            self.writers[month] = self.stack.enter_context(
                pq.ParquetWriter(path, self.schema, compression="snappy")
            )
        rows = self.buffers[month]
        self.writers[month].write_batch(
            pa.RecordBatch.from_pylist(rows, schema=self.schema)
        )
        self.counts[month] = self.counts.get(month, 0) + len(rows)
        rows.clear()

    def flush(self) -> None:
        for month, rows in self.buffers.items():
            if rows:
                self._write_group(month)


def _file_info(path: Path) -> dict[str, str | int]:
    with path.open("rb") as source:
        checksum = file_digest(source, "sha256").hexdigest()
    return {"path": path.name, "bytes": path.stat().st_size, "sha256": checksum}
