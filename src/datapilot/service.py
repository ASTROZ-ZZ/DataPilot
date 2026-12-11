"""Shared local analysis service and bounded execution controls."""

import json
import logging
import os
from contextlib import ExitStack, contextmanager
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock
from time import perf_counter
from uuid import uuid4

from datapilot.agent.state import AgentState
from datapilot.application import DEMO_SOURCES, plan_question, run_study
from datapilot.data.nyc_taxi import SOURCE_ID as NYC_SOURCE
from datapilot.data.p5_nyc import register as register_nyc
from datapilot.engine import DuckDBEngine, Engine
from datapilot.engine.clickhouse import ClickHouseEngine, ClickHouseSource
from datapilot.engine.clickhouse_http import local_connections
from datapilot.engine.models import EngineError, ErrorCode
from datapilot.knowledge import project_retriever
from datapilot.product import (
    DEMO_REFERENCE,
    LIVE_EXAMPLES,
    NYC_END,
    ProductError,
    ProductResult,
    from_study,
    live_result,
    nyc_result,
    nyc_task,
)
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
        self.agent_run_id = None
        self.model = "scripted"
        self.last_query_ms = 0.0

    def emit(self, event, **fields):
        _LOG.info(
            json.dumps(
                {
                    "event": event,
                    "request_id": self.request_id,
                    "analysis_run_id": self.analysis_run_id,
                    "source_id": self.source,
                    "engine": self.backend,
                    "model": self.model,
                    "agent_run_id": self.agent_run_id,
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
        self.audit.last_query_ms = evidence.elapsed_ms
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
        nyc_sample: Path | None = None,
        enable_deepseek: bool = False,
    ):
        self.fixtures = fixture_root
        self.instance = clickhouse_instance
        self.nyc_sample = nyc_sample
        self.enable_deepseek = enable_deepseek
        self.databases = dict(clickhouse_databases or {})
        if not self.databases.keys() <= DEMO_SOURCES.keys():
            raise ValueError("Invalid host source binding.")

    @classmethod
    def from_env(cls, fixture_root: Path = Path("tests/fixtures")):
        instance = os.getenv("DATAPILOT_CLICKHOUSE_INSTANCE")
        sample = os.getenv("DATAPILOT_NYC_SAMPLE")
        bindings = {
            source: database
            for source in DEMO_SOURCES
            if (database := os.getenv(f"DATAPILOT_CLICKHOUSE_{source.upper()}_DB"))
        }
        return cls(
            fixture_root,
            clickhouse_instance=Path(instance) if instance else None,
            clickhouse_databases=bindings,
            nyc_sample=Path(sample) if sample else None,
            enable_deepseek=os.getenv("DATAPILOT_ENABLE_DEEPSEEK") == "1",
        )

    def studio(self):
        from datapilot.studio.store import StudioStore

        return StudioStore(Path(os.getenv("DATAPILOT_STUDIO_ROOT", "data/studio")))

    def operator(self, request):
        from datapilot.studio.operators import run_operator

        return run_operator(self.studio(), request)

    def analyst(self, request, **controls):
        from datapilot.studio.analyst_service import analyze

        return analyze(self.studio(), request, **controls)

    def dashboard(self, spec, **controls):
        from datapilot.studio.dashboard import render_dashboard

        return render_dashboard(self.studio(), spec, **controls)

    def sources(self):
        sources = {key: item.label for key, item in DEMO_SOURCES.items()}
        if self.engines(NYC_SOURCE):
            sources[NYC_SOURCE] = "NYC Taxi 真实样本"
        return sources

    def engines(self, source_id: str) -> tuple[str, ...]:
        if source_id == NYC_SOURCE:
            if self.nyc_sample and all(
                (self.nyc_sample / "sample" / name).is_file()
                for name in ("manifest.json", "trips.csv", "expected.json")
            ):
                return ("duckdb",)
            return ()
        if source_id not in DEMO_SOURCES:
            return ()
        return (
            ("duckdb", "clickhouse")
            if self.instance and source_id in self.databases
            else ("duckdb",)
        )

    @contextmanager
    def _open_engine(self, source_id, backend, control, audit):
        control.check()
        with TemporaryDirectory(prefix="datapilot-service-") as directory:
            database = Path(directory) / "analysis.duckdb"
            if source_id == NYC_SOURCE:
                source = register_nyc(self.nyc_sample, database)
            else:
                source = DEMO_SOURCES[source_id].load(self.fixtures, database)
            if backend == "clickhouse":
                admin, reader = local_connections(self.instance)
                engine = ClickHouseEngine(
                    [ClickHouseSource(source.schema, self.databases[source_id])],
                    reader,
                    admin,
                )
            else:
                engine = DuckDBEngine([source])
            with engine:
                control.attach(engine)
                try:
                    control.check()
                    yield _ObservedEngine(engine, control, audit)
                    control.check()
                finally:
                    control.attach(None)

    def product_analyze(
        self,
        source_id: str,
        question: str,
        reference: date | None = None,
        *,
        mode: str = "offline",
        backend: str = "duckdb",
        include_knowledge: bool = False,
        previous: Study | None = None,
        control: RunControl | None = None,
        audit: RunAudit | None = None,
    ) -> ProductResult:
        if mode not in {"offline", "deepseek"} or backend not in self.engines(
            source_id
        ):
            raise PermissionError("Source, engine, or model mode is not authorized.")
        if not 1 <= len(question.strip()) <= 120:
            raise ProductError("clarification", "请输入不超过 120 字的业务问题。")
        if mode == "deepseek" and (
            source_id not in LIVE_EXAMPLES
            or not self.enable_deepseek
            or question.strip() != LIVE_EXAMPLES[source_id]
            or reference not in {None, DEMO_REFERENCE}
        ):
            raise ProductError(
                "model_scope_denied",
                "真实模型仅允许已授权的合成场景固定示例和参考日。NYC Taxi 只能本地分析。",
                403,
            )
        if source_id == NYC_SOURCE and reference not in {None, NYC_END}:
            raise ProductError("outside_coverage", "NYC 样本只覆盖 2025 年 1 月。")
        if source_id != NYC_SOURCE and mode == "offline":
            return from_study(
                self.analyze(
                    source_id,
                    question,
                    reference or DEMO_SOURCES[source_id].as_of,
                    backend=backend,
                    include_knowledge=include_knowledge,
                    previous=previous,
                    control=control,
                    audit=audit,
                )
            )

        control = control or RunControl()
        audit = audit or RunAudit(uuid4().hex, source_id, backend)
        audit.model = "deepseek-flash" if mode == "deepseek" else "local"
        if mode == "deepseek":
            audit.agent_run_id = uuid4().hex
        started = perf_counter()
        audit.emit("analysis_started")
        try:
            with self._open_engine(source_id, backend, control, audit) as engine:
                with ExitStack() as stack:
                    if source_id == NYC_SOURCE:
                        result = nyc_result(engine, nyc_task(question), audit)
                    else:
                        retriever = (
                            stack.enter_context(project_retriever())
                            if include_knowledge
                            else None
                        )
                        result = live_result(
                            engine,
                            source_id,
                            question.strip(),
                            reference or DEMO_REFERENCE,
                            retriever,
                            audit,
                            control,
                        )
        except ProductError as exc:
            audit.emit("analysis_failed", error=exc.code)
            raise
        except (EngineError, SemanticError, ValueError, OSError, KeyError) as exc:
            audit.emit("analysis_failed", error=type(exc).__name__)
            if isinstance(exc, EngineError):
                raise
            raise ProductError(
                "source_or_evidence_error", "数据源或查询证据未通过检查。", 503
            ) from None
        audit.emit(
            "analysis_finished",
            status=result.status,
            evidence_verified=True,
            elapsed_ms=(perf_counter() - started) * 1000,
        )
        return result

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
            with (
                self._open_engine(source_id, backend, control, audit) as engine,
                ExitStack() as stack,
            ):
                retriever = (
                    stack.enter_context(project_retriever())
                    if include_knowledge
                    else None
                )
                state = run_study(
                    engine, registry, study, question, retriever=retriever
                )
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
