import json
import os
import resource
import sys
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from time import perf_counter

import duckdb

from datapilot.engine.catalog import database_stamp
from datapilot.engine.models import EngineError, ErrorCode, sql_fingerprint

STARTED = b"STARTED\n"
_SETTINGS = (
    "access_mode",
    "enable_external_access",
    "autoinstall_known_extensions",
    "autoload_known_extensions",
    "lock_configuration",
    "memory_limit",
    "threads",
    "max_temp_directory_size",
    "disabled_filesystems",
)


def open_restricted(database: str, memory_mib: int, threads: int):
    return duckdb.connect(
        database,
        read_only=True,
        config={
            "threads": str(threads),
            "memory_limit": f"{memory_mib}MiB",
            "max_temp_directory_size": "0B",
            "enable_external_access": "false",
            "autoinstall_known_extensions": "false",
            "autoload_known_extensions": "false",
            "allow_unsigned_extensions": "false",
            "allow_persistent_secrets": "false",
            "lock_configuration": "true",
        },
    )


def _encode(value):
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError("Unsupported result value.")


def _run(payload: dict) -> dict:
    sql = payload.get("sql")
    authorized = payload.get("authorized_sql_sha256")
    try:
        matches = isinstance(sql, str) and sql_fingerprint(sql) == authorized
    except UnicodeEncodeError:
        matches = False
    if not matches:
        raise EngineError(
            ErrorCode.DENIED, "Received SQL does not match the authorized fingerprint."
        )
    budget = payload["budget"]
    try:
        if database_stamp(Path(payload["database"])) != tuple(payload["stamp"]):
            raise OSError("Snapshot changed.")
        connection = open_restricted(
            payload["database"], budget["memory_mib"], budget["threads"]
        )
    except (OSError, duckdb.Error):
        raise EngineError(
            ErrorCode.SOURCE, "Could not open the registered read-only database."
        ) from None
    with connection:
        statements = connection.extract_statements(sql)
        expected = (
            duckdb.StatementType.EXPLAIN
            if payload["explain"]
            else duckdb.StatementType.SELECT
        )
        if len(statements) != 1 or statements[0].type != expected:
            raise EngineError(
                ErrorCode.DENIED,
                "DuckDB could not verify the authorized statement type.",
            )
        # This diagnostic uses fixed, trusted setting names on the query's actual connection.
        values = connection.execute(
            "SELECT " + ", ".join("current_setting(?)" for _ in _SETTINGS), _SETTINGS
        ).fetchone()
        settings = dict(zip(_SETTINGS, values, strict=True))
        settings.update(uid=os.getuid(), effective_uid=os.geteuid())
        sys.stdout.buffer.write(STARTED)
        sys.stdout.buffer.flush()
        started = perf_counter()
        result = connection.execute(sql)
        columns = [(item[0], str(item[1])) for item in result.description]
        rows = result.fetchmany(budget["max_rows"] + 1)
        elapsed = perf_counter() - started
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        truncated = len(rows) > budget["max_rows"]
        return {
            "columns": columns,
            "rows": rows[: budget["max_rows"]],
            "truncated": truncated,
            "worker_settings": settings,
            "engine_statistics": {
                "elapsed": elapsed,
                "peak_worker_rss_bytes": rss
                if sys.platform == "darwin"
                else rss * 1024,
            },
        }


def main() -> None:
    try:
        payload = json.load(sys.stdin.buffer)
        result = _run(payload)
        raw = json.dumps(result, default=_encode, allow_nan=False).encode()
        if len(raw) > payload["budget"]["max_result_bytes"]:
            raise EngineError(
                ErrorCode.RESOURCE, "Result exceeds the response byte budget."
            )
    except EngineError as error:
        raw = json.dumps({"error": error.code, "message": str(error)}).encode()
    except duckdb.OutOfMemoryException:
        raw = b'{"error":"resource_limit","message":"DuckDB reached its memory or spill budget."}'
    except duckdb.PermissionException:
        raw = b'{"error":"permission_denied","message":"DuckDB blocked access on the restricted connection."}'
    except (duckdb.Error, ValueError, TypeError):
        raw = b'{"error":"execution_error","message":"DuckDB could not execute the authorized query."}'
    sys.stdout.buffer.write(raw)


if __name__ == "__main__":
    main()
