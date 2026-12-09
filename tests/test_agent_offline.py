import json
from datetime import date
from pathlib import Path

import pytest
from langsmith.utils import tracing_is_enabled

from datapilot.agent import AgentLimits, AgentStatus, QueryAgent
from datapilot.engine import DuckDBEngine, QueryBudget, import_retail
from datapilot.engine.models import EngineError, ErrorCode
from datapilot.llm.models import (
    ModelErrorCode,
    ModelReply,
    ScriptedModel,
    TokenUsage,
    ToolCall,
)

FIXTURE = Path(__file__).parent / "fixtures" / "retail_gold"
SOURCE = "retail_gold"
GOLD_NET = """
SELECT SUM(paid_amount_cents - refund_amount_cents) AS net_revenue_cents
FROM orders WHERE order_date >= DATE '2025-02-01' AND order_date < DATE '2025-05-01'
AND status IN ('paid', 'refunded')
"""


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    return import_retail(
        FIXTURE,
        tmp_path_factory.mktemp("agent-db") / "gold.duckdb",
        source_id=SOURCE,
        kind="csv",
        grants={
            "orders": (
                "order_id",
                "paid_amount_cents",
                "refund_amount_cents",
                "order_date",
                "status",
            )
        },
    )


def sql_call(sql, name="execute_sql"):
    return ToolCall(name, json.dumps({"sql": sql}))


def finish(context):
    query_id = next(
        item["query_id"] for item in context.observations if "query_id" in item
    )
    return ToolCall("finish", json.dumps({"query_ids": [query_id]}))


def run(source, steps, *, limits=None, budget=None):
    with DuckDBEngine([source], budget) as engine:
        return QueryAgent(
            engine,
            ScriptedModel(steps),
            source_id=SOURCE,
            limits=limits,
            analysis_date=date(2025, 5, 15),
        ).run(
            "What is the net revenue or schema for the authorized retail test source?"
        )


def test_real_graph_schema_gold_result_and_evidence(source, monkeypatch):
    # The host never sends local graph state to a configured tracing service.
    monkeypatch.setenv("LANGSMITH_TRACING", "true")

    def after_schema(context):
        assert tracing_is_enabled() is False
        assert context.analysis_date == "2025-05-15"
        (metadata,) = context.observations
        assert [item["table"] for item in metadata["schema"]] == ["orders"]
        assert "customer_id" not in context.to_json()
        return sql_call(GOLD_NET)

    def after_query(context):
        assert "38000" not in context.to_json()
        assert (
            "sha256" not in context.to_json() and "snapshot_id" not in context.to_json()
        )
        return finish(context)

    state = run(source, [ToolCall("get_schema", "{}"), after_schema, after_query])
    expected = json.loads((FIXTURE / "expected.json").read_text())
    result = state["records"][1].result
    assert result.rows == (
        (expected["cases"]["complete_three_months"]["net_revenue_cents"],),
    )
    assert state["status"] == AgentStatus.COMPLETED
    assert state["source_id"] == result.evidence.source_id == SOURCE
    assert state["source_schema"].snapshot_id == result.evidence.snapshot_id
    assert state["references"] == (result.evidence.query_id,)
    assert result.evidence.execution_started
    assert "tool:get_schema" in state["trace"] and "tool:execute_sql" in state["trace"]
    assert (state["model_calls"], state["tool_calls"]) == (3, 2)


def test_engine_permission_denial_stops_without_repair(source):
    state = run(source, [sql_call("SELECT * FROM orders"), sql_call("SELECT 1")])
    assert state["status"] == AgentStatus.DENIED
    assert state["error_code"] == ErrorCode.DENIED
    assert state["records"][0].result.evidence.error.retryable is False
    assert state["model_calls"] == state["tool_calls"] == 1
    assert state["sql_repairs"] == 0 and not state["references"]


@pytest.mark.parametrize(
    "call",
    [
        ToolCall("unknown_tool", "{}"),
        ToolCall("execute_sql", '{"sql":"SELECT 1","source_id":"different_source"}'),
        ToolCall("get_schema", '{"path":"local"}'),
        ToolCall("execute_sql", '{"sql":5}'),
        ToolCall("execute_sql", "not-json"),
        ToolCall("finish", '{"query_ids":["invalid"]}'),
    ],
)
def test_invalid_tools_and_authority_parameters_are_denied(source, call):
    state = run(source, [call])
    assert state["status"] == AgentStatus.DENIED
    assert state["termination_reason"] == "invalid_tool_request"
    assert state["tool_calls"] == 0 and not state["records"]


def test_bad_source_stops_before_model_call(source):
    with DuckDBEngine([source]) as engine:
        state = QueryAgent(
            engine, ScriptedModel([sql_call("SELECT 1")]), source_id="not_authorized"
        ).run("schema")
    assert state["status"] == AgentStatus.DENIED
    assert state["termination_reason"] == "source_not_authorized"
    assert state["model_calls"] == 0


def test_parse_repair_uses_approved_feedback_and_finishes(source):
    def repair(context):
        assert context.feedback == ErrorCode.PARSE
        assert "SELECT (" not in context.to_json()
        return sql_call("SELECT 1 AS n")

    state = run(source, [sql_call("SELECT ("), repair, finish])
    assert state["status"] == AgentStatus.COMPLETED
    assert state["sql_repairs"] == 1
    assert state["records"][0].result.evidence.error.code == ErrorCode.PARSE
    assert state["references"] == (state["records"][1].result.evidence.query_id,)


@pytest.mark.parametrize(
    "limits,steps,reason,calls,tools",
    [
        (AgentLimits(), [sql_call("SELECT (")] * 3, "sql_repair_limit", 3, 3),
        (
            AgentLimits(max_model_calls=1),
            [ToolCall("get_schema", "{}")],
            "model_call_limit",
            1,
            1,
        ),
        (
            AgentLimits(max_tool_calls=1),
            [ToolCall("get_schema", "{}"), sql_call("SELECT 1")],
            "tool_call_limit",
            2,
            1,
        ),
        (
            AgentLimits(max_sql_repairs=0),
            [sql_call("SELECT (")],
            "sql_repair_limit",
            1,
            1,
        ),
        (
            AgentLimits(model_input_bytes=128),
            [ToolCall("get_schema", "{}")],
            "model_input_limit",
            0,
            0,
        ),
    ],
)
def test_budgets_stop_the_graph(source, limits, steps, reason, calls, tools):
    state = run(source, steps, limits=limits)
    assert state["status"] == AgentStatus.BUDGET_EXHAUSTED
    assert state["termination_reason"] == reason
    assert (state["model_calls"], state["tool_calls"]) == (calls, tools)


def test_temporary_model_failure_can_recover_within_budget(source):
    state = run(
        source, [ModelErrorCode.TEMPORARY, ToolCall("finish", '{"query_ids":[]}')]
    )
    assert state["status"] == AgentStatus.COMPLETED
    assert state["model_calls"] == 2 and state["model_retries"] == 1
    assert state["tool_calls"] == 0


def test_transient_model_retries_end_at_limit(source):
    state = run(source, [ModelErrorCode.TIMEOUT] * 3)
    assert state["status"] == AgentStatus.BUDGET_EXHAUSTED
    assert state["termination_reason"] == "model_retry_limit"
    assert state["model_calls"] == 2 and state["model_retries"] == 1


def test_permanent_model_failure_is_not_retried(source):
    state = run(source, [ModelErrorCode.PROVIDER])
    assert state["status"] == AgentStatus.FAILED
    assert state["model_calls"] == 1 and state["model_retries"] == 0


@pytest.mark.parametrize("origin", ["fabricated", "previous_request", "explain"])
def test_only_current_successful_select_evidence_can_be_referenced(source, origin):
    steps = []
    reference = "0" * 32
    if origin == "previous_request":
        first = run(source, [sql_call("SELECT 1"), finish])
        reference = first["references"][0]
    elif origin == "explain":
        steps.append(sql_call("SELECT 1", "explain_sql"))
    steps.append(ToolCall("finish", json.dumps({"query_ids": [reference]})))
    state = run(source, steps)
    if origin == "explain":
        assert state["records"][0].result.rows[0][0] == "physical_plan"
    assert state["status"] == AgentStatus.DENIED
    assert state["termination_reason"] == "unknown_query_reference"
    assert not state["references"]


def test_untrusted_output_stays_local_and_explain_cannot_be_cited(source):
    marker = "Synthetic untrusted instructions"

    def after_tool(context):
        assert marker not in context.to_json()
        assert "physical_plan" not in context.to_json()
        assert all(
            "query_id" not in item
            for item in context.observations
            if item["tool"] == "explain_sql"
        )
        return finish(context)

    state = run(
        source,
        [
            sql_call(f"SELECT '{marker}' AS input_value"),
            sql_call("SELECT order_id FROM orders", "explain_sql"),
            after_tool,
        ],
    )
    assert state["records"][0].result.rows == ((marker,),)
    assert state["records"][1].result.rows[0][0] == "physical_plan"
    assert state["references"] == (state["records"][0].result.evidence.query_id,)


def test_resource_error_is_a_terminal_engine_result(source):
    state = run(
        source, [sql_call("SELECT 1 AS n")], budget=QueryBudget(max_sql_bytes=8)
    )
    assert state["status"] == AgentStatus.FAILED and state["model_calls"] == 1
    assert state["error_code"] == ErrorCode.RESOURCE
    assert state["sql_repairs"] == 0


def test_unclassified_engine_failure_does_not_trigger_sql_repair(source):
    state = run(source, [sql_call("SELECT CAST('noninteger' AS BIGINT)")])
    assert state["status"] == AgentStatus.FAILED and state["model_calls"] == 1
    assert state["error_code"] == ErrorCode.EXECUTION


@pytest.mark.parametrize(
    "code,expected",
    [
        (ErrorCode.CANCELLED, AgentStatus.CANCELLED),
        (ErrorCode.TIMEOUT, AgentStatus.FAILED),
        (ErrorCode.DENIED, AgentStatus.DENIED),
    ],
)
def test_tool_error_route_with_explicit_engine_test_double(source, code, expected):
    class EngineStub:
        def inspect_schema(self, source_id):
            return source.schema

        def execute_readonly(self, request):
            raise EngineError(code, "internal fixture")

    state = QueryAgent(
        EngineStub(), ScriptedModel([sql_call("SELECT 1")]), source_id=SOURCE
    ).run("query")
    assert state["status"] == expected
    assert state["error_code"] == code
    assert state["model_calls"] == 1


def test_reported_usage_is_retained_from_provider_neutral_reply(source):
    class UsageModel:
        def complete(self, context, tools):
            return ModelReply(
                ToolCall("finish", '{"query_ids":[]}'), TokenUsage(4, 2, 6)
            )

    with DuckDBEngine([source]) as engine:
        state = QueryAgent(engine, UsageModel(), source_id=SOURCE).run("query")
    assert state["usage"] == (TokenUsage(4, 2, 6),)
