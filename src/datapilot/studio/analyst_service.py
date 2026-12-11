"""Host-facing operations for offline or explicitly permitted model use."""

from uuid import uuid4

from datapilot.studio.dashboard import propose_dashboard
from datapilot.studio.egress import paid_model, recommend_metric
from datapilot.studio.specs import StudioError
from datapilot.studio.workflow import checkpoint, run_analysis


def _event_permitted(event, permit):
    if event and not set(
        filter(None, (event.entity, event.time, event.event, *event.stage_times))
    ) <= set(permit.fields):
        raise StudioError(
            "egress_denied", "This event mapping is not included in the host permit."
        )


def analyze(store, request, *, mode="offline", purpose="analysis", run_id=None):
    if mode == "offline":
        return run_analysis(store, request, run_id=run_id)
    if mode != "deepseek":
        raise StudioError("model_configuration", "Unknown model mode.")
    key = run_id or uuid4().hex
    existing = checkpoint(store, key)
    if existing and existing["status"] != "running":
        # Read back the local result without placing another paid reservation.
        return run_analysis(store, request, run_id=key)
    with paid_model(store, request.source, request.question, purpose, key, 6) as model:
        _event_permitted(request.event, model.permit)
        return run_analysis(
            store,
            request,
            model,
            run_id=key,
            allowed_metrics=set(model.permit.metrics),
            allowed_fields=set(model.permit.fields),
            model_view=model.observations,
        )


def draft_board(
    store, source, window, question, *, event=None, purpose="dashboard", key=None
):
    with paid_model(store, source, question, purpose, key or uuid4().hex, 1) as model:
        _event_permitted(event, model.permit)
        return propose_dashboard(
            store,
            source,
            window,
            question,
            model,
            reportable=set(model.permit.metrics),
            allowed_fields=set(model.permit.fields),
            event=event,
        )


def metric_draft(store, source, question, *, key=None):
    with paid_model(store, source, question, "metric", key or uuid4().hex, 1) as model:
        return recommend_metric(
            store, source, question, model, set(model.permit.metrics)
        )
