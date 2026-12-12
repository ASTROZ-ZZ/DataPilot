"""F1. Only response counts and stop labels survive; follow-up arguments are reconstructed."""

import json
from dataclasses import replace
from datetime import date
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from test_expansion_protocol import function, response
from test_studio_completion import plan
from test_studio_fact_strategy import fact_report, fact_run
from test_studio_operators import workspace  # noqa: F401
from test_studio_workflow import analysis, call

from datapilot.llm.adapter import ModelSettings
from datapilot.llm.models import ModelReply, ScriptedModel, ToolCall
from datapilot.studio import workflow
from datapilot.studio.completion import CompletionBudget
from datapilot.studio.egress import (
    ExpansionLedger,
    GovernedModel,
    Permit,
    expansion_adapter,
    signature,
)
from datapilot.studio.specs import StudioError

ROOT = Path(__file__).resolve().parents[1] / "benchmarks/p5_studio"
HISTORY = json.loads((ROOT / "strategy-evidence-results.json").read_text())["runs"]
FIRST = json.loads((ROOT / "acceptance-summary.json").read_text())["runs"]


@pytest.fixture
def studio(request):
    return request.getfixturevalue("workspace")


def item(kind="dimension_compare", key="seg", **kwargs):
    args = {"metric": "total", "reason": "check segments", "kind": kind}
    if kind in {"breakdown", "dimension_compare", "rank", "contribution"}:
        args["dimensions"] = ["activity.channel"]
    return replace(call("analyze", **(args | kwargs)), call_id=key)


def batch(*items):
    return ModelReply(items[0], additional=items[1:])


def followups(n):
    return [item(), item("breakdown", "groups"), item("trend", "series")][:n]


@pytest.mark.parametrize("index", [0, 1])
def test_recorded_count_with_real_graph_and_mock_wire(
    studio, index, tmp_path, monkeypatch
):
    prior = HISTORY[index]
    n = prior["attempts"][-1]["tool_count"]
    assert prior["stop_reason"] == "model_invalid_response" and n == [3, 2][index]
    assert prior["attempts"][-1]["terminal_reason"] == "tool_calls"
    store, snapshot = studio
    req = analysis(studio)
    permit = Permit(
        source=req.source,
        snapshot=req.snapshot,
        revision=snapshot.revision,
        signature=signature(store, snapshot),
        expires_on=date.today(),
        questions=(req.question,),
        metrics=("total",),
        fields=("activity.channel",),
        group_values=("web", "store", "total", "2025-02-01"),
        tool_results=True,
    )
    monkeypatch.setattr("datapilot.studio.egress.permit_for", lambda *_: permit)
    items = followups(n)
    wires = []

    def wire(request):
        body = json.loads(request.content)
        wires.append(body)
        name = body["tool_choice"]["function"]["name"]
        if name == "plan":
            requirements = json.loads(plan().arguments)["requirements"][:1]
            for c in items:
                args = json.loads(c.arguments)
                del args["reason"]
                requirements.append(args)
            return response(
                [function(name, "overall", json.dumps({"requirements": requirements}))]
            )
        if name == "analyze":
            assert "baseline" in str(body["messages"])
            assert body["messages"][-1]["tool_call_id"] == "overall"
            return response([function(c.name, c.call_id, c.arguments) for c in items])
        assert name == "submit_strategy"
        messages = body["messages"]
        assistant = messages[-n - 1]
        replies = messages[-n:]
        ids = [c.call_id for c in items]
        assert [c["id"] for c in assistant["tool_calls"]] == ids
        assert [r["tool_call_id"] for r in replies] == ids
        data = [json.loads(r["content"]) for r in replies]
        assert [r["task_id"] for r in data] == [f"task_{i + 2}" for i in range(n)]
        assert "query_id" not in str(messages)
        original = json.loads(messages[1]["content"])["observations"][-1]
        refs = [original["fact_id"], *(r["fact_id"] for r in data)]
        return response(
            [function(name, "report", fact_report(None, ids=refs).arguments)]
        )

    settings = ModelSettings(
        model="deepseek-flash",
        base_url="https://api.deepseek.com",
        api_key="offline-placeholder",
        provider="deepseek",
    )
    with ExpansionLedger(tmp_path / "offline.sqlite") as ledger:
        client = expansion_adapter(settings, ledger, httpx.MockTransport(wire))
        key = uuid4().hex
        try:
            model = GovernedModel(store, permit, ledger, client, "dev", key, 6)
            result = workflow.run_analysis(
                store,
                req,
                model,
                run_id=key,
                allowed_metrics=set(permit.metrics),
                allowed_fields=set(permit.fields),
                model_view=model.observations,
                completion_budget=CompletionBudget(),
                fact_references=True,
            )
        finally:
            client.close()
    assert result["report_status"] == "complete", (result["stop_reason"], len(wires))
    assert len(wires) == result["model_calls"] == 3
    verify(result, n)


def verify(result, n):
    assert result["query_calls"] == n + 5
    assert len(result["facts"]) == len(result["tasks"]) == n + 1
    ids = set()
    for task, fact in zip(result["tasks"], result["facts"], strict=True):
        assert task["id"] == fact["task_id"]
        assert fact["query_ids"] == [e["query_id"] for e in task["result"]["evidence"]]
        assert not ids.intersection(fact["query_ids"])
        ids.update(fact["query_ids"])
        if task["basis"]:
            assert task["basis"] == ["task_1"]
            assert task["fact_basis"] == [result["facts"][0]["fact_id"]]
    assert len(ids) == n + 5
    assert "20 → 20" in result["strategy"]["markdown"]


def test_scripted_to_markdown(studio):
    run = fact_run(studio, plan(), batch(*followups(3)), fact_report)
    assert run["report_status"] == "complete"
    verify(run, 3)
    assert (
        workflow.run_analysis(studio[0], analysis(studio), run_id=run["run_id"]) == run
    )


@pytest.mark.parametrize(
    "bad,reason",
    [
        (item("trend", "seg"), "model_invalid_response"),
        (item(key="copy", grain="day"), "duplicate_task"),
        (item("trend", "next", basis=["task_2"]), "unverified_evidence"),
        (
            item("trend", "next", basis=["fact_0000000000000000_1"]),
            "unverified_evidence",
        ),
        (item("trend", "next", source="custom_hidden"), "permission_denied"),
        (item("trend", "next", metric="secret"), "permission_denied"),
        (item("rank", "next", dimensions=["activity.member"]), "permission_denied"),
        (item("rank", "next", dimensions=[]), "model_contract"),
        (ToolCall("finish", "{}", "done"), "model_contract"),
        (ToolCall("shell", "{}", "bad"), "model_contract"),
        (ToolCall("analyze", "[]", "bad"), "model_contract"),
    ],
)
def test_preflight_no_partial_execution(studio, bad, reason):
    run = fact_run(studio, plan(), batch(item(), bad))
    assert run["stop_reason"] == reason
    assert run["report_status"] == "partial" and not run["strategy"]
    assert run["query_calls"] == 2 and len(run["tasks"]) == 1


@pytest.mark.parametrize("code", ["query_failed", "query_timeout", "cancelled"])
def test_stop_with_verified_prefix(studio, monkeypatch, code):
    original = workflow.run_operator
    visited = []
    key = uuid4().hex

    def execute(store, request, **kwargs):
        visited.append(request.kind)
        if request.kind == "breakdown":
            if code == "query_timeout":
                raise TimeoutError
            if code == "cancelled":
                assert workflow.cancel_analysis(store, key)
                kwargs["query_hook"]()
            raise StudioError(code, "offline")
        return original(store, request, **kwargs)

    monkeypatch.setattr(workflow, "run_operator", execute)
    run = fact_run(studio, plan(), batch(*followups(3)), fact_report, run_id=key)
    assert run["stop_reason"] == code and run["report_status"] == "partial"
    assert len(run["facts"]) == 2 and run["query_calls"] == 6
    assert visited == ["compare", "dimension_compare", "breakdown"]
    assert not run["strategy"] and run["model_calls"] == 2
    assert [(t["id"], t["status"]) for t in run["stopped_tools"]] == [
        ("groups", "failed"),
        ("series", "not_executed"),
    ]


@pytest.mark.parametrize(
    "limit", ["tool_budget", "query_budget", "uncertain_query_attempt"]
)
def test_resume_limits(studio, limit):
    store, _ = studio
    run = fact_run(studio, plan())
    saved = workflow.checkpoint(store, run["run_id"])
    saved.update(status="running", reason=None)
    if limit == "tool_budget":
        saved["tasks"] *= 7
    elif limit == "query_budget":
        saved["query_calls"] = 16
    else:
        saved["inflight_sql"] = True
    workflow._checkpoint(store, saved)
    out = fact_run(studio, batch(*followups(2)), run_id=run["run_id"])
    assert out["query_calls"] == saved["query_calls"] and out["stop_reason"] == limit


def test_early_r5_two_analyses_with_prior_task(studio):
    for name in ("cart_first", "service_first"):
        assert FIRST[name]["rejected_response"] == dict(
            http_status=200,
            finish_reason="tool_calls",
            tool_count=2,
            batch_executed=False,
        )
    steps = [
        item("compare", "initial"),
        batch(item(basis=["task_1"]), item("trend", "trend", basis=["task_1"])),
        call("finish"),
    ]
    result = workflow.run_analysis(studio[0], analysis(studio), ScriptedModel(steps))
    assert result["status"] == "completed" and result["query_calls"] == 7


def test_resume_only_unfinished_suffix(studio, monkeypatch):
    store, _ = studio
    key = uuid4().hex
    original = workflow.run_operator
    visited = []

    def interrupt(store, spec, **kwargs):
        visited.append(spec.kind)
        if spec.kind == "breakdown" and visited.count("breakdown") == 1:
            raise KeyboardInterrupt
        return original(store, spec, **kwargs)

    monkeypatch.setattr(workflow, "run_operator", interrupt)
    with pytest.raises(KeyboardInterrupt):
        fact_run(studio, plan(), batch(*followups(3)), run_id=key)
    prior = workflow.checkpoint(store, key)
    assert prior["pending"]["tool_call_id"] == "groups" and prior["query_calls"] == 6
    run = fact_run(studio, fact_report, run_id=key)
    assert run["report_status"] == "complete"
    assert run["tasks"][:2] == prior["tasks"]
    assert visited == [
        "compare",
        "dimension_compare",
        "breakdown",
        "breakdown",
        "trend",
    ]
    verify(run, 3)


@pytest.mark.parametrize("invalid", [False, True])
def test_choose_next_wire_batch(tmp_path, invalid):
    from test_expansion_protocol import TOOL, client

    from datapilot.llm.models import ModelError, ModelInput

    calls = [
        function(
            id_=c.call_id,
            args=json.dumps({"choice": "analyze", "analyze": json.loads(c.arguments)}),
        )
        for c in followups(2)
    ]
    if invalid:
        calls[-1] = function(id_="stop")
    ledger, model, _ = client(tmp_path, calls)
    with ledger:
        try:
            if invalid:
                with pytest.raises(ModelError):
                    model.complete(ModelInput("q", None), (TOOL,))
            else:
                result = model.complete(ModelInput("q", None), (TOOL,))
                assert [c.call_id for c in result.calls] == ["seg", "groups"]
                with pytest.raises(ModelError):
                    _ = result.call
        finally:
            model.close()
