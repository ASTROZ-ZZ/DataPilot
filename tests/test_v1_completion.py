import json
import sys
from datetime import date
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_expansion_protocol import function, response
from test_studio_completion import plan
from test_studio_fact_strategy import fact_report
from test_studio_operators import workspace  # noqa: F401
from test_studio_workflow import analysis

from datapilot.llm.adapter import ModelSettings
from datapilot.llm.models import ScriptedModel
from datapilot.studio.completion import CompletionBudget, explicit_metrics
from datapilot.studio.egress import (
    ExpansionLedger,
    GovernedModel,
    Permit,
    expansion_adapter,
    signature,
)
from datapilot.studio.metrics import save_metric
from datapilot.studio.specs import MetricSpec, StudioError
from datapilot.studio.store import StudioStore
from datapilot.studio.workflow import AnalysisInput, run_analysis

F2_TRACE = json.loads(
    (Path(__file__).resolve().parents[1] / "benchmarks/v1/f2-trace.json").read_text()
)


def test_registered_requirements_are_not_inferred_from_gold():
    catalog = {
        "buyers": {"label": "购买用户"},
        "conversion": {"label": "购买转化率"},
        "charge": {"label": "记录收费"},
        "avg_charge": {"label": "平均记录收费"},
    }
    assert explicit_metrics("比较购买用户与购买转化率", catalog) == {
        "buyers",
        "conversion",
    }
    assert explicit_metrics("购买用户下降怎么排查", catalog) == {"buyers"}
    assert explicit_metrics("平均记录收费是多少", catalog) == {"avg_charge"}
    assert explicit_metrics("想知道生意怎样", catalog) == set()


def test_unauthorized_required_metric_fails_closed_before_sql(request):
    fixture = request.getfixturevalue("workspace")
    store, _ = fixture
    req = analysis(fixture).model_copy(update={"required_metrics": ("active",)})
    with pytest.raises(StudioError) as denied:
        run_analysis(
            store,
            req,
            ScriptedModel([plan()]),
            allowed_metrics={"total"},
            completion_budget=CompletionBudget(5),
        )
    assert denied.value.code == "permission_denied"

    # Partial execution when model stops after baseline never publishes as complete
    partial = run_analysis(
        store, req, ScriptedModel([plan()]), completion_budget=CompletionBudget(5)
    )
    assert partial["report_status"] == "partial" and not partial["strategy"]
    executed_metrics = {t["request"]["metric"] for t in partial["tasks"]}
    assert {"total", "active"} <= executed_metrics


def test_unreliable_or_ambiguous_metrics_request_clarification(request):
    fixture = request.getfixturevalue("workspace")
    store, snapshot = fixture
    # 1. Explicitly asking for an absent business metric concept -> clarification, 0 SQL
    absent_req = analysis(fixture).model_copy(
        update={"question": "比较三月总体与净利润变化"}
    )
    absent_res = run_analysis(
        store,
        absent_req,
        ScriptedModel([plan()]),
        completion_budget=CompletionBudget(5),
    )
    assert (
        absent_res["stop_reason"] == "clarification"
        and absent_res["query_calls"] == 0
        and absent_res["model_calls"] == 0
    )

    # 2. Duplicate metric labels without disambiguating metric ID -> clarification, 0 SQL
    from datapilot.studio.metrics import metrics

    existing_label = metrics(store, "custom_events")["active"][1].label
    save_metric(
        store,
        "custom_events",
        MetricSpec.model_validate(
            {
                "id": "active_alt",
                "label": existing_label,
                "description": "Second definition with duplicate label",
                "fact": "activity",
                "time": "activity.day",
                "value": {"op": "count_rows"},
            }
        ),
    )
    dup_req = AnalysisInput(
        source="custom_events",
        snapshot=snapshot.id,
        question=f"分析 {existing_label} 变化",
        window={"start": "2025-02-01", "end": "2025-03-01"},
    )
    dup_res = run_analysis(
        store,
        dup_req,
        ScriptedModel([plan()]),
        completion_budget=CompletionBudget(5),
    )
    assert dup_res["stop_reason"] == "clarification" and dup_res["query_calls"] == 0


@pytest.mark.parametrize("trace_turn_idx,truncate", [(2, False), (4, False), (4, True)])
def test_replay_f2_trace_omitted_metric_shapes_complete_without_replan_loop(
    tmp_path, monkeypatch, trace_turn_idx, truncate
):
    """Replay both recorded F2 trace plan shapes (Turn 1 single-metric & Turn 2 dimensional-only) offline."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from studio_acceptance import MARCH, SCENARIOS, cart

    ws = tmp_path / "storefront_ws"
    store = StudioStore(ws)
    spec, definitions, _ = cart(store, tmp_path)
    snapshot = store.publish(spec)
    for item in definitions:
        save_metric(store, spec.source_id, MetricSpec.model_validate(item))
    recorded_plan_structure = F2_TRACE[trace_turn_idx]["calls"][0]["structure"]
    question = F2_TRACE[0]["question"]

    permit = Permit(
        source="custom_storefront",
        snapshot=snapshot.id,
        revision=snapshot.revision,
        signature=signature(store, snapshot),
        expires_on=date.today(),
        questions=(question,),
        metrics=SCENARIOS["cart"]["keys"],
        fields=SCENARIOS["cart"]["fields"],
        group_values=SCENARIOS["cart"]["groups"],
        tool_results=True,
    )
    monkeypatch.setattr("datapilot.studio.egress.permit_for", lambda *_: permit)

    wire_sizes: list[int] = []
    report_calls: list[int] = []

    def wire(req: httpx.Request) -> httpx.Response:
        wire_sizes.append(len(req.content))
        assert len(req.content) <= 6144
        body = json.loads(req.content)
        tool_name = body["tool_choice"]["function"]["name"]
        if tool_name == "plan":
            return response(
                [
                    function(
                        "plan",
                        "call_plan_1",
                        json.dumps(recorded_plan_structure, ensure_ascii=False),
                    )
                ]
            )
        if tool_name == "analyze":
            # Inspect observations supplied to Turn 2
            msg_blob = json.dumps(body["messages"], ensure_ascii=False)
            assert "payers" in msg_blob and "purchase_rate" in msg_blob
            user_obs = json.loads(body["messages"][1]["content"])["observations"]
            tool_obs = [
                json.loads(m["content"])
                for m in body["messages"]
                if m["role"] == "tool"
            ]
            all_obs = [*user_obs, *tool_obs]
            fact_ids = [o["fact_id"] for o in all_obs if "fact_id" in o]
            assert len(fact_ids) == 2
            if trace_turn_idx == 2:
                return response(
                    [
                        function(
                            "analyze",
                            "call_seg_1",
                            json.dumps(
                                {
                                    "kind": "dimension_compare",
                                    "metric": "payers",
                                    "dimensions": ["routes.channel"],
                                    "comparison": "mom",
                                    "reason": "购买用户与转化率均下滑，按渠道定位",
                                    "basis": [fact_ids[0]],
                                },
                                ensure_ascii=False,
                            ),
                        )
                    ]
                )
            # For trace_turn_idx == 4, pinned equality-filter dimensions & subsumed breakdown collapse to the 2 segment comparisons
            declared = [
                function(
                    "analyze",
                    "call_seg_b",
                    json.dumps(
                        {
                            "kind": "dimension_compare",
                            "metric": "payers",
                            "dimensions": ["routes.channel"],
                            "comparison": "mom",
                            "reason": "按渠道核查购买用户",
                            "basis": [fact_ids[0]],
                        }
                    ),
                ),
                function(
                    "analyze",
                    "call_seg_c",
                    json.dumps(
                        {
                            "kind": "dimension_compare",
                            "metric": "purchase_rate",
                            "dimensions": ["routes.channel"],
                            "comparison": "mom",
                            "reason": "按渠道核查转化率",
                            "basis": [fact_ids[1]],
                        }
                    ),
                ),
            ]
            return response(declared)

        assert tool_name == "submit_strategy"
        if truncate and not report_calls:
            report_calls.append(len(req.content))
            payload = response(
                [function("submit_strategy", "call_cut", '{"issue":')]
            ).json()
            payload["choices"][0]["finish_reason"] = "length"
            return httpx.Response(200, json=payload)
        report_calls.append(len(req.content))
        schema = body["tools"][0]["function"]["parameters"]
        enum_ids = schema["$defs"]["Issue"]["properties"]["basis"]["items"]["enum"]
        draft = json.loads(fact_report(None, ids=tuple(enum_ids[:4])).arguments)
        if len(enum_ids) > 4:
            draft["judgment"]["basis"] = enum_ids[2:6]
        draft["actions"][0]["monitoring"] = "purchase_rate"
        return response(
            [
                function(
                    "submit_strategy",
                    "call_report_1",
                    json.dumps(draft, ensure_ascii=False),
                )
            ]
        )

    settings = ModelSettings(
        model="deepseek-flash",
        base_url="https://api.deepseek.com",
        api_key="offline-placeholder",
        provider="deepseek",
    )
    req = AnalysisInput(
        source="custom_storefront",
        snapshot=snapshot.id,
        question=question,
        window=MARCH,
        required_metrics=("payers", "purchase_rate"),
    )
    with ExpansionLedger(tmp_path / "offline.sqlite") as ledger:
        client = expansion_adapter(settings, ledger, httpx.MockTransport(wire))
        run_key = uuid4().hex
        try:
            governed = GovernedModel(store, permit, ledger, client, "dev", run_key, 5)
            result = run_analysis(
                store,
                req,
                governed,
                run_id=run_key,
                allowed_metrics=set(permit.metrics),
                allowed_fields=set(permit.fields),
                model_view=governed.observations,
                completion_budget=CompletionBudget(5),
                fact_references=True,
            )
        finally:
            client.close()

    assert result["report_status"] == "complete", result
    assert result["model_calls"] == (4 if truncate else 3)
    assert all(size <= 6144 for size in wire_sizes)
    fact_metrics = {f["metric"] for f in result["facts"]}
    assert {"payers", "purchase_rate"} <= fact_metrics
    md = result["strategy"]["markdown"]
    assert "3 → 1" in md and "75% → 25%" in md
