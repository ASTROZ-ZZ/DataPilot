"""Bounded input readers and trusted table materialization."""

import csv
import sys
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import PurePosixPath
from resource import RUSAGE_SELF, getrusage
from zipfile import ZipFile

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from datapilot.engine.catalog import quote_identifier as q
from datapilot.studio.specs import (
    MAX_CELL,
    MAX_COLS,
    MAX_ROWS,
    MIB,
    SQL_TYPES,
    StudioError,
)

_TYPES = {
    "text": pa.string(),
    "integer": pa.int64(),
    "decimal": pa.decimal128(24, 6),
    "date": pa.date32(),
    "timestamp": pa.timestamp("us"),
    "boolean": pa.bool_(),
}


def check_memory():
    rss = getrusage(RUSAGE_SELF).ru_maxrss
    if sys.platform != "darwin":
        rss *= 1024
    if rss > 512 * MIB:
        raise StudioError("import_limit", "Import worker exceeded its RSS guard.")


def _xls_rows(path, sheet):
    try:
        import defusedxml  # noqa: F401
        from openpyxl import load_workbook
    except ImportError:
        raise StudioError(
            "xlsx_unavailable", "Install the locked xlsx extra."
        ) from None
    with ZipFile(path) as book:
        info = book.infolist()
        if len(info) > 512 or sum(item.file_size for item in info) > 128 * MIB:
            raise StudioError(
                "import_limit", "Workbook expansion exceeds the space limit."
            )
        names = set()
        expanded = 0
        for item in info:
            name = item.filename
            lower = name.lower()
            if (
                name in names
                or name.startswith("/")
                or ".." in PurePosixPath(name).parts
                or item.flag_bits & 1
                or any(
                    word in lower
                    for word in (
                        "externallink",
                        "vbaproject",
                        "embeddings",
                        "activex",
                        "connections",
                    )
                )
            ):
                raise StudioError(
                    "invalid_format", "Workbook contains prohibited entries."
                )
            names.add(name)
            with book.open(item) as part:
                while chunk := part.read(65536):
                    expanded += len(chunk)
                    if expanded > 128 * MIB:
                        raise StudioError(
                            "import_limit",
                            "Workbook expansion exceeds the space limit.",
                        )
    with path.open("rb") as handle:
        yield from _sheet(
            load_workbook(handle, read_only=True, data_only=False, keep_links=False),
            sheet,
        )


def _sheet(workbook, sheet):
    try:
        if sheet is None and len(workbook.sheetnames) != 1:
            raise StudioError(
                "needs_sheet",
                "Select a worksheet from: " + ", ".join(workbook.sheetnames[:8]),
            )
        worksheet = workbook[sheet] if sheet is not None else workbook.active
        if worksheet.max_column is None or worksheet.max_column > MAX_COLS:
            raise StudioError(
                "invalid_schema",
                "Worksheet dimensions are missing or exceed the column limit.",
            )
        width = worksheet.max_column
        worksheet.reset_dimensions()
        for row in worksheet.iter_rows():
            if len(row) > width or any(cell.data_type in {"f", "e"} for cell in row):
                raise StudioError(
                    "invalid_format",
                    "Formula, erroneous or out-of-range workbook cells are unsupported.",
                )
            yield (*[cell.value for cell in row], *([None] * (width - len(row))))
    finally:
        workbook.close()


def _rows(path, kind, sheet):
    if kind == "csv":
        csv.field_size_limit(MAX_CELL)
        with path.open(encoding="utf-8-sig", newline="") as handle:
            prefix = handle.read(32768)
            handle.seek(0)
            try:
                dialect = csv.Sniffer().sniff(prefix, delimiters=",;\t")
            except csv.Error:
                dialect = "excel"
            yield from csv.reader(handle, dialect, strict=True)
    elif kind == "xlsx":
        yield from _xls_rows(path, sheet)
    else:
        parquet = pq.ParquetFile(path)
        if (
            parquet.metadata.num_rows > MAX_ROWS
            or parquet.metadata.num_columns > MAX_COLS
        ):
            raise StudioError(
                "import_limit", "Parquet dimensions exceed import limits."
            )
        if any(
            parquet.metadata.row_group(index).total_byte_size > 128 * MIB
            for index in range(parquet.metadata.num_row_groups)
        ):
            raise StudioError(
                "import_limit", "Parquet row group exceeds decoding limit."
            )
        if any(pa.types.is_nested(field.type) for field in parquet.schema_arrow):
            raise StudioError(
                "invalid_schema", "Nested Parquet columns are unsupported."
            )
        yield parquet.schema_arrow.names
        for batch in parquet.iter_batches(batch_size=512, use_threads=False):
            yield from zip(
                *(column.to_pylist() for column in batch.columns), strict=True
            )


def rows(path, kind, sheet):
    iterator = _rows(path, kind, sheet)
    header = next(iterator, ())
    if (
        not 1 <= len(header) <= MAX_COLS
        or any(
            not isinstance(x, str) or not x.strip() or len(x.strip()) > 120
            for x in header
        )
        or len({x.strip().casefold() for x in header}) != len(header)
    ):
        raise StudioError(
            "invalid_schema",
            "Headers must be nonempty, unique text labels within column limits.",
        )
    yield tuple(item.strip() for item in header)
    for index, row in enumerate(iterator, 1):
        if index > MAX_ROWS or any(
            isinstance(value, str)
            and (len(value.encode()) > MAX_CELL or "\x00" in value)
            for value in row
        ):
            raise StudioError("import_limit", "Row or text cell exceeds import limits.")
        if len(row) != len(header):
            raise StudioError(
                "invalid_schema", "A row does not match the declared column count."
            )
        if index % 512 == 0:
            check_memory()
        yield row


def convert(value, kind):
    if value is None or value == "":
        return None
    if kind == "text":
        return str(value)
    if kind == "boolean":
        candidate = str(value).strip().casefold()
        return {"true": True, "false": False, "1": True, "0": False}[candidate]
    if kind == "date":
        if isinstance(value, datetime):
            if value.time() != datetime.min.time():
                raise ValueError("Expected a date.")
            return value.date()
        return date.fromisoformat(str(value))
    if kind == "timestamp":
        result = datetime.fromisoformat(str(value))
        if result.tzinfo is None:
            raise ValueError("Timestamp requires an explicit offset.")
        return result.astimezone(UTC).replace(tzinfo=None)
    if kind == "integer":
        result = int(str(value))
        if not -(2**63) <= result < 2**63:
            raise ValueError("Integer out of range.")
        return result
    result = Decimal(str(value))
    if (
        not result.is_finite()
        or abs(result) >= Decimal("1e18")
        or result.quantize(Decimal("0.000001")) != result
    ):
        raise ValueError("Decimal exceeds its exact six-place contract.")
    return result


_CAST_ERRORS = (ValueError, KeyError, InvalidOperation)


def infer(values):
    present = [value for value in values if value is not None and value != ""]
    if present and not any(
        isinstance(v, str) and v.startswith("0") and len(v) > 1 and v.isdigit()
        for v in present
    ):
        for candidate in ("integer", "decimal", "date", "timestamp", "boolean"):
            try:
                for value in present:
                    convert(value, candidate)
                return candidate
            except _CAST_ERRORS:
                continue
    return "text"


def load_table(connection, table, iterator):
    from itertools import islice

    header = next(iterator)
    if tuple(c.label for c in table.columns) != header:
        raise StudioError(
            "invalid_schema", "Confirmed columns differ from the file header."
        )
    columns = [
        f"{q(c.name)} {SQL_TYPES[c.type]}" + ("" if c.nullable else " NOT NULL")
        for c in table.columns
    ]
    names = [c.name for c in table.columns]
    kinds = [_TYPES[c.type] for c in table.columns]
    if not table.primary_key:
        names.append("row_key")
        kinds.append(pa.int64())
        columns.append('"row_key" BIGINT')
    primary = table.primary_key or ("row_key",)
    columns.append(f"PRIMARY KEY ({', '.join(map(q, primary))})")
    connection.execute(f"CREATE TABLE {q(table.name)} ({', '.join(columns)})")
    schema = pa.schema(zip(names, kinds, strict=True))
    count = 0
    missing = dict.fromkeys(names, 0)
    while batch := list(islice(iterator, 512)):
        matrix = [[] for _ in names]
        for row in batch:
            count += 1
            for values, spec, raw in zip(matrix, table.columns, row):
                try:
                    value = convert(raw, spec.type)
                except _CAST_ERRORS:
                    raise StudioError(
                        "invalid_value",
                        f"Row {count}, field {spec.name}: type mismatch.",
                    ) from None
                missing[spec.name] += value is None
                values.append(value)
            if not table.primary_key:
                matrix[-1].append(count)
        arrow = pa.Table.from_arrays(matrix, schema=schema)
        connection.register("_incoming", arrow)
        try:
            connection.execute(f"INSERT INTO {q(table.name)} SELECT * FROM _incoming")
        finally:
            connection.unregister("_incoming")
    if not count:
        raise StudioError("empty_source", "No data rows found.")
    return {"rows": count, "missing": missing}


def verify_relations(connection, relations):
    for rel in relations:
        value = connection.execute(
            f"SELECT COUNT(*) FROM {q(rel.child)} AS c LEFT JOIN {q(rel.parent)} AS p "
            f"ON c.{q(rel.field)} = p.{q(rel.key)} WHERE "
            f"c.{q(rel.field)} IS NOT NULL AND p.{q(rel.key)} IS NULL"
        ).fetchone()[0]
        if value:
            raise StudioError(
                "invalid_relation",
                f"Foreign key {rel.child}.{rel.field} has {value} unmatched nonempty rows.",
            )


def connect(path):
    return duckdb.connect(
        path,
        config={
            "memory_limit": "256MiB",
            "threads": "2",
            "max_temp_directory_size": "0B",
            "enable_external_access": "false",
        },
    )
