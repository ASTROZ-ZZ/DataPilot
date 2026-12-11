"""Core workspace configuration for local CLI and typed REST calls."""

import json
import sys
from typing import Literal

from datapilot.llm.models import ModelError
from datapilot.studio.analyst_service import analyze, draft_board, metric_draft
from datapilot.studio.dashboard import (
    DashboardSpec,
    load_dashboard,
    render_dashboard,
    save_dashboard,
)
from datapilot.studio.metrics import metrics, save_metric
from datapilot.studio.operators import OperatorRequest, run_operator
from datapilot.studio.specs import MetricSpec, SourceSpec, StudioError
from datapilot.studio.workflow import AnalysisInput, cancel_analysis, checkpoint


def configure_cli(parser, service):
    commands = parser.add_subparsers(dest="studio_action", required=True)
    for name in (
        "stage",
        "inspect",
        "publish",
        "sources",
        "metrics",
        "metric",
        "run",
        "save-board",
        "run-board",
    ):
        item = commands.add_parser(name)
        if name == "stage":
            item.add_argument("kind", choices=("csv", "parquet", "xlsx"))
        if name == "inspect":
            item.add_argument("file_id")
            item.add_argument("--sheet")
        if name in {"metrics", "metric"}:
            item.add_argument("source")
        if name == "run-board":
            item.add_argument("board")
        if name in {"publish", "metric", "save-board"}:
            item.add_argument("--expected", type=int, default=0)
    for name in ("analyst", "draft-board", "recommend"):
        item = commands.add_parser(name)
        if name == "analyst":
            item.add_argument(
                "--mode", choices=("offline", "deepseek"), default="offline"
            )
            item.add_argument("--run-id")
        item.add_argument("--case-id")
    parser.set_defaults(run=lambda args: run_cli(service.studio(), args))


def run_cli(store, args):
    try:
        match args.studio_action:
            case "stage":
                output = {"file_id": store.add(sys.stdin.buffer, args.kind)}
            case "inspect":
                output = store.inspect(args.file_id, args.sheet)
            case "publish":
                source = store.publish(
                    SourceSpec.model_validate_json(sys.stdin.read(65537)), args.expected
                )
                output = {
                    "snapshot_id": source.id,
                    "revision": source.revision,
                    "profile": source.profile,
                }
            case "sources":
                output = store.sources()
            case "metrics":
                output = {
                    key: {
                        "version": item[0],
                        "definition": item[1].model_dump(mode="json"),
                    }
                    for key, item in metrics(store, args.source).items()
                }
            case "analyst":
                request = AnalysisInput.model_validate_json(sys.stdin.read(65537))
                output = analyze(
                    store, request, mode=args.mode, run_id=args.run_id or args.case_id
                )
            case "draft-board":
                request = AnalysisInput.model_validate_json(sys.stdin.read(65537))
                output = draft_board(
                    store,
                    request.source,
                    request.window,
                    request.question,
                    event=request.event,
                    key=args.case_id,
                ).model_dump(mode="json")
            case "recommend":
                request = AnalysisInput.model_validate_json(sys.stdin.read(65537))
                output = metric_draft(
                    store, request.source, request.question, key=args.case_id
                )
            case "save-board":
                spec = DashboardSpec.model_validate_json(sys.stdin.read(65537))
                output = {
                    "id": spec.id,
                    "version": save_dashboard(store, spec, args.expected),
                }
            case "run-board":
                _, spec = load_dashboard(store, args.board)
                output = render_dashboard(store, spec)
            case "run":
                output = run_operator(
                    store, OperatorRequest.model_validate_json(sys.stdin.read(65537))
                )
            case "metric":
                spec = MetricSpec.model_validate_json(sys.stdin.read(65537))
                output = {
                    "version": save_metric(store, args.source, spec, args.expected)
                }
        print(json.dumps(output, ensure_ascii=False))
        return 0
    except (ValueError, OSError, ModelError) as exc:
        print(json.dumps({"error": getattr(exc, "code", "invalid_request")}))
        return 2


def configure_api(app, service):
    from fastapi import HTTPException

    def translate(exc):
        code = getattr(exc, "code", "invalid_request")
        raise HTTPException(
            status_code={
                "version_conflict": 409,
                "permission_denied": 403,
                "import_limit": 413,
            }.get(code, 422),
            detail=code,
        ) from None

    @app.post("/v1/studio/analyst")
    def analyst(
        request: AnalysisInput,
        mode: Literal["offline", "deepseek"] = "offline",
        run_id: str | None = None,
    ):
        try:
            return service.analyst(request, mode=mode, run_id=run_id)
        except (StudioError, ModelError) as exc:
            translate(exc)

    @app.get("/v1/studio/analyst/{run_id}")
    def analysis_status(run_id: str):
        try:
            state = checkpoint(service.studio(), run_id)
            if state is None:
                raise StudioError("invalid_run", "Analysis run was not found.")
            return state
        except StudioError as exc:
            translate(exc)

    @app.post("/v1/studio/analyst/{run_id}/cancel")
    def analysis_cancel(run_id: str):
        try:
            return {"cancelled": cancel_analysis(service.studio(), run_id)}
        except StudioError as exc:
            translate(exc)

    @app.post("/v1/studio/dashboards")
    def save(spec: DashboardSpec, expected_version: int = 0):
        try:
            return {
                "id": spec.id,
                "version": save_dashboard(service.studio(), spec, expected_version),
            }
        except StudioError as exc:
            translate(exc)

    @app.get("/v1/studio/dashboards/{board_id}")
    def board(board_id: str, version: int | None = None):
        try:
            revision, spec = load_dashboard(service.studio(), board_id, version)
            return {"version": revision, "spec": spec}
        except StudioError as exc:
            translate(exc)

    @app.post("/v1/studio/dashboards/render")
    def render(spec: DashboardSpec):
        try:
            return service.dashboard(spec)
        except StudioError as exc:
            translate(exc)

    @app.post("/v1/studio/analysis")
    def analyze(request: OperatorRequest):
        try:
            return service.operator(request)
        except StudioError as exc:
            translate(exc)

    @app.get("/v1/studio/sources")
    def sources():
        return service.studio().sources()

    @app.get("/v1/studio/sources/{source_id}")
    def source(source_id: str):
        try:
            snapshot = service.studio().snapshot(source_id)
            return {
                "snapshot_id": snapshot.id,
                "revision": snapshot.revision,
                "definition": snapshot.definition,
                "quality": snapshot.profile,
            }
        except StudioError as exc:
            translate(exc)

    @app.post("/v1/studio/sources")
    def publish(definition: SourceSpec, expected_revision: int = 0):
        try:
            snapshot = service.studio().publish(definition, expected_revision)
            return {
                "snapshot_id": snapshot.id,
                "revision": snapshot.revision,
                "quality": snapshot.profile,
            }
        except StudioError as exc:
            translate(exc)

    @app.post("/v1/studio/sources/{source_id}/metrics")
    def metric(source_id: str, definition: MetricSpec, expected_version: int = 0):
        try:
            return {
                "version": save_metric(
                    service.studio(), source_id, definition, expected_version
                )
            }
        except StudioError as exc:
            translate(exc)
