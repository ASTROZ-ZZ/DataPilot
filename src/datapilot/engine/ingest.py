import json
import os
import stat
from collections.abc import Collection, Mapping
from contextlib import contextmanager
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO

import duckdb
import pyarrow as pa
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


def _read_metadata(directory: Path, source_id: str) -> tuple[bytes, dict]:
    filename = "expected.json" if source_id == "retail_gold" else "manifest.json"
    with _regular_file(directory / filename) as file:
        raw = file.read(262_145)
    if len(raw) > 262_144:
        raise EngineError(
            ErrorCode.SOURCE, "Retail source metadata exceeds the size limit."
        )
    document = json.loads(raw)
    if document["source_id"] != source_id or document["synthetic"] is not True:
        raise EngineError(ErrorCode.SOURCE, "Unexpected retail source identity.")
    if source_id == "demo_retail" and (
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
    connection, file: BinaryIO, name: str, spec: TableSpec, kind: str
) -> int:
    if kind == "csv":
        reader = arrow_csv.open_csv(
            file, convert_options=arrow_csv.ConvertOptions(column_types=spec.schema)
        )
        if reader.schema.names != spec.schema.names:
            raise EngineError(
                ErrorCode.SOURCE, "CSV fields do not match the retail schema."
            )
        batches = reader
    else:
        reader = parquet.ParquetFile(file)
        if not reader.schema_arrow.equals(spec.schema):
            raise EngineError(
                ErrorCode.SOURCE, "Parquet schema does not match the retail schema."
            )
        batches = reader.iter_batches(batch_size=4096)
    count = 0
    for batch in batches:
        connection.register("_datapilot_import", pa.Table.from_batches([batch]))
        try:
            connection.execute(
                f"INSERT INTO {quote_identifier(name)} SELECT * FROM _datapilot_import"
            )
        finally:
            connection.unregister("_datapilot_import")
        count += batch.num_rows
    return count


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
    }:
        raise EngineError(ErrorCode.SOURCE, "Unsupported retail source or data format.")
    if source_id == "retail_gold" and kind != "csv":
        raise EngineError(ErrorCode.SOURCE, "The trusted golden fixture uses CSV.")
    if database.suffix != ".duckdb" or database.exists() or database.is_symlink():
        raise EngineError(
            ErrorCode.SOURCE, "Provide a new .duckdb target; overwrite is disabled."
        )
    allowed_schema(source_id, "", grants)

    try:
        if directory.is_symlink() or not directory.is_dir():
            raise OSError("Invalid source directory.")
        raw, document = _read_metadata(directory, source_id)
        version = sha256(raw + kind.encode())
        database.parent.mkdir(parents=True, exist_ok=True)
        database = database.parent.resolve(strict=True) / database.name
        with TemporaryDirectory(prefix=".retail-import-", dir=database.parent) as temp:
            staging = Path(temp) / "retail.duckdb"
            with duckdb.connect(
                staging, config={"threads": "2", "memory_limit": "256MiB"}
            ) as con:
                for name, spec in RETAIL_TABLES.items():
                    filename = f"{name}.{kind}"
                    _create_table(con, name, spec)
                    with _regular_file(directory / filename) as file:
                        before = os.fstat(file.fileno())
                        digest = file_digest(file, "sha256").hexdigest()
                        size = before.st_size
                        if source_id == "demo_retail":
                            table = document["tables"][name]
                            entry = table["files"][kind]
                            if any(
                                table[key] != value
                                for key, value in spec.catalog_entry().items()
                            ) or entry != {
                                "path": filename,
                                "bytes": size,
                                "sha256": digest,
                            }:
                                raise EngineError(
                                    ErrorCode.SOURCE,
                                    "Retail manifest or checksum mismatch.",
                                )
                        version.update(bytes.fromhex(digest))
                        file.seek(0)
                        count = _load_table(con, file, name, spec, kind)
                        after = os.fstat(file.fileno())
                        if (before.st_mtime_ns, before.st_ctime_ns, size) != (
                            after.st_mtime_ns,
                            after.st_ctime_ns,
                            after.st_size,
                        ):
                            raise EngineError(
                                ErrorCode.SOURCE, "Retail input changed during import."
                            )
                    if source_id == "demo_retail" and count != table["row_count"]:
                        raise EngineError(
                            ErrorCode.SOURCE,
                            "Retail row count differs from the manifest.",
                        )
            schema = allowed_schema(source_id, version.hexdigest(), grants)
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
