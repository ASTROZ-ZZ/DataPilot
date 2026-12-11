import json

import pytest
from test_studio_operators import workspace  # noqa: F401
from test_studio_workflow import analysis, call

from datapilot.llm.models import ModelError, ScriptedModel
from datapilot.studio.completion import CompletionBudget
from datapilot.studio.egress import STAGE, ExpansionLedger
from datapilot.studio.specs import StudioError
from datapilot.studio.workflow import checkpoint, run_analysis


@pytest.fixture
def studio(request):
    return request.getfixturevalue("workspace")


def report(
    *, basis=("task_1", "task_2"), monitoring="total", hypothesis="需复查渠道覆盖"
):
    return call(
        "submit_strategy",
        issue={"text": "总体及渠道变化值得复核", "basis": basis},
        judgment={"text": "优先核对变化分组", "basis": basis},
        hypothesis=hypothesis,
        actions=[
            {
                "action": "抽样核对分组交易归属",
                "owner": "运营分析师",
                "cadence": "每周",
                "priority": "high",
                "monitoring": monitoring,
                "basis": basis,
            }
        ],
        missing_data=["需补充流量明细"],
    )


def plan(*, comparison="mom", next_kind="dimension_compare"):
    return call(
        "plan",
        kind="compare",
        metric="total",
        comparison=comparison,
        reason="核对总体",
        requirements=[
            {"kind": "compare", "metric": "total", "comparison": comparison},
            {
                "kind": next_kind,
                "metric": "total",
                "dimensions": ["activity.channel"],
                "comparison": comparison,
            },
        ],
    )


def segment(context):
    assert context.observations[-1]["rows"][0]["baseline"] == "20"
    return call(
        "analyze",
        kind="dimension_compare",
        metric="total",
        dimensions=["activity.channel"],
        reason="从总体结果定位渠道",
        basis=["task_1"],
    )


def run(studio, *steps, limit=6):
    store, _ = studio
    return run_analysis(
        store,
        analysis(studio),
        ScriptedModel(steps),
        completion_budget=CompletionBudget(limit),
    )


def test_completion_and_recovery(studio):
    result = run(studio, plan(), segment, report())
    assert result["report_status"] == "complete" and result["status"] == "completed"
    assert result["strategy_origin"] == "scripted"
    assert result["query_calls"] == 6
    assert result["completion"] == {
        "ready": True,
        "missing": [],
        "task_ids": ["task_1", "task_2"],
    }
    assert [step["phase"] for step in result["turns"]] == ["plan", "analysis", "report"]
    store, _ = studio
    assert run_analysis(store, analysis(studio), run_id=result["run_id"]) == result


@pytest.mark.parametrize(
    "invalid,code",
    [
        (report(basis=("task_987",)), "report_references"),
        (call("submit_strategy", actions=[]), "report_format"),
        (report(hypothesis="可能损失100元"), "report_numeric_text"),
        (report(monitoring="other"), "report_monitoring"),
    ],
)
def test_single_report_repair(studio, invalid, code):
    def repair(context):
        assert code in context.feedback
        return report()

    result = run(studio, plan(), segment, invalid, repair)
    assert result["status"] == "completed"
    assert result["turns"][-2]["decision"] == code
    assert result["turns"][-1]["phase"] == "repair"


def test_report_repair_exhausted(studio):
    wrong = report(basis=("task_990",))
    outcome = run(studio, plan(), segment, wrong, wrong)
    assert outcome["report_status"] == "partial" and outcome["model_calls"] == 4
    assert not outcome["strategy"] and outcome["facts"]


def test_comparing_without_base_cannot_report(studio):
    wrong = call("finish")
    outcome = run(studio, plan(comparison="yoy"), wrong)
    assert outcome["report_status"] == "failed" and not outcome["facts"]
    assert outcome["completion"]["missing"] == ["requirement_1", "requirement_2"]
    assert outcome["tasks"][0]["result"]["status"] == "insufficient_data"
    assert outcome["stop_reason"] == "premature_finish"


def test_unexecuted_goal_leaves_two_report_calls_reserved(studio):
    def extra(kind):
        return call(
            "analyze", kind=kind, metric="total", reason="附加观察", basis=["task_1"]
        )

    outcome = run(studio, plan(), extra("kpi"), extra("trend"), extra("anomaly"))
    assert outcome["stop_reason"] == "incomplete_analysis_budget"
    assert outcome["model_calls"] == 4 and outcome["report_status"] == "partial"
    assert outcome["turns"][-1]["model_requests_left"] == 2
    assert outcome["completion"]["missing"] == ["requirement_2"]
    assert not outcome["strategy"]


def test_query_failure_and_missing_evidence_close_without_report(studio, monkeypatch):
    def fail(*args, **kwargs):
        raise StudioError("query_failed", "query failed")

    monkeypatch.setattr("datapilot.studio.workflow.run_operator", fail)
    result = run(studio, plan())
    assert result["report_status"] == "failed" and result["model_calls"] == 1
    assert not result["facts"] and not result["strategy"]
    assert result["stop_reason"] == "query_failed"


def test_unauthorized_source_remains_denied(studio):
    store, _ = studio
    payload = analysis(studio).model_dump()
    payload["source"] = "custom_unknown"
    with pytest.raises(StudioError):
        run_analysis(
            store,
            type(analysis(studio)).model_validate(payload),
            completion_budget=CompletionBudget(),
        )


def test_plan_cannot_declare_unauthorized_dimension(studio):
    declaration = json.loads(plan().arguments)
    declaration["requirements"][1]["dimensions"] = ["activity.member"]
    result = run(studio, call("plan", **declaration))
    assert result["stop_reason"] == "permission_denied" and result["query_calls"] == 0


def test_interrupted_model_is_never_replayed(studio):
    store, _ = studio
    request = analysis(studio)
    run_id = "f" * 32

    def interrupt(_):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run_analysis(
            store,
            request,
            ScriptedModel([interrupt]),
            run_id=run_id,
            completion_budget=CompletionBudget(),
        )
    assert checkpoint(store, run_id)["reason"] == "model_inflight"
    result = run_analysis(
        store, request, run_id=run_id, completion_budget=CompletionBudget()
    )
    assert result["report_status"] == "failed" and result["model_calls"] == 1
    assert result["stop_reason"] == "uncertain_model_attempt"


def test_suballocation_preserves_sixteen_global_requests(tmp_path):
    with ExpansionLedger(tmp_path / "ledger.sqlite") as ledger:
        ledger.trace = (STAGE, "closeout_holdout:example:estimate", 1)
        for index in range(59):
            ledger.db.execute(
                "INSERT INTO requests(stage,trial,started_at,bytes,state,input,output,cost) VALUES (?,?,?,?,?,?,?,?)",
                (STAGE, f"old:{index}", "", 100, "reported", 1, 1, "0.000001"),
            )
        ledger.require_capacity(STAGE, 1)
        with pytest.raises(ModelError):
            ledger.require_capacity(STAGE, 2)
