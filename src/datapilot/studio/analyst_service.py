"""Host-facing operations for offline or explicitly permitted model use."""

from typing import Literal
from uuid import uuid4

from pydantic import Field

from datapilot.semantic.registry import Definition
from datapilot.studio.completion import CompletionBudget
from datapilot.studio.dashboard import propose_dashboard
from datapilot.studio.egress import paid_model, recommend_metric
from datapilot.studio.specs import StudioError, Text
from datapilot.studio.workflow import checkpoint, run_analysis


class ActionSelection(Definition):
    action: Literal["review_segment", "check_process", "audit_data"]
    priority: Literal["high", "medium", "low"]
    monitoring_metric: Text
    basis: tuple[Text, ...] = Field(min_length=1, max_length=3)


class StrategySelection(Definition):
    actions: tuple[ActionSelection, ...] = Field(min_length=1, max_length=3)


_ACTIONS = {
    "review_segment": (
        "由运营分析师逐类复核本期与基期的业务变化，优先调查变化较大的类别。",
        "分组变化可以用于确定复核优先级。",
    ),
    "check_process": (
        "请流程负责人抽样复核状态流转和未完成记录，再核查各阶段的处理能力。",
        "当前结果可定位应复查的范围，缺少流程信息时无法确认原因。",
    ),
    "audit_data": (
        "请数据负责人核查各类别映射及采集时间，确认口径一致后再复核变化。",
        "可能存在数据范围或分类变化，需回到记录和口径验证。",
    ),
}


def render_action_selection(selection, task_ids, metrics):
    actions = []
    for item in selection.actions:
        if not set(item.basis) <= task_ids or item.monitoring_metric not in metrics:
            raise StudioError(
                "unverified_evidence",
                "A proposed action refers to unauthorized observations.",
            )
        action, rationale = _ACTIONS[item.action]
        actions.append(
            {
                "action": action,
                "rationale": rationale,
                "priority": item.priority,
                "basis": list(item.basis),
                "monitoring": f"每周复核登记指标 {item.monitoring_metric} 及其分组变化。",
            }
        )
    return {
        "actions": actions,
        "hypothesis_status": "unresolved",
        "missing_data": ["需补充流程日志、数据覆盖或运营记录以验证原因。"],
    }


def _event_permitted(event, permit):
    if event and not set(
        filter(None, (event.entity, event.time, event.event, *event.stage_times))
    ) <= set(permit.fields):
        raise StudioError(
            "egress_denied", "This event mapping is not included in the host permit."
        )


def analyze(
    store, request, *, mode="offline", purpose="analysis", run_id=None, request_cap=6
):
    if mode == "offline":
        return run_analysis(store, request, run_id=run_id)
    if mode != "deepseek":
        raise StudioError("model_configuration", "Unknown model mode.")
    key = run_id or uuid4().hex
    existing = checkpoint(store, key)
    if existing and existing["status"] != "running":
        # Read back the local result without placing another paid reservation.
        return run_analysis(store, request, run_id=key)
    budget = CompletionBudget(request_cap)
    if existing and existing["reason"] == "model_inflight":
        return run_analysis(
            store, request, run_id=key, completion_budget=budget, fact_references=True
        )
    with paid_model(
        store,
        request.source,
        request.question,
        purpose,
        key,
        budget.model_requests,
        completed_calls=existing["model_calls"] if existing else 0,
    ) as model:
        _event_permitted(request.event, model.permit)
        return run_analysis(
            store,
            request,
            model,
            run_id=key,
            allowed_metrics=set(model.permit.metrics),
            allowed_fields=set(model.permit.fields),
            model_view=model.observations,
            completion_budget=budget,
            fact_references=True,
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


def strategy_review(store, request, queries, *, key, bounded=False):
    """Request draft actions after the operator has run explicit verified analyses."""
    from datapilot.llm.models import ModelInput, ToolDefinition
    from datapilot.studio.operators import run_operator
    from datapilot.studio.workflow import StrategyProposal

    if not 1 <= len(queries) <= 3:
        raise StudioError(
            "invalid_plan", "Strategy review accepts one to three verified analyses."
        )
    with paid_model(
        store, request.source, request.question, "strategy", key, 1
    ) as model:
        tasks = []
        for index, query in enumerate(queries, 1):
            if (
                query.source != request.source
                or query.snapshot != request.snapshot
                or query.metric not in model.permit.metrics
                or not set(query.dimensions) <= set(model.permit.fields)
                or any(item.field not in model.permit.fields for item in query.filters)
            ):
                raise StudioError(
                    "egress_denied", "The analysis is outside the strategy permit."
                )
            result = run_operator(store, query)
            if not result["evidence"]:
                raise StudioError(
                    "unverified_evidence",
                    "The strategy requires verified query output.",
                )
            tasks.append(
                {
                    "id": f"task_{index}",
                    "result": result,
                    "request": query.model_dump(mode="json"),
                }
            )
        if bounded:
            tool = ToolDefinition(
                "choose_actions",
                "Select actions and monitor from verified tasks and permitted metric IDs.",
                StrategySelection.model_json_schema(),
            )
            reply = model.complete(
                ModelInput(
                    request.question,
                    str(request.window.end),
                    tuple(model.observations(task) for task in tasks),
                    system_prompt="Select practical actions. Quote only existing task IDs. Pick monitoring_metric from the metric field of a supplied observation. Review_segment means investigate changes by category, check_process means review processing, audit_data means verify definitions.",
                ),
                (tool,),
            ).call
            if reply.name != tool.name:
                raise StudioError("model_contract", "Unexpected strategy tool.")
            strategy = render_action_selection(
                StrategySelection.model_validate_json(reply.arguments),
                {task["id"] for task in tasks},
                set(model.permit.metrics),
            )
            return {
                "status": "draft",
                "source": request.source,
                "snapshot": request.snapshot,
                "tasks": tasks,
                "strategy": strategy,
                "mode": "bounded_assisted_review",
            }
        tool = ToolDefinition(
            "finish",
            "Propose actions referencing the supplied observations",
            StrategyProposal.model_json_schema(),
        )
        context = ModelInput(
            request.question,
            str(request.window.end),
            tuple(model.observations(task) for task in tasks),
            system_prompt="Draft practical and case-specific actions based only on observed results. Distinguish hypotheses and facts. Cite one or more valid task IDs per idea. Do not use digits or dates in action text. Claim no causal effect or future gains. Return one finish function call.",
        )
        reply = model.complete(context, (tool,)).call
        if reply.name != "finish":
            raise StudioError("model_contract", "Unexpected strategy tool.")
        proposal = StrategyProposal.model_validate_json(reply.arguments)
        allowed = {task["id"] for task in tasks}
        if any(not set(item.basis) <= allowed for item in proposal.actions):
            raise StudioError(
                "unverified_evidence", "Strategy cites an unknown query context."
            )
        if any(
            ch.isdecimal()
            for item in proposal.actions
            for ch in item.action + item.rationale + item.monitoring
        ):
            raise StudioError(
                "unverified_evidence",
                "Model-written figures cannot be published as advice.",
            )
    return {
        "status": "draft",
        "source": request.source,
        "snapshot": request.snapshot,
        "tasks": tasks,
        "strategy": proposal.model_dump(mode="json"),
        "mode": "assisted_review",
    }
