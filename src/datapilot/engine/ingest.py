import json
import os
import stat
from collections.abc import Collection, Mapping
from contextlib import contextmanager
from datetime import date
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO

import duckdb
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as arrow_csv
import pyarrow.parquet as parquet

from datapilot.data.schema import RETAIL_TABLES, TableSpec
from datapilot.engine.catalog import (
    DUCK_TYPES,
    RegisteredSource,
    allowed_schema,
    database_stamp,
    quote_identifier,
)
from datapilot.engine.models import EngineError, ErrorCode


@contextmanager
def _regular_file(path: Path):
    # Open the named local entry once for checking and reading.
    with os.fdopen(
        os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
    ) as file:
        if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
            raise OSError("Not a regular input file.")
        yield file


def _read_metadata(
    directory: Path, source_id: str, require_manifest: bool, *, synthetic: bool = True
) -> tuple[bytes, dict]:
    filename = "manifest.json" if require_manifest else "expected.json"
    with _regular_file(directory / filename) as file:
        raw = file.read(262_145)
    if len(raw) > 262_144:
        raise EngineError(ErrorCode.SOURCE, "Source metadata exceeds the size limit.")
    document = json.loads(raw)
    if document["source_id"] != source_id or document["synthetic"] is not synthetic:
        raise EngineError(ErrorCode.SOURCE, "Unexpected source identity.")
    if require_manifest and (
        document["generator_version"] != 1
        or set(document["tables"]) != set(RETAIL_TABLES)
    ):
        raise EngineError(ErrorCode.SOURCE, "Unsupported retail manifest structure.")
    return raw, document


def _create_table(connection, name: str, spec: TableSpec) -> None:
    fields = [
        f"{quote_identifier(field.name)} {DUCK_TYPES[field.type]} NOT NULL"
        for field in spec.schema
    ]
    primary_key = ", ".join(map(quote_identifier, spec.primary_key))
    fields.append(f"PRIMARY KEY ({primary_key})")
    for column, parent, key in spec.foreign_keys:
        fields.append(
            f"FOREIGN KEY ({quote_identifier(column)}) REFERENCES "
            f"{quote_identifier(parent)} ({quote_identifier(key)})"
        )
    connection.execute(f"CREATE TABLE {quote_identifier(name)} ({', '.join(fields)})")


def _load_table(
    connection,
    file: BinaryIO,
    name: str,
    spec: TableSpec,
    kind: str,
    month: str | None = None,
) -> int:
    if kind == "csv":
        reader = arrow_csv.open_csv(
            file, convert_options=arrow_csv.ConvertOptions(column_types=spec.schema)
        )
        if reader.schema.names != spec.schema.names:
            raise EngineError(
                ErrorCode.SOURCE, "CSV fields do not match the registered schema."
            )
        batches = reader
    else:
        reader = parquet.ParquetFile(file)
        if not reader.schema_arrow.equals(spec.schema):
            raise EngineError(
                ErrorCode.SOURCE, "Parquet schema does not match the registered schema."
            )
        batches = reader.iter_batches(batch_size=4096)
    count = 0
    for batch in batches:
        if month is not None:
            dates = pc.min_max(batch.column("order_date")).as_py()
            if any(
                value is None or value.isoformat()[:7] != month
                for value in dates.values()
            ):
                raise EngineError(
                    ErrorCode.SOURCE, "Order date does not match its monthly partition."
                )
        connection.register("_datapilot_import", pa.Table.from_batches([batch]))
        try:
            connection.execute(
                f"INSERT INTO {quote_identifier(name)} SELECT * FROM _datapilot_import"
            )
        finally:
            connection.unregister("_datapilot_import")
        count += batch.num_rows
    return count


def _table_files(
    name: str, kind: str, table: dict | None
) -> list[tuple[str, str | None, dict | None]]:
    if kind != "monthly_parquet":
        entry = table["files"][kind] if table is not None else None
        return [(f"{name}.{kind}", None, entry)]
    if table is None:
        raise EngineError(ErrorCode.SOURCE, "Monthly sources require a manifest.")
    if name != "orders":
        return [(f"{name}.parquet", None, table["files"]["parquet"])]
    parts = table["partitions"]
    if not isinstance(parts, dict) or len(parts) > 36 or table["files"]:
        raise EngineError(ErrorCode.SOURCE, "Invalid monthly partition list.")
    files = []
    for label, entry in sorted(parts.items()):
        if date.fromisoformat(f"{label}-01").isoformat()[:7] != label:
            raise EngineError(ErrorCode.SOURCE, "Invalid monthly partition label.")
        if type(entry["row_count"]) is not int or entry["row_count"] <= 0:
            raise EngineError(ErrorCode.SOURCE, "Invalid monthly partition row count.")
        files.append((f"orders-{label}.parquet", label, entry))
    return files


@contextmanager
def _verified_file(directory: Path, filename: str, entry: dict | None):
    with _regular_file(directory / filename) as file:
        before = os.fstat(file.fileno())
        digest = file_digest(file, "sha256").hexdigest()
        size = before.st_size
        if entry is not None and (
            entry["path"] != filename
            or entry["bytes"] != size
            or entry["sha256"] != digest
        ):
            raise EngineError(ErrorCode.SOURCE, "Retail manifest or checksum mismatch.")
        file.seek(0)
        yield file, digest
        after = os.fstat(file.fileno())
        if (before.st_mtime_ns, before.st_ctime_ns, size) != (
            after.st_mtime_ns,
            after.st_ctime_ns,
            after.st_size,
        ):
            raise EngineError(ErrorCode.SOURCE, "Retail input changed during import.")


def import_retail(
    directory: Path,
    database: Path,
    *,
    source_id: str = "demo_retail",
    kind: str = "parquet",
    grants: Mapping[str, Collection[str]] | None = None,
) -> RegisteredSource:
    """Materialize a trusted retail folder and publish a new database without overwrite."""
    if source_id not in {"demo_retail", "retail_gold"} or kind not in {
        "csv",
        "parquet",
        "monthly_parquet",
    }:
        raise EngineError(ErrorCode.SOURCE, "Unsupported retail source or data format.")
    if source_id == "retail_gold" and kind != "csv":
        raise EngineError(ErrorCode.SOURCE, "The trusted golden fixture uses CSV.")
    return _materialize(
        directory,
        database,
        source_id,
        kind,
        grants,
        RETAIL_TABLES,
        require_manifest=source_id == "demo_retail",
    )


def import_fixture(
    directory: Path,
    database: Path,
    source_id: str,
    specs: Mapping[str, TableSpec],
    *,
    synthetic: bool = True,
) -> RegisteredSource:
    """Materialize a host-owned CSV contract with an explicit provenance flag."""
    if type(synthetic) is not bool:
        raise EngineError(ErrorCode.SOURCE, "Invalid source provenance flag.")
    return _materialize(
        directory,
        database,
        source_id,
        "csv",
        None,
        specs,
        require_manifest=False,
        synthetic=synthetic,
    )


def _materialize(
    directory: Path,
    database: Path,
    source_id: str,
    kind: str,
    grants: Mapping[str, Collection[str]] | None,
    specs: Mapping[str, TableSpec],
    *,
    require_manifest: bool,
    synthetic: bool = True,
) -> RegisteredSource:
    if database.suffix != ".duckdb" or database.exists() or database.is_symlink():
        raise EngineError(
            ErrorCode.SOURCE, "Provide a new .duckdb target; overwrite is disabled."
        )
    allowed_schema(source_id, "", grants, specs)

    try:
        if directory.is_symlink() or not directory.is_dir():
            raise OSError("Invalid source directory.")
        raw, document = _read_metadata(
            directory, source_id, require_manifest, synthetic=synthetic
        )
        if kind == "monthly_parquet" and document.get("file_format") != kind:
            raise EngineError(
                ErrorCode.SOURCE, "Monthly layout does not match the manifest."
            )
        version = sha256(raw + kind.encode())
        database.parent.mkdir(parents=True, exist_ok=True)
        database = database.parent.resolve(strict=True) / database.name
        with TemporaryDirectory(
            prefix=".datapilot-import-", dir=database.parent
        ) as temp:
            staging = Path(temp) / "source.duckdb"
            with duckdb.connect(
                staging, config={"threads": "2", "memory_limit": "256MiB"}
            ) as con:
                for name, spec in specs.items():
                    _create_table(con, name, spec)
                    table = document["tables"][name] if require_manifest else None
                    if table is not None and any(
                        table[key] != value
                        for key, value in spec.catalog_entry().items()
                    ):
                        raise EngineError(
                            ErrorCode.SOURCE, "Retail manifest schema mismatch."
                        )
                    count = 0
                    for filename, month, entry in _table_files(name, kind, table):
                        with _verified_file(directory, filename, entry) as (
                            file,
                            digest,
                        ):
                            version.update(bytes.fromhex(digest))
                            loaded = _load_table(con, file, name, spec, kind, month)
                        if month is not None and loaded != entry["row_count"]:
                            raise EngineError(
                                ErrorCode.SOURCE,
                                "Monthly row count differs from the manifest.",
                            )
                        count += loaded
                    if table is not None and count != table["row_count"]:
                        raise EngineError(
                            ErrorCode.SOURCE,
                            "Retail row count differs from the manifest.",
                        )
            schema = allowed_schema(source_id, version.hexdigest(), grants, specs)
            stamp = database_stamp(staging)
            os.link(staging, database)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        duckdb.Error,
        pa.ArrowException,
    ):
        raise EngineError(
            ErrorCode.SOURCE, "Retail import failed file, type, or key validation."
        ) from None
    return RegisteredSource(schema, database, stamp)
