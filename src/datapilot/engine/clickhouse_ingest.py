"""Publish a previously validated local snapshot through a trusted loader."""

from uuid import uuid4

import pyarrow as pa

from datapilot.engine._worker import open_restricted
from datapilot.engine.catalog import RegisteredSource, quote_identifier
from datapilot.engine.clickhouse import ClickHouseSource
from datapilot.engine.clickhouse_http import (
    ClickHouseConnection,
    ClickHouseResponseError,
)
from datapilot.engine.models import EngineError, ErrorCode

_TYPES = {"BIGINT": "Int64", "VARCHAR": "String", "DATE": "Date32"}
_TIME_KEYS = {"orders": "order_date", "trips": "trip_date"}
_READERS = {"dp_reader", "dp_timed", "dp_small"}


def publish_clickhouse(
    source: RegisteredSource,
    loader: ClickHouseConnection,
    *,
    readers: tuple[str, ...] = ("dp_reader",),
) -> ClickHouseSource:
    if loader.user != "default" or not readers or not set(readers) <= _READERS:
        raise ValueError(
            "Publication requires the local loader and named reader roles."
        )
    database = "dp_" + uuid4().hex[:24]
    binding = ClickHouseSource(source.schema, database)
    created = False
    try:
        with open_restricted(str(source.checked_database()), 256, 2) as local:
            loader.send(f"CREATE DATABASE {database}")
            created = True
            for table in source.schema.tables:
                name = f"{database}.{quote_identifier(table.name)}"
                fields = ", ".join(quote_identifier(c.name) for c in table.columns)
                types = ", ".join(
                    f"{quote_identifier(c.name)} {_TYPES[c.type]}"
                    for c in table.columns
                )
                known = {c.name for c in table.columns}
                date = _TIME_KEYS.get(table.name)
                partition = (
                    f"PARTITION BY toYYYYMM({quote_identifier(date)})"
                    if date in known
                    else ""
                )
                keys = ([date] if date in known else []) + list(table.primary_key)
                order = ", ".join(quote_identifier(key) for key in dict.fromkeys(keys))
                loader.send(
                    f"CREATE TABLE {name} ({types}) ENGINE = MergeTree {partition} ORDER BY ({order})"
                )
                cursor = local.execute(
                    f"SELECT {fields} FROM {quote_identifier(table.name)}"
                )
                row_count = 0
                for batch in cursor.to_arrow_reader(16_384):
                    buf = pa.BufferOutputStream()
                    with pa.ipc.new_stream(buf, batch.schema) as stream:
                        stream.write_batch(batch)
                    loader.send(
                        f"INSERT INTO {name} FORMAT ArrowStream",
                        arrow=buf.getvalue().to_pybytes(),
                    )
                    row_count += batch.num_rows
                if (
                    int(loader.send(f"SELECT count() FROM {name} FORMAT TSV"))
                    != row_count
                ):
                    raise EngineError(
                        ErrorCode.SOURCE,
                        "ClickHouse snapshot row count differs from its source.",
                    )

            accounts = ", ".join(readers)
            for table in source.schema.tables:
                fields = ", ".join(quote_identifier(c.name) for c in table.columns)
                loader.send(
                    f"GRANT SELECT ({fields}) ON {database}.{quote_identifier(table.name)} TO {accounts}"
                )
    except (ClickHouseResponseError, EngineError, OSError):
        if created:
            loader.send(f"DROP DATABASE {database} SYNC", timeout=10)
        raise
    return binding
