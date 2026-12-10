"""Governed ClickHouse adapter for published, host-registered snapshots."""

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from threading import Condition
from time import monotonic, sleep
from uuid import uuid4

from sqlglot import exp, parse_one
from sqlglot.errors import ErrorLevel, SqlglotError

from datapilot.engine.clickhouse_http import (
    ClickHouseConnection,
    ClickHouseResponseError,
)
from datapilot.engine.models import (
    Column,
    EngineError,
    ErrorCode,
    QueryBudget,
    QueryError,
    QueryEvidence,
    QueryRequest,
    QueryResult,
    QueryStatus,
    SourceSchema,
    sql_fingerprint,
)
from datapilot.engine.sql_policy import prepare_sql

_DB = re.compile(r"dp_[a-f0-9]{24}")
_SAFE_ID = re.compile(r"[0-9a-f]{32}")
_STATUS = {
    ErrorCode.DENIED: QueryStatus.REJECTED,
    ErrorCode.PARSE: QueryStatus.REJECTED,
    ErrorCode.TIMEOUT: QueryStatus.TIMEOUT,
    ErrorCode.CANCELLED: QueryStatus.CANCELLED,
}
_NATIVE_ERRORS = {
    60: ErrorCode.SOURCE,
    81: ErrorCode.SOURCE,
    159: ErrorCode.TIMEOUT,
    164: ErrorCode.DENIED,
    192: ErrorCode.CANCELLED,
    193: ErrorCode.DENIED,
    241: ErrorCode.RESOURCE,
    242: ErrorCode.DENIED,
    252: ErrorCode.RESOURCE,
    271: ErrorCode.RESOURCE,
    307: ErrorCode.RESOURCE,
    394: ErrorCode.CANCELLED,
    497: ErrorCode.DENIED,
}


@dataclass(frozen=True)
class ClickHouseSource:
    schema: SourceSchema
    database: str

    def __post_init__(self) -> None:
        if not _DB.fullmatch(self.database):
            raise ValueError("Unrecognized published ClickHouse database name.")


def prepare_clickhouse_sql(
    request: QueryRequest, source: ClickHouseSource, budget: QueryBudget
) -> str:
    canonical = prepare_sql(request.sql, source.schema, budget)
    try:
        tree = parse_one(canonical, read="duckdb")
        for table in tree.find_all(exp.Table):
            if table.db == "main":
                table.set("db", exp.to_identifier(source.database, quoted=True))

        def portable_aggregate(node):
            aggregate = {
                exp.Sum: "sumOrNull",
                exp.Avg: "avgOrNull",
                exp.Min: "minOrNull",
                exp.Max: "maxOrNull",
            }.get(type(node))
            if aggregate:
                return exp.Anonymous(this=aggregate, expressions=[node.this.copy()])
            return node

        return tree.transform(portable_aggregate).sql(
            dialect="clickhouse", comments=False, unsupported_level=ErrorLevel.RAISE
        )
    except SqlglotError:
        raise EngineError(
            ErrorCode.DENIED, "SQL cannot be represented in the ClickHouse policy."
        ) from None


@dataclass
class _ActiveQuery:
    query_id: str
    cancel_requested: bool = False
    native_seen: bool = False
    transport_finished: bool = False


class ClickHouseEngine:
    """Use readonly data and independent, ID-bound host cancellation connections."""

    def __init__(
        self,
        sources,
        reader: ClickHouseConnection,
        control: ClickHouseConnection,
        budget: QueryBudget | None = None,
    ):
        self._sources = {}
        for source in sources:
            key = source.schema.source_id
            if key in self._sources:
                raise ValueError("Duplicate ClickHouse source ID.")
            self._sources[key] = source
        if (
            reader.user == "default"
            or reader.user == control.user
            or reader.port != control.port
        ):
            raise ValueError("A separate readonly ClickHouse identity is required.")
        self._reader = reader
        self._control = control
        self._budget = budget or QueryBudget()
        self._state = Condition()
        self._active: _ActiveQuery | None = None
        self._closed = False

    def _source(self, source_id: str) -> ClickHouseSource:
        if self._closed or source_id not in self._sources:
            raise EngineError(ErrorCode.SOURCE, "ClickHouse source is unavailable.")
        return self._sources[source_id]

    def inspect_schema(self, source_id: str) -> SourceSchema:
        return self._source(source_id).schema

    def validate(self, request: QueryRequest) -> None:
        prepare_clickhouse_sql(request, self._source(request.source_id), self._budget)

    def execute_readonly(self, request: QueryRequest) -> QueryResult:
        return self._run(request, explain=False)

    def explain(self, request: QueryRequest) -> QueryResult:
        return self._run(request, explain=True)

    def _server_active(self, query_id: str) -> bool:
        if not _SAFE_ID.fullmatch(query_id):
            raise ValueError("Invalid query ID.")
        raw = self._control.send(
            f"SELECT count() FROM system.processes WHERE query_id = '{query_id}' FORMAT TSV",
            timeout=2,
        )
        return int(raw) > 0

    def _kill(self, pending: _ActiveQuery) -> bool:
        """Only acknowledge cancellation after seeing the query and verifying server exit."""
        deadline = monotonic() + 5
        while monotonic() < deadline:
            try:
                running = self._server_active(pending.query_id)
                if running:
                    pending.native_seen = True
                    self._control.send(
                        f"KILL QUERY WHERE query_id = '{pending.query_id}' SYNC FORMAT TSV",
                        timeout=3,
                    )
                    if not self._server_active(pending.query_id):
                        return True
                if pending.transport_finished and not running:
                    return False
            except (OSError, ValueError, ClickHouseResponseError):
                return False
            sleep(0.02)
        return False

    def cancel(self) -> bool:
        with self._state:
            pending = self._active
            if pending is None or pending.cancel_requested:
                return False
            pending.cancel_requested = True
        return self._kill(pending)

    def close(self) -> None:
        with self._state:
            self._closed = True
        self.cancel()
        with self._state:
            self._state.wait_for(
                lambda: self._active is None, timeout=self._budget.timeout_s + 6
            )
            if self._active is not None:
                raise EngineError(
                    ErrorCode.EXECUTION,
                    "Active ClickHouse execution was not confirmed closed.",
                )

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _run(self, request: QueryRequest, *, explain: bool) -> QueryResult:
        started_at = datetime.now(UTC).isoformat()
        started = monotonic()
        query_id = uuid4().hex
        original = authorized = snapshot = None
        ran = truncated = False
        columns, rows, statistics = (), (), None
        error = None
        pending = None
        try:
            original = sql_fingerprint(request.sql)
            source = self._source(request.source_id)
            snapshot = source.schema.snapshot_id
            sql = prepare_clickhouse_sql(request, source, self._budget)
            sql = ("EXPLAIN PLAN " if explain else "") + sql + " FORMAT JSONCompact"
            authorized = sql_fingerprint(sql)
            with self._state:
                if self._closed:
                    raise EngineError(ErrorCode.SOURCE, "ClickHouse engine is closed.")
                if self._active is not None:
                    raise EngineError(
                        ErrorCode.RESOURCE,
                        "ClickHouse engine already has an active query.",
                    )
                self._active = pending = _ActiveQuery(query_id)
            try:
                raw = self._reader.send(
                    sql,
                    query_id=query_id,
                    max_bytes=self._budget.max_result_bytes,
                    timeout=self._budget.execution_timeout_s or self._budget.timeout_s,
                )
                ran = True
                result = json.loads(raw, parse_float=Decimal)
                columns = tuple(
                    Column(entry["name"], entry["type"]) for entry in result["meta"]
                )
                records = result["data"]
                if not isinstance(records, list) or not all(
                    isinstance(row, list) and len(row) == len(columns)
                    for row in records
                ):
                    raise ValueError("Invalid ClickHouse result.")
                truncated = len(records) > self._budget.max_rows
                rows = tuple(tuple(row) for row in records[: self._budget.max_rows])
                native = result.get("statistics", {})
                statistics = {
                    key: float(value) if key == "elapsed" else int(value)
                    for key, value in native.items()
                    if key in {"elapsed", "rows_read", "bytes_read"}
                }
            except ClickHouseResponseError as exc:
                ran = True
                code = _NATIVE_ERRORS.get(exc.code, ErrorCode.EXECUTION)
                if code in (
                    ErrorCode.TIMEOUT,
                    ErrorCode.CANCELLED,
                ) and self._server_active(query_id):
                    if not self._kill(pending):
                        code = ErrorCode.EXECUTION
                raise EngineError(
                    code, f"ClickHouse stopped the query (code {exc.code})."
                ) from None
            except TimeoutError:
                if not self._kill(pending):
                    raise EngineError(
                        ErrorCode.EXECUTION,
                        "ClickHouse timeout could not be confirmed stopped.",
                    ) from None
                ran = pending.native_seen
                raise EngineError(
                    ErrorCode.TIMEOUT,
                    "ClickHouse query stopped after the client deadline.",
                ) from None
            finally:
                with self._state:
                    pending.transport_finished = True
                    self._active = None
                    self._state.notify_all()
        except EngineError as exc:
            error = QueryError(exc.code, str(exc))
        except UnicodeEncodeError:
            error = QueryError(ErrorCode.PARSE, "SQL must be valid UTF-8 text.")
        except (OSError, ValueError, KeyError, TypeError, ClickHouseResponseError):
            error = QueryError(
                ErrorCode.EXECUTION, "ClickHouse failed to return a verified result."
            )
        evidence = QueryEvidence(
            query_id,
            request.source_id,
            snapshot,
            _STATUS.get(error.code, QueryStatus.FAILED) if error else QueryStatus.OK,
            "explain" if explain else "select",
            started_at,
            round((monotonic() - started) * 1000, 3),
            original,
            authorized,
            authorized if ran else None,
            len(rows),
            truncated,
            self._budget,
            ran,
            None,
            None,
            None,
            error,
            backend="clickhouse",
            engine_statistics=statistics,
        )
        return QueryResult(columns, rows, evidence)
