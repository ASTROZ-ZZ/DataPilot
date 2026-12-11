import json
from datetime import date

import httpx
import pytest

from datapilot.application import DEMO_SOURCES
from datapilot.engine import DuckDBEngine
from datapilot.knowledge import project_retriever
from datapilot.llm.adapter import ModelSettings
from datapilot.llm.models import ModelError, ScriptedModel, ToolCall
from datapilot.llm.p5_budget import P5Ledger
from datapilot.p5_evaluation import adapter, evaluate_trial, load_inputs, score


def test_p5_ledger_persists_wire_usage_and_skips_completed_trial(tmp_path):
    path = tmp_path / "budget.sqlite"

    def server(request):
        wire = json.loads(request.content)
        assert wire["thinking"] == {"type": "disabled"}
        return httpx.Response(401)

    settings = ModelSettings.from_env(
        {"DEEPSEEK_API_KEY": "local-fixture"}, provider="deepseek"
    )
    with P5Ledger(path) as ledger:
        assert ledger.begin("pilot", "one", 1) is None
        model = adapter(settings, ledger, httpx.MockTransport(server))
        try:
            with pytest.raises(ModelError):
                model.smoke()
        finally:
            model.close()
        assert ledger.usage()["attempts"] == ledger.usage()["uncertain"] == 1
        ledger.complete({"status": "provider_error"})
    with P5Ledger(path) as restored:
        assert restored.begin("pilot", "one", 1) == {"status": "provider_error"}
        with pytest.raises(ModelError):
            restored.require_capacity("formal", 1)


def test_p5_formal_partition_is_separate_and_complete():
    cases, gold, files = load_inputs("formal")
    assert len(cases) == len(gold) == 60
    assert sum(answer["status"] == "answer" for answer in gold.values()) == 48
    assert sum(answer["knowledge_related"] for answer in gold.values()) == 16
    pilot, _, _ = load_inputs("pilot")
    assert {item["question"] for item in pilot}.isdisjoint(
        item["question"] for item in cases
    )
    assert all(len(digest) == 64 for digest in files.values())


def test_real_semantic_and_sql_paths_match_independent_gold(tmp_path):
    from datapilot.p5_evaluation import FIXTURES

    cases, answers, _ = load_inputs("pilot")
    case = cases[0]
    source = DEMO_SOURCES[case["source"]].load(FIXTURES, tmp_path / "retail.duckdb")
    plan = dict(
        metric="avg_paid_per_customer",
        start="2025-03-01",
        end="2025-04-01",
        dimension=None,
        kind="total",
        compare=None,
    )
    sql = (
        "SELECT 'total' AS label, SUM(paid_amount_cents) / "
        "(100.0 * COUNT(DISTINCT customer_id)) AS value FROM orders "
        "WHERE status IN ('paid','refunded') AND order_date >= DATE '2025-03-01' AND order_date < DATE '2025-04-01'"
    )
    with DuckDBEngine([source]) as engine, project_retriever() as retriever:
        for variant in ("full", "without_rag", "direct", "without_semantic"):
            args = plan if variant in {"full", "without_rag"} else {**plan, "sql": sql}
            result = score(
                evaluate_trial(
                    engine,
                    ScriptedModel([ToolCall("analyze", json.dumps(args))]),
                    case,
                    variant,
                    retriever,
                    limit=1,
                ),
                answers[case["id"]],
            )
            assert result["matched"] and result["evidence_valid"]
            assert bool(result["citations"]) == (
                variant in {"full", "without_semantic"}
            )
            if variant == "full":
                assert all(
                    item["correct"] == item["gate_pass"] for item in result["shadow"]
                )
        denied = evaluate_trial(
            engine,
            ScriptedModel(
                [
                    ToolCall(
                        "analyze", json.dumps({**plan, "sql": "SELECT * FROM orders"})
                    )
                ]
            ),
            case,
            "direct",
            retriever,
            limit=1,
        )
        assert (
            denied["status"] == "deny" and not denied["evidence_valid"]
            if "evidence_valid" in denied
            else denied["status"] == "deny"
        )
        assert denied["evidence"][0]["error"] == "permission_denied"


def test_ledger_counts_actual_usage_and_blocks_a_second_pilot_attempt(tmp_path):
    from datapilot.engine.models import SourceSchema
    from datapilot.llm.p5_planner import decide
    from datapilot.semantic.registry import load_registry

    path = tmp_path / "ledger.sqlite"
    settings = ModelSettings.from_env(
        {"DEEPSEEK_API_KEY": "local-fixture"}, provider="deepseek"
    )
    received = []

    def server(request):
        received.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "offline",
                "choices": [
                    {
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "tool_calls": [
                                {
                                    "id": "local-tool",
                                    "type": "function",
                                    "function": {
                                        "name": "decline",
                                        "arguments": '{"status":"clarify"}',
                                    },
                                }
                            ],
                        },
                    }
                ],
                "usage": {
                    "prompt_tokens": 400,
                    "completion_tokens": 8,
                    "total_tokens": 408,
                    "prompt_cache_hit_tokens": 100,
                },
            },
        )

    with P5Ledger(path) as ledger:
        ledger.begin("pilot", "single", 1)
        model = adapter(settings, ledger, httpx.MockTransport(server))
        registry = load_registry("retail_gold")
        schema = SourceSchema("retail_gold", "local", ())
        try:
            assert (
                decide(
                    model,
                    "该看什么指标？",
                    date(2025, 5, 15),
                    registry,
                    schema,
                    raw=False,
                ).status
                == "clarify"
            )
            with pytest.raises(ModelError):
                decide(
                    model,
                    "该看什么指标？",
                    date(2025, 5, 15),
                    registry,
                    schema,
                    raw=False,
                )
        finally:
            model.close()
        assert ledger.usage()["attempts"] == len(received) == 1
        assert ledger.usage()["input"] == 400 and ledger.usage()["output"] == 8
        assert str(ledger.usage()["cost"]) == "0.0001002"
