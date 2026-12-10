from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pyarrow as pa

from datapilot.data.schema import RETAIL_TABLES, TableSpec
from datapilot.engine.models import (
    Column,
    EngineError,
    ErrorCode,
    SourceSchema,
    TableSchema,
)

DUCK_TYPES = {pa.int64(): "BIGINT", pa.date32(): "DATE", pa.string(): "VARCHAR"}


def quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def allowed_schema(
    source_id: str,
    snapshot_id: str,
    grants: Mapping[str, Collection[str]] | None,
    specs: Mapping[str, TableSpec] = RETAIL_TABLES,
) -> SourceSchema:
    allowed = (
        {name: spec.schema.names for name, spec in specs.items()}
        if grants is None
        else grants
    )
    for name, fields in allowed.items():
        if (
            name not in specs
            or isinstance(fields, str)
            or not fields
            or not set(fields) <= set(specs[name].schema.names)
        ):
            raise EngineError(
                ErrorCode.SOURCE, "Invalid source table or column grants."
            )
    tables = []
    for name, fields in allowed.items():
        spec = specs[name]
        tables.append(
            TableSchema(
                name=name,
                columns=tuple(
                    Column(field.name, DUCK_TYPES[field.type])
                    for field in spec.schema
                    if field.name in fields
                ),
                primary_key=spec.primary_key
                if set(spec.primary_key) <= set(fields)
                else (),
                foreign_keys=tuple(
                    (column, parent, key)
                    for column, parent, key in spec.foreign_keys
                    if column in fields and key in allowed.get(parent, ())
                ),
                grain=spec.grain,
            )
        )
    return SourceSchema(source_id, snapshot_id, tuple(tables))


def database_stamp(database: Path) -> tuple[int, int, int, int]:
    stat = database.lstat()
    if database.is_symlink() or not database.is_file():
        raise OSError("Invalid database file.")
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


@dataclass(frozen=True)
class RegisteredSource:
    schema: SourceSchema
    _database: Path = field(repr=False)
    _stamp: tuple[int, int, int, int] = field(repr=False)

    def checked_database(self) -> Path:
        try:
            if database_stamp(self._database) == self._stamp:
                return self._database
        except OSError:
            pass
        raise EngineError(
            ErrorCode.SOURCE, "The registered database is missing or changed."
        )
