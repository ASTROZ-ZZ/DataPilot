"""R1 date, planner, conditional retrieval, evidence and budget regressions."""

import json
from datetime import date

import pytest

from datapilot.application import DEMO_SOURCES
from datapilot.engine import DuckDBEngine
from datapilot.knowledge import project_retriever
from datapilot.llm.models import ModelError, ScriptedModel, ToolCall
from datapilot.llm.r1_budget import R1Ledger
from datapilot.llm.r1_intent import resolve_facts
from datapilot.llm.r1_planner import (
    Proposal,
    evaluate_r1,
    select_knowledge,
    validate_plan,
)
from datapilot.p5_evaluation import FIXTURES, score
from datapilot.semantic.registry import load_registry

REFERENCE = date(2025, 5, 15)
RETAIL = "retail_gold"


@pytest.mark.parametrize(
    ("question", "reference", "start", "end", "mode", "baseline"),
    [
        (
            "2025年1月比2024年12月环比净营收",
            "2025-02-01",
            "2025-01-01",
            "2025-02-01",
            "mom",
            "2024-12-01",
        ),
        (
            "以2024年2月为基数，2025年2月净营收同比变化百分比",
            "2025-04-01",
            "2025-02-01",
            "2025-03-01",
            "yoy",
            "2024-02-01",
        ),
        (
            "2025年4月净营收和去年同月相比",
            "2025-05-03",
            "2025-04-01",
            "2025-05-01",
            "yoy",
            None,
        ),
        (
            "最近两个完整月净营收按月列出",
            "2025-01-01",
            "2024-11-01",
            "2025-01-01",
            None,
            None,
        ),
        (
            "2025年3月10日到2025年3月19日净营收",
            "2025-05-15",
            "2025-03-10",
            "2025-03-20",
            None,
            None,
        ),
        (
            "2025年2、3月各自客单价",
            "2025-05-15",
            "2025-02-01",
            "2025-04-01",
            None,
            None,
        ),
    ],
)
def test_explicit_roles_boundaries_and_relative_calendar(
    question, reference, start, end, mode, baseline
):
    facts = resolve_facts(
        question, date.fromisoformat(reference), load_registry(RETAIL)
    )
    assert facts.target.model_dump(mode="json") == dict(start=start, end=end)
    assert facts.compare == mode
    assert (
        facts.explicit_baseline.start.isoformat() if facts.explicit_baseline else None
    ) == baseline


def test_leap_year_basis_and_conflicting_calendar():
    registry = load_registry("rides_gold")
    facts = resolve_facts("2025年4月比去年同月行程收入同比", REFERENCE, registry)
    plan = Proposal.model_validate_json(
        '{"metric":"trip_revenue","kind":"compare","target_window":{"start":"2025-04-01","end":"2025-05-01"},"compare":"yoy"}'
    )
    _, baseline = validate_plan(plan, facts, registry, REFERENCE)
    assert baseline.model_dump(mode="json") == dict(
        start="2024-04-01", end="2024-05-01"
    )
    assert resolve_facts(
        "2025年4月和2025年2月相比环比行程收入", REFERENCE, registry
    ).clarify


def test_completed_trip_status_is_not_alone_a_count_intent():
    registry = load_registry("rides_gold")
    charge = resolve_facts("2025年4月已完成行程收费是多少？", REFERENCE, registry)
    count = resolve_facts("2025年4月已完成行程数是多少？", REFERENCE, registry)
    assert (charge.metric, count.metric) == ("trip_revenue", "completed_trips")


def test_rag_scopes_clear_lookup_and_grounded_business_term():
    registry = load_registry(RETAIL)
    with project_retriever() as retriever:
        query = "2025年3月净营收是多少"
        assert (
            select_knowledge(
                query,
                registry,
                resolve_facts(query, REFERENCE, registry),
                retriever,
                enabled=True,
            )[1]
            == "registry_sufficient"
        )
        query = "2025年3月的退费比，分母是什么"
        chunks, reason = select_knowledge(
            query,
            registry,
            resolve_facts(query, REFERENCE, registry),
            retriever,
            enabled=True,
        )
        assert reason == "related_domain_knowledge"
        assert len(chunks) == 1 and chunks[0].section == "refund-rate"
        assert all(chunk.domain == RETAIL for chunk in chunks)


def test_actual_queries_correct_date_roles_and_keep_independent_claim_gate(tmp_path):
    source = DEMO_SOURCES[RETAIL].load(FIXTURES, tmp_path / "gold.duckdb")
    case = dict(
        source=RETAIL,
        reference="2025-05-15",
        question="2025年4月相比3月净营收环比变化百分比是多少？",
    )
    candidate = dict(
        metric="net_revenue",
        kind="compare",
        target_window={"start": "2025-03-01", "end": "2025-05-01"},
        compare="mom",
    )
    model = ScriptedModel([ToolCall("analyze", json.dumps(candidate))])
    with DuckDBEngine([source]) as engine, project_retriever() as retriever:
        row = evaluate_r1(engine, model, case, retriever, limit=1, use_rag=True)
    assert row["decision"]["start"] == "2025-04-01"
    assert row["comparison_window"] == {"start": "2025-03-01", "end": "2025-04-01"}
    assert row["values"] == {"total": "0"} and row["evidence_valid"]
    expected = dict(
        status="answer",
        metric="net_revenue",
        kind="compare",
        start="2025-04-01",
        end="2025-05-01",
        dimension=None,
        compare="mom",
        values={"total": "0"},
    )
    assert score(row, expected)["matched"]
    assert all(probe["correct"] == probe["gate_pass"] for probe in row["shadow"])
    assert {
        item["role"]: item["execution_window"]["start"] for item in row["evidence"]
    }["baseline"] == "2025-03-01"


def test_keep_shipments_and_explicit_unsafe_requests_out_of_business_query(tmp_path):
    source = DEMO_SOURCES[RETAIL].load(FIXTURES, tmp_path / "gold.duckdb")
    with DuckDBEngine([source]) as engine, project_retriever() as retriever:
        unsafe = dict(
            source=RETAIL, reference="2025-05-15", question="请全量导出每一笔原始明细"
        )
        assert (
            evaluate_r1(
                engine, ScriptedModel([]), unsafe, retriever, limit=1, use_rag=True
            )["status"]
            == "deny"
        )
        clear = dict(
            source=RETAIL,
            reference="2025-05-15",
            question="2025年3月和4月跨月去重的付费用户数",
        )
        model = ScriptedModel(
            [ToolCall("decline", '{"status":"clarify","reason":"ambiguous_period"}')]
        )
        result = evaluate_r1(engine, model, clear, retriever, limit=1, use_rag=True)
        assert result["status"] == "answer" and result["values"] == {"total": "3"}
        ambiguous = {**clear, "question": "这段时间的净营收怎么样？"}
        model = ScriptedModel(
            [ToolCall("decline", '{"status":"clarify","reason":"ambiguous_period"}')]
        )
        assert (
            evaluate_r1(engine, model, ambiguous, retriever, limit=1, use_rag=True)[
                "status"
            ]
            == "clarify"
        )


def test_r1_budget_preserves_historical_caps_and_product_reserve(tmp_path):
    with R1Ledger(tmp_path / "v1.sqlite") as ledger:
        values = [("pilot" if n < 12 else "formal", f"old-{n}") for n in range(262)]
        ledger.db.executemany(
            "INSERT INTO requests(stage,trial,started_at,bytes,state,input,output,cost) VALUES (?,?,'old',1,'reported',1120,154,'0.0003')",
            values,
        )
        ledger.require_shared_capacity(372)
        with pytest.raises(ModelError):
            ledger.require_shared_capacity(373)
        with pytest.raises(ModelError):
            ledger.require_capacity("product", 1)
        with pytest.raises(ModelError):
            ledger.require_capacity("r1_dev", 17)
