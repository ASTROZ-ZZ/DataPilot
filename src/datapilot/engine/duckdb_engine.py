import json
import os
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import asdict
from datetime import UTC, datetime
from threading import Condition, Event
from time import monotonic
from uuid import uuid4

from datapilot.engine.catalog import RegisteredSource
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
    WorkerSettings,
    sql_fingerprint,
)
from datapilot.engine.sql_policy import prepare_sql

_STARTED = b"STARTED\n"
_STATUS = {
    ErrorCode.PARSE: QueryStatus.REJECTED,
    ErrorCode.DENIED: QueryStatus.REJECTED,
    ErrorCode.TIMEOUT: QueryStatus.TIMEOUT,
    ErrorCode.CANCELLED: QueryStatus.CANCELLED,
}


class DuckDBEngine:
    """Run one isolated, budgeted query at a time against registered databases."""

    def __init__(
        self, sources: Iterable[RegisteredSource], budget: QueryBudget | None = None
    ):
        self._sources = {}
        for source in sources:
            source_id = source.schema.source_id
            if source_id in self._sources:
                raise EngineError(ErrorCode.SOURCE, "Duplicate registered source ID.")
            self._sources[source_id] = source
        self._budget = budget if budget is not None else QueryBudget()
        self._closed = False
        self._active: Event | None = None
        self._state = Condition()

    def _get_source(self, source_id: str) -> RegisteredSource:
        if self._closed:
            raise EngineError(ErrorCode.SOURCE, "The query engine is closed.")
        source = self._sources.get(source_id)
        if source is None:
            raise EngineError(ErrorCode.SOURCE, "Source is not registered.")
        return source

    def inspect_schema(self, source_id: str) -> SourceSchema:
        return self._get_source(source_id).schema

    def validate(self, request: QueryRequest) -> None:
        prepare_sql(request.sql, self.inspect_schema(request.source_id), self._budget)

    def execute_readonly(self, request: QueryRequest) -> QueryResult:
        return self._run(request, explain=False)

    def explain(self, request: QueryRequest) -> QueryResult:
        return self._run(request, explain=True)

    def cancel(self) -> bool:
        with self._state:
            if self._active is None:
                return False
            self._active.set()
            return True

    def close(self) -> None:
        with self._state:
            self._closed = True
            if self._active is not None:
                self._active.set()
            self._state.wait_for(lambda: self._active is None)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _run(self, request: QueryRequest, *, explain: bool) -> QueryResult:
        query_id = None
        started_at = datetime.now(UTC).isoformat()
        started = monotonic()
        source = None
        original_fingerprint = authorized_fingerprint = None
        pid = exit_code = None
        ran = False
        output = {}
        error = None
        try:
            original_fingerprint = sql_fingerprint(request.sql)
            source = self._get_source(request.source_id)
            sql = prepare_sql(request.sql, source.schema, self._budget)
            query_id = uuid4().hex
            plan_sql = f"EXPLAIN {sql}" if explain else sql
            authorized_fingerprint = sql_fingerprint(plan_sql)
            with self._state:
                if self._closed:
                    raise EngineError(ErrorCode.SOURCE, "The query engine is closed.")
                if self._active is not None:
                    raise EngineError(
                        ErrorCode.RESOURCE, "The engine already has an active query."
                    )
                cancelled = self._active = Event()
            try:
                payload = json.dumps(
                    {
                        "database": str(source.checked_database()),
                        "stamp": source._stamp,
                        "sql": plan_sql,
                        "authorized_sql_sha256": authorized_fingerprint,
                        "explain": explain,
                        "budget": asdict(self._budget),
                    }
                ).encode()
                output, ran, pid, exit_code = _run_worker(
                    payload,
                    started + self._budget.timeout_s,
                    cancelled,
                    execution_timeout_s=self._budget.execution_timeout_s,
                )
            finally:
                with self._state:
                    self._active = None
                    self._state.notify_all()
            if "error" in output:
                error = QueryError(ErrorCode(output["error"]), output["message"])
        except EngineError as exc:
            error = QueryError(exc.code, str(exc))
        except UnicodeEncodeError:
            error = QueryError(ErrorCode.PARSE, "SQL must be valid UTF-8 text.")
        except OSError:
            error = QueryError(ErrorCode.EXECUTION, "Could not start the query worker.")

        columns = tuple(Column(*column) for column in output.get("columns", ()))
        rows = tuple(map(tuple, output.get("rows", ())))
        status = (
            QueryStatus.OK
            if error is None
            else _STATUS.get(error.code, QueryStatus.FAILED)
        )
        evidence = QueryEvidence(
            query_id=query_id or uuid4().hex,
            source_id=source.schema.source_id if source else "",
            snapshot_id=source.schema.snapshot_id if source else None,
            status=status,
            operation="explain" if explain else "select",
            started_at=started_at,
            elapsed_ms=round((monotonic() - started) * 1000, 3),
            original_sql_sha256=original_fingerprint,
            authorized_sql_sha256=authorized_fingerprint,
            executed_sql_sha256=authorized_fingerprint if ran else None,
            returned_rows=len(rows),
            truncated=output.get("truncated", False),
            budget=self._budget,
            execution_started=ran,
            worker_pid=pid,
            worker_exit_code=exit_code,
            worker_settings=WorkerSettings(**output["worker_settings"])
            if "worker_settings" in output
            else None,
            error=error,
            engine_statistics=output.get("engine_statistics"),
        )
        return QueryResult(columns, rows, evidence)


def _run_worker(
    payload: bytes,
    deadline: float,
    cancelled: Event,
    *,
    execution_timeout_s: float | None = None,
) -> tuple[dict, bool, int, int]:
    with subprocess.Popen(
        [sys.executable, "-I", "-B", "-m", "datapilot.engine._worker"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={"PATH": os.defpath},
    ) as process:
        pending = payload
        execution_deadline_set = False
        while True:
            remaining = deadline - monotonic()
            if cancelled.is_set() or remaining <= 0:
                if process.poll() is None:
                    process.kill()
                stdout, _ = process.communicate()
                ran = stdout.startswith(_STARTED)
                stopped = cancelled.is_set()
                result = {
                    "error": ErrorCode.CANCELLED if stopped else ErrorCode.TIMEOUT,
                    "message": "Query cancelled."
                    if stopped
                    else (
                        "Query execution deadline exceeded."
                        if ran
                        else "Query deadline exceeded before execution."
                    ),
                }
                return (
                    result,
                    ran,
                    process.pid,
                    process.returncode,
                )
            try:
                stdout, _ = process.communicate(
                    input=pending, timeout=min(remaining, 0.05)
                )
            except subprocess.TimeoutExpired as exc:
                if (
                    execution_timeout_s is not None
                    and not execution_deadline_set
                    and (exc.output or b"").startswith(_STARTED)
                ):
                    deadline = min(deadline, monotonic() + execution_timeout_s)
                    execution_deadline_set = True
                pending = None
                continue
            break
        ran = stdout.startswith(_STARTED)
        try:
            if process.returncode != 0:
                raise ValueError
            result = json.loads(stdout.removeprefix(_STARTED))
        except ValueError:
            result = {
                "error": ErrorCode.EXECUTION,
                "message": "Query worker exited without a result.",
            }
        return result, ran, process.pid, process.returncode
