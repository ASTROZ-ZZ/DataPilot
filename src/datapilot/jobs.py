"""Run local scheduled analytics on an explicit clock and persist execution state."""

import argparse
import fcntl
import json
import os
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, model_validator

from datapilot.data.nyc_taxi import SOURCE_ID as NYC_SOURCE
from datapilot.engine.models import EngineError, ErrorCode
from datapilot.product import NYC_JOBS, NYC_QUESTIONS, ProductError
from datapilot.semantic.analytics import Study, shift_month
from datapilot.semantic.evidence import markdown_report
from datapilot.semantic.registry import QueryPlan, SemanticError, Window, load_registry
from datapilot.service import ApplicationService, RunControl


class JobSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    job_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,63}$")
    source_id: str = Field(max_length=40)
    metrics: tuple[str, ...] = Field(min_length=1, max_length=6)
    cadence: Literal["daily", "weekly", "monthly"] = "daily"
    timezone: str = Field(default="Asia/Shanghai", max_length=64)
    hour: int = Field(default=9, ge=0, le=23)
    minute: int = Field(default=0, ge=0, le=59)
    months: int = Field(default=1, ge=1, le=12)
    dimension: str | None = Field(default=None, max_length=40)
    compare: Literal["mom", "yoy", "both"] = "both"
    engine: Literal["duckdb", "clickhouse"] = "duckdb"
    model: Literal["offline"] = "offline"
    timeout_s: float = Field(default=90, gt=0, le=180)
    attempts: int = Field(default=2, ge=1, le=3)
    anomaly_percent: int = Field(default=20, ge=1, le=1000)
    output: Literal["json_and_markdown"] = "json_and_markdown"
    board: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{0,62}$")
    board_version: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def valid_scope(self):
        if len(self.metrics) != len(set(self.metrics)):
            raise ValueError("Duplicate job metric.")
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
            raise ValueError("Unknown reporting timezone.") from exc
        if self.board is not None:
            if (
                not self.source_id.startswith("custom_")
                or self.board_version is None
                or self.engine != "duckdb"
            ):
                raise ValueError(
                    "Custom reports require a pinned board and local DuckDB."
                )
            return self
        if self.board_version is not None:
            raise ValueError("Board version requires a board ID.")
        if self.source_id == NYC_SOURCE:
            if (
                not set(self.metrics) <= set(NYC_JOBS)
                or self.dimension is not None
                or self.engine != "duckdb"
            ):
                raise ValueError(
                    "NYC jobs require approved sample metrics on local DuckDB."
                )
            return self
        registry = load_registry(self.source_id)
        for metric in self.metrics:
            if metric not in registry.metrics:
                raise ValueError("Unknown job metric.")
            if self.dimension and (
                self.dimension not in registry.dimensions
                or registry.metrics[metric].fact
                not in registry.dimensions[self.dimension].fields
            ):
                raise ValueError("Incompatible job dimension.")
        return self


def due_date(job: JobSpec, clock: datetime) -> date | None:
    if clock.tzinfo is None:
        raise ValueError("Scheduler clock must include a timezone.")
    local = clock.astimezone(ZoneInfo(job.timezone))
    if (local.hour, local.minute) < (job.hour, job.minute):
        return None
    if job.cadence == "weekly" and local.weekday() != 0:
        return None
    if job.cadence == "monthly" and local.day != 1:
        return None
    return local.date()


def _period(job, reference):
    if job.cadence == "weekly":
        return (reference - timedelta(days=reference.weekday())).isoformat()
    if job.cadence == "monthly":
        return reference.replace(day=1).isoformat()
    return reference.isoformat()


def _result(state, report, comparison):
    analysis = report.analysis
    layers = []
    for role, part in analysis.components:
        evidence = part.raw.evidence
        layers.append(
            {
                "role": role,
                "query_id": evidence.query_id,
                "snapshot": evidence.snapshot_id,
                "backend": evidence.backend,
                "status": evidence.status,
                "sql_sha256": evidence.executed_sql_sha256,
            }
        )
    return {
        "metric": analysis.study.plan.metric,
        "version": analysis.components[0][1].query.metric.version,
        "comparison": comparison,
        "start": str(analysis.study.plan.window.start),
        "end_exclusive": str(analysis.study.plan.window.end),
        "claims": [
            {
                "field": "/".join(claim.key),
                "display": claim.display,
                "query_ids": claim.query_ids,
            }
            for claim in report.claims
        ],
        "evidence": layers,
        "knowledge": [
            {
                "id": item.citation_id,
                "source": item.source,
                "sha256": item.content_sha256,
            }
            for item in state["knowledge"]
        ],
        "limitations": analysis.limitations,
    }


@contextmanager
def _scheduler_lock(path):
    with path.open("a+b") as file:
        try:
            fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            try:
                yield True
            finally:
                fcntl.flock(file.fileno(), fcntl.LOCK_UN)


class Scheduler:
    def __init__(self, directory: Path, service=None):
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)
        self.service = service or ApplicationService.from_env()
        self._guard = threading.Lock()
        self._control = None
        with closing(self._connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs (
                    job TEXT, period TEXT, spec_hash TEXT, run_id TEXT UNIQUE, reference TEXT,
                    status TEXT, attempts INTEGER, PRIMARY KEY(job, period)
                );
                CREATE TABLE IF NOT EXISTS events (
                    run_id TEXT, ts TEXT, attempt INTEGER, event TEXT, code TEXT
                );
            """)

    def _connect(self):
        connection = sqlite3.connect(self.directory / "jobs.sqlite3", timeout=2)
        connection.row_factory = sqlite3.Row
        return connection

    def stop(self) -> bool:
        with self._guard:
            control = self._control
        if control is None:
            return False
        control.cancel()
        return True

    def status(self):
        with closing(self._connect()) as db:
            return {
                "runs": [
                    dict(row)
                    for row in db.execute("SELECT * FROM runs ORDER BY job, period")
                ],
                "events": [
                    dict(row)
                    for row in db.execute("SELECT * FROM events ORDER BY rowid")
                ],
            }

    def tick(self, job: JobSpec, clock: datetime) -> dict:
        reference = due_date(job, clock)
        return self.run(job, reference) if reference else {"status": "not_due"}

    def _execute_job(self, job, reference, control):
        if job.board is not None:
            from datapilot.studio.dashboard import load_dashboard
            from datapilot.studio.specs import WindowSpec

            version, spec = load_dashboard(
                self.service.studio(), job.board, job.board_version
            )
            if spec.source != job.source_id or not set(job.metrics) <= {
                item.query.metric for item in spec.components
            }:
                raise SemanticError(
                    "The board is outside the scheduled data capability."
                )
            end = reference.replace(day=1)
            window = WindowSpec(start=shift_month(end, -job.months), end=end)
            result = self.service.dashboard(
                spec, window=window, query_hook=control.check
            )
            for item in result["components"]:
                data = item["data"]
                if data["status"] not in {
                    "ok",
                    "no_data",
                    "insufficient_data",
                } or not data.get("evidence"):
                    raise SemanticError(
                        "A scheduled board component lacked verified evidence."
                    )
            lines = [
                f"# {spec.title}",
                "",
                f"数据快照 `{result['snapshot']}` · 看板 v{version} · [{window.start}, {window.end})",
            ]
            for component in result["components"]:
                data = component["data"]
                lines.extend(
                    ["", f"## {component['title']}", "", f"状态 {data['status']}"]
                )
                for row in data["rows"]:
                    values = " / ".join(str(value) for value in row["key"])
                    lines.append(f"- {values} = {row.get('value')}")
                lines.extend(
                    f"- Query ID `{item['query_id']}`" for item in data["evidence"]
                )
            return {
                "board": result,
                "board_version": version,
                "metrics": list(job.metrics),
                "alerts": [],
            }, "\n".join(lines) + "\n"
        if job.source_id == NYC_SOURCE:
            metrics, sections = [], []
            for metric in job.metrics:
                result = self.service.product_analyze(
                    job.source_id,
                    NYC_QUESTIONS[metric][0],
                    backend=job.engine,
                    control=control,
                )
                metrics.append(
                    {
                        "metric": metric,
                        "version": result.metric_version,
                        "window": [str(result.start), str(result.end)],
                        "values": result.result,
                        "evidence": [asdict(item) for item in result.evidence],
                        "anomaly": {
                            "status": "insufficient_data",
                            "reason": "fixed_month_sample",
                        },
                    }
                )
                sections.append(result.markdown())
            return {"metrics": metrics, "alerts": []}, "\n\n".join(sections)
        end = reference.replace(day=1)
        window = Window(start=shift_month(end, -job.months), end=end)
        registry = load_registry(job.source_id)
        metrics, alerts, sections = [], [], []
        for metric in job.metrics:
            for compare in ("mom", "yoy") if job.compare == "both" else (job.compare,):
                control.check()
                study = Study(
                    plan=QueryPlan(metric=metric, window=window, as_of=reference),
                    breakdown=job.dimension,
                    compare=compare,
                )
                state = self.service.analyze_study(
                    job.source_id,
                    study,
                    registry.metrics[metric].label,
                    backend=job.engine,
                    include_knowledge=True,
                    control=control,
                )
                report = state["report"]
                if report is None:
                    raise SemanticError("A scheduled report lacked verified evidence.")
                data = _result(state, report, compare)
                value = (
                    report.analysis.comparison.percent
                    if report.analysis.comparison
                    else None
                )
                status = (
                    "insufficient_data"
                    if value is None
                    else (
                        "threshold_exceeded"
                        if abs(value) >= job.anomaly_percent
                        else "within_threshold"
                    )
                )
                data["anomaly"] = {
                    "status": status,
                    "threshold_percent": job.anomaly_percent,
                }
                if status == "threshold_exceeded":
                    verified = next(
                        claim
                        for claim in data["claims"]
                        if claim["field"] == "comparison/percent"
                    )
                    alerts.append({"metric": metric, "comparison": compare, **verified})
                metrics.append(data)
                citations = "\n".join(
                    f"- {item['id']} · {item['source']}" for item in data["knowledge"]
                )
                sections.append(
                    markdown_report(report) + f"\n异常规则状态 {status}\n" + citations
                )
        control.check()
        return {"metrics": metrics, "alerts": alerts}, "\n\n".join(sections)

    def run(self, job: JobSpec, reference: date) -> dict:
        key = _period(job, reference)
        excluded = {"board", "board_version"} if job.board is None else None
        spec_hash = sha256(job.model_dump_json(exclude=excluded).encode()).hexdigest()
        with _scheduler_lock(self.directory / "scheduler.lock") as available:
            if not available:
                return {"status": "busy"}
            return self._run_locked(job, reference, key, spec_hash)

    def _run_locked(self, job, reference, key, spec_hash):
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT * FROM runs WHERE job=? AND period=?", (job.job_id, key)
            ).fetchone()
            if row and (
                row["spec_hash"] != spec_hash
                or row["reference"] != reference.isoformat()
            ):
                return {"status": "conflict", "run_id": row["run_id"]}
            if row and row["status"] in {"completed", "cancelled", "failed"}:
                return {
                    "status": row["status"],
                    "run_id": row["run_id"],
                    "duplicate": True,
                }
            run_id = row["run_id"] if row else uuid4().hex
            start = row["attempts"] if row else 0
            report_dir = self.directory / run_id
            if row and report_dir.is_dir():
                self._save(db, run_id, start, "completed", None)
                return {"status": "completed", "run_id": run_id, "duplicate": True}
            if row and row["status"] == "running":
                self._save(db, run_id, start, "interrupted", "process_interrupted")
            if not row:
                with db:
                    db.execute(
                        "INSERT INTO runs VALUES (?, ?, ?, ?, ?, 'pending', 0)",
                        (job.job_id, key, spec_hash, run_id, reference.isoformat()),
                    )
            if start >= job.attempts:
                self._save(db, run_id, start, "failed", "retry_limit")
                return {"status": "failed", "run_id": run_id}
            for attempt in range(start + 1, job.attempts + 1):
                self._save(db, run_id, attempt, "running", None)
                control = RunControl()
                with self._guard:
                    self._control = control
                try:
                    with ThreadPoolExecutor(1) as pool:
                        future = pool.submit(self._execute_job, job, reference, control)
                        try:
                            result, markdown = future.result(timeout=job.timeout_s)
                        except KeyboardInterrupt:
                            control.cancel()
                            raise EngineError(
                                ErrorCode.CANCELLED, "Job stopped."
                            ) from None
                        except TimeoutError:
                            control.cancel()
                            raise EngineError(
                                ErrorCode.TIMEOUT, "Job deadline reached."
                            ) from None
                    control.check()
                    result.update(
                        run_id=run_id,
                        job_id=job.job_id,
                        source=job.source_id,
                        reference=str(reference),
                    )
                    with TemporaryDirectory(
                        prefix=".report-", dir=self.directory
                    ) as temporary:
                        staging = Path(temporary) / "publish"
                        staging.mkdir()
                        (staging / "report.json").write_text(
                            json.dumps(result, ensure_ascii=False, indent=2)
                        )
                        (staging / "report.md").write_text(markdown)
                        if result["alerts"]:
                            (staging / "alerts.json").write_text(
                                json.dumps(result["alerts"], ensure_ascii=False)
                            )
                        os.rename(staging, report_dir)
                    self._save(db, run_id, attempt, "completed", None)
                    return {"status": "completed", "run_id": run_id}
                except (
                    EngineError,
                    OSError,
                    SemanticError,
                    ValueError,
                    PermissionError,
                ) as exc:
                    code = (
                        exc.code
                        if isinstance(exc, (EngineError, ProductError))
                        else type(exc).__name__
                    )
                    if code == ErrorCode.CANCELLED:
                        status = "cancelled"
                    elif attempt < job.attempts and code in {
                        ErrorCode.TIMEOUT,
                        ErrorCode.EXECUTION,
                        "OSError",
                    }:
                        status = "retry_pending"
                    else:
                        status = "failed"
                    self._save(db, run_id, attempt, status, code)
                    if status != "retry_pending":
                        return {"status": status, "run_id": run_id, "error": code}
                finally:
                    with self._guard:
                        self._control = None

    @staticmethod
    def _save(db, run_id, attempt, status, code):
        with db:
            db.execute(
                "UPDATE runs SET status=?, attempts=? WHERE run_id=?",
                (status, attempt, run_id),
            )
            db.execute(
                "INSERT INTO events VALUES (?, ?, ?, ?, ?)",
                (run_id, datetime.now(UTC).isoformat(), attempt, status, code),
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("run", "tick", "status"))
    parser.add_argument("--store", type=Path, default=Path("data/reports"))
    parser.add_argument("--job", type=Path)
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--now", type=datetime.fromisoformat)
    args = parser.parse_args()
    scheduler = Scheduler(args.store)
    if args.mode == "status":
        result = scheduler.status()
    elif not args.job:
        parser.error("--job is required")
    else:
        job = JobSpec.model_validate_json(args.job.read_text())
        if args.mode == "run":
            result = scheduler.run(
                job, args.as_of or datetime.now(ZoneInfo(job.timezone)).date()
            )
        else:
            result = scheduler.tick(job, args.now or datetime.now(UTC))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result.get("status") in {"failed", "cancelled", "conflict", "busy"}:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
