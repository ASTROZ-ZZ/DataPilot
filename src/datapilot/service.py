"""Shared local analysis service and bounded execution controls."""

import json
import logging
import os
from contextlib import ExitStack
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock
from time import perf_counter
from uuid import uuid4

from datapilot.agent.state import AgentState
from datapilot.application import DEMO_SOURCES, plan_question, run_study
from datapilot.engine import DuckDBEngine, Engine
from datapilot.engine.clickhouse import ClickHouseEngine, ClickHouseSource
from datapilot.engine.clickhouse_http import local_connections
from datapilot.engine.models import EngineError, ErrorCode
from datapilot.knowledge import project_retriever
from datapilot.semantic.analytics import Study
from datapilot.semantic.registry import SemanticError, load_registry

_LOG = logging.getLogger("datapilot.audit")


class RunControl:
    def __init__(self):
        self.stopped = Event()
        self._lock = Lock()
        self._engine: Engine | None = None

    def attach(self, engine: Engine | None) -> None:
        with self._lock:
            self._engine = engine

    def check(self) -> None:
        if self.stopped.is_set():
            raise EngineError(ErrorCode.CANCELLED, "Analysis was cancelled.")

    def cancel(self) -> bool:
        self.stopped.set()
        with self._lock:
            engine = self._engine
        return engine.cancel() if engine is not None else False


class RunAudit:
    def __init__(self, request_id: str, source: str, backend: str):
        self.request_id, self.source, self.backend = request_id, source, backend
        self.analysis_run_id = uuid4().hex

    def emit(self, event, **fields):
        _LOG.info(
            json.dumps(
                {
                    "event": event,
                    "request_id": self.request_id,
                    "analysis_run_id": self.analysis_run_id,
                    "source_id": self.source,
                    "engine": self.backend,
                    "model": "scripted",
                    **fields,
                },
                separators=(",", ":"),
            )
        )


class _ObservedEngine:
    def __init__(self, engine, control, audit):
        self.engine, self.control, self.audit = engine, control, audit
        self.inspect_schema = engine.inspect_schema
        self.validate = engine.validate
        self.cancel = engine.cancel
        self.close = engine.close

    def _execute(self, method, request):
        self.control.check()
        result = method(request)
        evidence = result.evidence
        self.audit.emit(
            "query_result",
            query_id=evidence.query_id,
            status=evidence.status,
            elapsed_ms=evidence.elapsed_ms,
            sql_validation="authorized"
            if evidence.authorized_sql_sha256
            else "not_authorized",
            error=evidence.error.code if evidence.error else None,
        )
        self.control.check()
        return result

    def execute_readonly(self, request):
        return self._execute(self.engine.execute_readonly, request)

    def explain(self, request):
        return self._execute(self.engine.explain, request)


class ApplicationService:
    def __init__(
        self,
        fixture_root: Path = Path("tests/fixtures"),
        *,
        clickhouse_instance: Path | None = None,
        clickhouse_databases: dict[str, str] | None = None,
    ):
        self.fixtures = fixture_root
        self.instance = clickhouse_instance
        self.databases = dict(clickhouse_databases or {})
        if not self.databases.keys() <= DEMO_SOURCES.keys():
            raise ValueError("Invalid host source binding.")

    @classmethod
    def from_env(cls):
        instance = os.getenv("DATAPILOT_CLICKHOUSE_INSTANCE")
        bindings = {
            source: database
            for source in DEMO_SOURCES
            if (database := os.getenv(f"DATAPILOT_CLICKHOUSE_{source.upper()}_DB"))
        }
        return cls(
            clickhouse_instance=Path(instance) if instance else None,
            clickhouse_databases=bindings,
        )

    def engines(self, source_id: str) -> tuple[str, ...]:
        if source_id not in DEMO_SOURCES:
            return ()
        return (
            ("duckdb", "clickhouse")
            if self.instance and source_id in self.databases
            else ("duckdb",)
        )

    def analyze(
        self,
        source_id: str,
        question: str,
        reference: date,
        *,
        previous: Study | None = None,
        backend: str = "duckdb",
        include_knowledge: bool = False,
        control: RunControl | None = None,
        audit: RunAudit | None = None,
    ) -> AgentState:
        if backend not in self.engines(source_id):
            raise PermissionError("Source or engine is not authorized.")
        study = plan_question(question, load_registry(source_id), reference, previous)
        return self.analyze_study(
            source_id,
            study,
            question,
            backend=backend,
            include_knowledge=include_knowledge,
            control=control,
            audit=audit,
        )

    def analyze_study(
        self,
        source_id: str,
        study: Study,
        question: str,
        *,
        backend: str = "duckdb",
        include_knowledge: bool = False,
        control: RunControl | None = None,
        audit: RunAudit | None = None,
    ) -> AgentState:
        if backend not in self.engines(source_id):
            raise PermissionError("Source or engine is not authorized.")
        control = control or RunControl()
        audit = audit or RunAudit(uuid4().hex, source_id, backend)
        registry = load_registry(source_id)
        started = perf_counter()
        audit.emit("analysis_started", metric=study.plan.metric)
        try:
            control.check()
            with (
                TemporaryDirectory(prefix="datapilot-service-") as directory,
                ExitStack() as stack,
            ):
                source = DEMO_SOURCES[source_id].load(
                    self.fixtures, Path(directory) / "analysis.duckdb"
                )
                if backend == "clickhouse":
                    admin, reader = local_connections(self.instance)
                    engine = ClickHouseEngine(
                        [ClickHouseSource(source.schema, self.databases[source_id])],
                        reader,
                        admin,
                    )
                else:
                    engine = DuckDBEngine([source])
                stack.enter_context(engine)
                control.attach(engine)
                retriever = (
                    stack.enter_context(project_retriever())
                    if include_knowledge
                    else None
                )
                try:
                    control.check()
                    state = run_study(
                        _ObservedEngine(engine, control, audit),
                        registry,
                        study,
                        question,
                        retriever=retriever,
                    )
                    control.check()
                finally:
                    control.attach(None)
            audit.emit(
                "analysis_finished",
                agent_run_id=state["request_id"],
                status=state["status"],
                error=state["error_code"],
                elapsed_ms=(perf_counter() - started) * 1000,
                tool_calls=state["tool_calls"],
                model_calls=state["model_calls"],
                token_usage=sum(item.total_tokens or 0 for item in state["usage"])
                if state["usage"]
                else None,
                evidence_verified=state["report"] is not None,
            )
            return state
        except (EngineError, SemanticError, PermissionError, OSError) as exc:
            audit.emit(
                "analysis_failed",
                error=exc.code if isinstance(exc, EngineError) else type(exc).__name__,
            )
            raise
