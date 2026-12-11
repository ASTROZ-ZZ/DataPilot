import json
from datetime import date
from hashlib import sha256

import pytest
from test_studio_operators import workspace  # noqa: F401

from datapilot.llm.models import (
    ModelError,
    ModelInput,
    ModelReply,
    ScriptedModel,
    ToolCall,
)
from datapilot.studio.egress import (
    STAGE,
    ExpansionLedger,
    GovernedModel,
    Permit,
    signature,
)
from datapilot.studio.workflow import AnalysisInput, run_analysis


def call(name, **arguments):
    return ToolCall(name, json.dumps(arguments))


def analysis(studio):
    _, snapshot = studio
    return AnalysisInput.model_validate(
        {
            "source": "custom_events",
            "snapshot": snapshot.id,
            "question": "比较总量变化，再看渠道",
            "window": {"start": "2025-02-01", "end": "2025-03-01"},
        }
    )


def test_actual_evidence_conditions_new_task(request):
    studio = request.getfixturevalue("workspace")
    store, _ = studio

    def choose(context):
        result = context.observations[-1]
        assert result["rows"][0]["baseline"] == "20"
        return call(
            "analyze",
            kind="contribution",
            metric="total",
            dimensions=["activity.channel"],
            reason="核对渠道差额",
            basis=["task_1"],
        )

    model = ScriptedModel(
        [
            call("analyze", kind="compare", metric="total", reason="先看总体"),
            choose,
            call(
                "finish",
                actions=[
                    {
                        "action": "复核渠道订单",
                        "rationale": "检查分组走势",
                        "monitoring": "跟踪交易量",
                        "priority": "high",
                        "basis": ["task_2"],
                    }
                ],
            ),
        ]
    )
    result = run_analysis(store, analysis(studio), model)
    assert result["status"] == "completed" and result["model_calls"] == 3
    assert result["query_calls"] == 6
    assert result["tasks"][1]["basis"] == ["task_1"]
    assert result["strategy"]["actions"][0]["basis"] == ["task_2"]
    assert run_analysis(store, analysis(studio), run_id=result["run_id"]) == result


def test_reject_fabricated_reference(request):
    studio = request.getfixturevalue("workspace")
    store, _ = studio
    model = ScriptedModel(
        [
            call("analyze", kind="kpi", metric="total", reason="先看总体"),
            call(
                "finish",
                actions=[
                    {
                        "action": "复核渠道",
                        "rationale": "模型建议",
                        "monitoring": "监控总量",
                        "priority": "low",
                        "basis": ["task_999"],
                    }
                ],
            ),
        ]
    )
    outcome = run_analysis(store, analysis(studio), model)
    assert (
        outcome["status"] == "partial"
        and outcome["stop_reason"] == "unverified_evidence"
    )
    assert not outcome["strategy"] and len(outcome["facts"]) == 1


def test_expansion_budget_partitions_and_reserved_failure(tmp_path):
    with ExpansionLedger(tmp_path / "budget.sqlite") as ledger:
        ledger.trace = (STAGE, "acceptance:example:estimate", 1)
        ledger.require_capacity(STAGE, 12)
        with pytest.raises(ModelError):
            ledger.require_capacity(STAGE, 13)
        with pytest.raises(ModelError):
            ledger.require_capacity("product", 1)
        ledger.db.execute(
            "INSERT INTO requests(stage,trial,started_at,bytes,state) VALUES (?,?,?,?,?)",
            (STAGE, "acceptance:example:1", "", 100, "reserved"),
        )
        with pytest.raises(ModelError):
            ledger.require_capacity(STAGE, 1)


def test_egress_trims_unapproved_dimensions_and_aggregate_labels(
    request, monkeypatch, tmp_path
):
    studio = request.getfixturevalue("workspace")
    store, snapshot = studio
    permit = Permit(
        source="custom_events",
        snapshot=snapshot.id,
        revision=snapshot.revision,
        signature=signature(store, snapshot),
        expires_on=date.today(),
        questions=("Allowed",),
        metrics=("total",),
        fields=("activity.channel",),
        group_values=("web",),
        tool_results=True,
    )
    monkeypatch.setattr("datapilot.studio.egress.permit_for", lambda *_: permit)
    received = []

    class Client:
        def complete(self, context, _):
            received.append(context.to_json())
            return ModelReply(call("finish"))

    with ExpansionLedger(tmp_path / "budget.sqlite") as ledger:
        governed = GovernedModel(
            store, permit, ledger, Client(), "dev", sha256(b"test").hexdigest(), 1
        )
        observed = governed.observations(
            {
                "id": "task_1",
                "request": {"kind": "breakdown", "metric": "total"},
                "result": {
                    "status": "ok",
                    "evidence": [{"verified": True}],
                    "rows": [{"key": ["secret"], "value": "3", "private": "leak"}],
                },
            }
        )
        governed.complete(
            ModelInput(
                "Allowed",
                None,
                (
                    {
                        "metrics": [
                            {
                                "id": "total",
                                "label": "Total",
                                "dimensions": ["activity.channel", "activity.member"],
                            }
                        ]
                    },
                    observed,
                ),
            ),
            (),
        )
    assert "activity.channel" in received[0] and '"value":"3"' in received[0]
    assert all(
        text not in received[0] for text in ("activity.member", "secret", "leak")
    )
