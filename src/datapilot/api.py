"""Loopback development API for verified analytics and local knowledge."""

import asyncio
import logging
import re
from dataclasses import asdict
from datetime import date
from threading import Lock
from typing import Literal
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from datapilot.application import DEMO_SOURCES
from datapilot.data.nyc_taxi import SOURCE_ID as NYC_SOURCE
from datapilot.engine.models import EngineError
from datapilot.knowledge import DOMAINS, KnowledgeChunk, project_retriever
from datapilot.product import NYC_QUESTIONS, ProductError
from datapilot.semantic.registry import SemanticError, load_registry
from datapilot.service import ApplicationService, RunAudit, RunControl

_REQUEST_ID = re.compile(r"[a-f0-9]{32}")
_LOCAL = {"127.0.0.1", "::1", "testclient"}


class BodyLimit:
    def __init__(self, app, limit=8192):
        self.app, self.limit = app, limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH"}:
            return await self.app(scope, receive, send)
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            data = message.get("body", b"")
            if len(body) + len(data) > self.limit:
                return await _problem("request_too_large", 413)(scope, receive, send)
            body.extend(data)
            if not message.get("more_body", False):
                break

        async def replay():
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        return await self.app(scope, replay, send)


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AnalyzeInput(_Input):
    source: str = Field(min_length=1, max_length=40)
    question: str = Field(min_length=1, max_length=120)
    as_of: date | None = None
    engine: Literal["duckdb", "clickhouse"] = "duckdb"
    include_knowledge: bool = True
    mode: Literal["offline", "deepseek"] = "offline"


class SearchInput(_Input):
    source: str = Field(min_length=1, max_length=40)
    question: str = Field(min_length=1, max_length=120)
    top_k: int = Field(default=3, ge=1, le=5, strict=True)


class Citation(BaseModel):
    citation_id: str
    document_id: str
    section: str
    source: str
    version: str
    domain: str
    content_sha256: str
    text: str

    @classmethod
    def from_chunk(cls, item: KnowledgeChunk):
        return cls(
            **{key: value for key, value in asdict(item).items() if key != "keywords"},
            citation_id=item.citation_id,
            content_sha256=item.content_sha256,
        )


class Evidence(BaseModel):
    role: str
    query_id: str
    status: str
    elapsed_ms: float
    snapshot_id: str
    sql_sha256: str


class AnalysisOutput(BaseModel):
    request_id: str
    analysis_run_id: str
    agent_run_id: str | None
    source: str
    engine: str
    metric: str
    metric_version: int
    date_start: date
    date_end_exclusive: date
    status: str
    result: dict[str, str]
    evidence: list[Evidence]
    knowledge: list[Citation]
    limitations: tuple[str, ...]
    markdown: str
    mode: str = "offline"
    evidence_verified: bool = True
    knowledge_ids: list[str] = Field(default_factory=list)
    plan: dict = Field(default_factory=dict)


def _problem(code: str, status: int, request_id: str | None = None):
    data = {"status": "error", "error": {"code": code}}
    if request_id:
        data["request_id"] = request_id
    return JSONResponse(status_code=status, content=data)


def _response(result, audit, mode):
    return AnalysisOutput(
        request_id=audit.request_id,
        analysis_run_id=audit.analysis_run_id,
        agent_run_id=result.agent_run_id,
        source=audit.source,
        engine=audit.backend,
        metric=result.metric,
        metric_version=result.metric_version,
        date_start=result.start,
        date_end_exclusive=result.end,
        status=result.status,
        result=result.result,
        evidence=[Evidence(**asdict(item)) for item in result.evidence],
        knowledge=[
            Citation.from_chunk(hit)
            for hit in (result.state["knowledge"] if result.state else ())
        ],
        knowledge_ids=list(result.citations),
        plan=result.plan,
        limitations=result.limitations,
        markdown=result.markdown(),
        mode=mode,
    )


def create_app(
    service: ApplicationService | None = None,
    *,
    max_active: int = 2,
    timeout_s: float = 45,
):
    service = service or ApplicationService.from_env()
    app = FastAPI(title="DataPilot Local API", version="0.1.0", redoc_url=None)
    app.add_middleware(BodyLimit)
    active = {}
    lock = Lock()

    @app.middleware("http")
    async def local_client(request: Request, call_next):
        if not request.client or request.client.host not in _LOCAL:
            return _problem("local_client_required", 403)
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def redacted_validation(_request, _error):
        return _problem("invalid_request", 422)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/ready")
    def ready():
        ready = all((service.fixtures / name).is_dir() for name in DEMO_SOURCES)
        return JSONResponse(status_code=200 if ready else 503, content={"ready": ready})

    @app.get("/sources")
    def sources():
        return [
            {
                "source": key,
                "label": label,
                "engines": service.engines(key),
                "modes": ("offline", "deepseek")
                if service.enable_deepseek and key in DEMO_SOURCES
                else ("offline",),
            }
            for key, label in service.sources().items()
        ]

    @app.get("/metrics")
    def metrics(source: str):
        if source == NYC_SOURCE and service.engines(source):
            return [
                {"metric": key, "version": 1, "label": label, "unit": unit}
                for key, (_, label, unit) in NYC_QUESTIONS.items()
                if key != "platform_net_income"
            ]
        if source not in DEMO_SOURCES:
            return _problem("source_not_authorized", 403)
        return [
            {
                "metric": key,
                "version": metric.version,
                "label": metric.label,
                "unit": metric.unit,
            }
            for key, metric in load_registry(source).metrics.items()
        ]

    @app.get("/capabilities")
    def capabilities():
        return {
            "local_development": True,
            "model": "offline",
            "deepseek_product_enabled": service.enable_deepseek,
            "request_bytes": 8192,
            "max_concurrent_analyses": max_active,
            "analysis_timeout_s": timeout_s,
            "knowledge": "sqlite_fts5_bm25",
        }

    @app.post("/knowledge/search", response_model=list[Citation])
    def knowledge(body: SearchInput):
        if body.source not in DOMAINS:
            return _problem("source_not_authorized", 403)
        with project_retriever() as index:
            return [
                Citation.from_chunk(chunk)
                for chunk in index.search(body.question, body.source, top_k=body.top_k)
            ]

    @app.post("/analyses/{request_id}/cancel")
    def cancel(request_id: str):
        with lock:
            item = active.get(request_id)
        if item is None:
            return _problem("analysis_not_active", 404)
        control, audit = item
        stopped = control.cancel()
        audit.emit("cancellation_requested", engine_confirmed=stopped)
        return {
            "request_id": request_id,
            "status": "cancellation_requested",
            "engine_confirmed": stopped,
        }

    @app.post("/analyze", response_model=AnalysisOutput)
    async def analyze(body: AnalyzeInput, request: Request):
        request_id = request.headers.get("x-request-id") or uuid4().hex
        if not _REQUEST_ID.fullmatch(request_id):
            return _problem("invalid_request_id", 422)
        audit = RunAudit(
            request_id,
            body.source if body.source in service.sources() else "unknown",
            body.engine,
        )
        if body.engine not in service.engines(body.source):
            audit.emit("request_rejected", error="source_or_engine_not_authorized")
            return _problem("source_or_engine_not_authorized", 403, request_id)
        control = RunControl()
        with lock:
            if request_id in active:
                return _problem("request_already_active", 409, request_id)
            if len(active) >= max_active:
                return _problem("analysis_concurrency_limit", 429, request_id)
            active[request_id] = control, audit

        def run():
            try:
                result = service.product_analyze(
                    body.source,
                    body.question,
                    body.as_of,
                    mode=body.mode,
                    backend=body.engine,
                    include_knowledge=body.include_knowledge,
                    control=control,
                    audit=audit,
                )
                return _response(result, audit, body.mode)
            except ProductError as exc:
                audit.emit("request_rejected", error=exc.code)
                return _problem(exc.code, exc.http_status, request_id)
            except PermissionError:
                audit.emit("request_rejected", error="permission_denied")
                return _problem("permission_denied", 403, request_id)
            except EngineError as exc:
                return _problem(
                    exc.code, 409 if exc.code == "query_cancelled" else 503, request_id
                )
            except (SemanticError, ValueError):
                return _problem("invalid_analysis", 422, request_id)
            except OSError:
                return _problem("engine_unavailable", 503, request_id)
            finally:
                with lock:
                    active.pop(request_id, None)

        worker = asyncio.create_task(run_in_threadpool(run))
        try:
            return await asyncio.wait_for(asyncio.shield(worker), timeout=timeout_s)
        except TimeoutError:
            audit.emit("analysis_timeout")
            await run_in_threadpool(control.cancel)
            return _problem("analysis_timeout", 504, request_id)
        except asyncio.CancelledError:
            await run_in_threadpool(control.cancel)
            raise

    from datapilot.studio.entrypoints import configure_api

    configure_api(app, service)
    return app


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    uvicorn.run(
        create_app(), host="127.0.0.1", port=8765, access_log=False, proxy_headers=False
    )


if __name__ == "__main__":
    main()
