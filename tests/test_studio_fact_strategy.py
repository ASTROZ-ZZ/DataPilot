import json
from copy import deepcopy
from pathlib import Path

import pytest
from test_studio_completion import plan, report, studio  # noqa: F401
from test_studio_operators import workspace  # noqa: F401
from test_studio_workflow import analysis, call

from datapilot.llm.models import ScriptedModel
from datapilot.studio.completion import CompletionBudget
from datapilot.studio.facts import resolve_facts, scoped_facts
from datapilot.studio.specs import StudioError
from datapilot.studio.workflow import run_analysis

HISTORY = json.loads(
    (
        Path(__file__).resolve().parents[1]
        / "benchmarks/p5_studio/product-final-results.json"
    ).read_text()
)["live_runs"]


def fact_run(fixture, *steps, **kwargs):
    store, _ = fixture
    return run_analysis(
        store,
        analysis(fixture),
        ScriptedModel(steps),
        completion_budget=CompletionBudget(),
        fact_references=True,
        **kwargs,
    )


def follow(context, *, reference=None):
    observation = context.observations[-1]
    assert observation["rows"][0]["baseline"] == "20"
    return call(
        "analyze",
        kind="dimension_compare",
        metric="total",
        dimensions=["activity.channel"],
        reason="从已查总体定位渠道",
        **({"basis": [reference]} if reference is not None else {}),
    )


def fact_report(context, *, text=None, ids=None):
    ids = (
        ids
        if ids is not None
        else tuple(
            item["fact_id"] for item in context.observations if "fact_id" in item
        )
    )
    output = json.loads(report(basis=ids).arguments)
    output["issue"]["text"] = text or "总体结果为 {{" + ids[0] + "}}"
    return call("submit_strategy", **output)


def test_host_binds_only_eligible_fact_and_renders_values(request):
    fixture = request.getfixturevalue("studio")
    run = fact_run(fixture, plan(), follow, fact_report)
    assert run["report_status"] == "complete" and run["query_calls"] == 6
    a, b = run["facts"]
    assert run["tasks"][1]["fact_basis"] == [a["fact_id"]]
    assert a["run_id"] == run["run_id"] and a["metric_version"] == 1
    assert b["dimensions"] == ["activity.channel"]
    assert a["derived"][0]["relative_percent"] == "0"
    markdown = run["strategy"]["markdown"]
    assert "20 → 20" in markdown and a["query_ids"][0] in markdown
    assert "{{" not in markdown and "待验证假设" in markdown


def test_historical_metric_names_rejected_and_repair_can_use_fact(request):
    prior = next(item for item in HISTORY if item["reason"] == "unverified_evidence")
    wrong = prior["turns"][-1]["tool"]["basis"][0]
    assert wrong == "fulfillment_rate"

    def repair(context):
        feedback = json.loads(context.feedback)["correction"]
        fields = json.loads(feedback)["errors"]
        assert (
            fields[0]["field"] == "basis" and fields[0]["type"] == "unknown_reference"
        )
        return follow(context)

    run = fact_run(
        request.getfixturevalue("studio"),
        plan(),
        lambda ctx: follow(ctx, reference=wrong),
        repair,
        fact_report,
    )
    assert run["report_status"] == "complete"
    assert [turn["decision"] for turn in run["turns"]].count("unverified_evidence") == 1
    assert run["query_calls"] == 6


@pytest.mark.parametrize(
    "claim,code",
    [
        ("预计损失100元", "report_numeric_text"),
        ("现有变化已证实流量导致收入下降", "report_causal_claim"),
        ("此方案保证收益", "report_causal_claim"),
        ("收入少了十万元", "report_causal_claim"),
        ("事实为 {{fact_123456789abcdef0_1}}", "report_references"),
    ],
)
def test_unverified_numbers_or_claims_never_publish(request, claim, code):
    prior = next(item for item in HISTORY if item["reason"] == "report_numeric_text")
    assert prior["turns"][-1]["decision"] == "report_numeric_text"
    draft = lambda context: fact_report(context, text=claim)  # noqa: E731
    result = fact_run(request.getfixturevalue("studio"), plan(), follow, draft, draft)
    assert result["report_status"] == "partial" and not result["strategy"]
    assert result["stop_reason"] == code


def test_foreign_scope_cannot_be_a_fact_reference(request):
    result = fact_run(request.getfixturevalue("studio"), plan(), follow, fact_report)
    local = result["facts"][0]
    handle = local["fact_id"]
    scope = {key: local[key] for key in ("run_id", "source", "snapshot")}
    for altered in (
        {"run_id": "foreign"},
        {"snapshot": "foreign"},
        {"source": "foreign"},
        {"evidence": [local["evidence"][0] | {"snapshot_id": "foreign"}]},
    ):
        wrong = deepcopy(local) | altered
        with pytest.raises(StudioError, match="authorized"):
            resolve_facts([handle], scoped_facts([wrong], **scope))
    with pytest.raises(StudioError, match="authorized"):
        resolve_facts(["fact_1111111111111111_1"], scoped_facts([local], **scope))


def test_unexposed_observation_cannot_be_cited(request):
    def masked(task, fact):
        return {"task_id": task["id"], "rows": []}

    run = fact_run(
        request.getfixturevalue("studio"),
        plan(),
        follow,
        fact_report,
        model_view=masked,
    )
    assert run["report_status"] == "partial" and run["model_calls"] == 1
    assert run["stop_reason"] == "unverified_evidence"
