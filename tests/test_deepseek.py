import json
from pathlib import Path

import httpx
import pytest
from openai import OpenAI

from datapilot.agent import AgentStatus, QueryAgent
from datapilot.agent.tools import TOOLS
from datapilot.engine.models import ErrorCode
from datapilot.llm.adapter import ModelSettings, OpenAICompatibleModel
from datapilot.llm.deepseek_verify import main as verify_main
from datapilot.llm.deepseek_verify import run_agent_cases, run_suite, usage_summary
from datapilot.llm.models import ModelError, ModelErrorCode, ModelInput, ToolCall

_FIXTURE = Path(__file__).parent / "fixtures" / "retail_gold"
_ENV = {
    "DATAPILOT_MODEL_PROVIDER": "deepseek",
    "DEEPSEEK_API_KEY": "local-transport-fixture",
}
_USAGE = {
    "prompt_tokens": 20,
    "completion_tokens": 8,
    "total_tokens": 28,
    "prompt_cache_hit_tokens": 4,
    "prompt_cache_miss_tokens": 16,
}


def adapter(handler, *, max_requests=None):
    client = OpenAI(
        api_key="mock-only",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    settings = ModelSettings.from_env(_ENV)
    return OpenAICompatibleModel(settings, client=client, max_requests=max_requests)


def reply(call_id=None, name="get_schema", arguments="{}", *, many=False):
    message = {"role": "assistant", "content": "OK" if call_id is None else None}
    if call_id is not None:
        message["tool_calls"] = [
            {
                "id": call_id,
                "type": "function",
                "function": {"name": name, "arguments": arguments},
            }
        ]
        if many:
            message["tool_calls"].append({**message["tool_calls"][0], "id": "second"})
    return httpx.Response(
        200,
        json={
            "id": "local-completion",
            "object": "chat.completion",
            "created": 1,
            "model": "deepseek-flash",
            "usage": _USAGE,
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop" if call_id is None else "tool_calls",
                    "message": message,
                }
            ],
        },
    )


@pytest.mark.parametrize("model", ["", "deepseek-v4-pro"])
def test_deepseek_uses_official_endpoint_and_provider_key(model):
    cfg = ModelSettings.from_env(
        {**_ENV, "DATAPILOT_MODEL": model, "OPENAI_API_KEY": "different-key"}
    )
    assert cfg.model == (model or "deepseek-flash")
    assert cfg.api_key == _ENV["DEEPSEEK_API_KEY"] and cfg.api_key not in repr(cfg)
    assert cfg.base_url == "https://api.deepseek.com"


@pytest.mark.parametrize(
    "override",
    [
        {"DATAPILOT_MODEL_BASE_URL": "https://nonofficial.invalid"},
        {"DATAPILOT_MODEL": "unknown"},
        {"DEEPSEEK_API_KEY": "", "OPENAI_API_KEY": "no-provider-fallback"},
    ],
)
def test_deepseek_profile_rejects_wrong_endpoint_model_or_key(override):
    with pytest.raises(ModelError) as error:
        ModelSettings.from_env({**_ENV, **override})
    assert error.value.code == ModelErrorCode.CONFIG


def test_smoke_contract_and_usage_cost():
    def handle(request):
        assert str(request.url) == "https://api.deepseek.com/chat/completions"
        assert request.headers["Authorization"] == "Bearer " + _ENV["DEEPSEEK_API_KEY"]
        body = json.loads(request.content)
        assert body["thinking"] == {"type": "disabled"} and body["max_tokens"] == 512
        assert "max_completion_tokens" not in body and "tools" not in body
        return reply()

    model = adapter(handle, max_requests=1)
    try:
        assert model.smoke()
        with pytest.raises(ModelError) as exhausted:
            model.smoke()
    finally:
        model.close()
    assert exhausted.value.code == ModelErrorCode.BUDGET
    summary = usage_summary(model, "deepseek-flash")
    assert summary["requests_attempted"] == 1 and summary["requests_with_usage"] == 1
    assert (
        summary["input_tokens_reported"] == 20
        and summary["output_tokens_reported"] == 8
    )
    assert summary["estimated_usd_for_reported_usage_at_peak"] == "0.000014424"


def test_sdk_multiturn_real_agent_duckdb_and_golden_evidence():
    attempts = []

    def handle(request):
        body = json.loads(request.content)
        messages = body["messages"]
        assert body["tool_choice"] == "required" and "parallel_tool_calls" not in body
        assert body["thinking"] == {"type": "disabled"}
        assert all(
            key not in request.content.decode()
            for key in ("worker_settings", "snapshot_id", "authorized_sql_sha256")
        )
        idx = len(attempts) + 1
        attempts.append(idx)
        if idx == 7:
            assert {tool["function"]["name"] for tool in body["tools"]} == {
                "analyze_metric"
            }
            return reply(f"call_{idx}", "analyze_metric")
        if idx in {1, 4}:
            assert [item["role"] for item in messages] == ["system", "user"]
            return reply(f"call_{idx}")
        assert [item["role"] for item in messages] == [
            "system",
            "user",
            "assistant",
            "tool",
        ]
        (assistant_call,) = messages[-2]["tool_calls"]
        assert assistant_call["id"] == messages[-1]["tool_call_id"] == f"call_{idx - 1}"
        projected = json.loads(messages[-1]["content"])["observations"]
        if idx in {2, 5}:
            assert "schema" in projected[-1]
            sql = messages[0]["content"].split("\n")[-1]
            return reply(f"call_{idx}", "execute_sql", json.dumps({"sql": sql}))
        aggregate = projected[-1]["aggregate"]
        assert set(aggregate) == {"query_id", "field", "value_cents"}
        return reply(f"call_{idx}", "answer", json.dumps(aggregate))

    model = adapter(handle, max_requests=7)
    try:
        cases = run_agent_cases(model, _FIXTURE)
    finally:
        model.close()
    assert attempts == list(range(1, 8))
    assert len(cases) == 3 and all(case["passed"] for case in cases)
    assert cases[0]["actual_cents"] == 38000 and cases[1]["actual_cents"] == 14000
    assert cases[2]["actual_cny"] == {"online": "230", "partner": "90", "store": "60"}


@pytest.mark.parametrize("failure", ["permission", "bad_json", "budget", "401", "402"])
def test_governed_agent_stops_before_any_followup(retail_engine, failure):
    def handle(_):
        if failure in {"401", "402"}:
            return httpx.Response(
                int(failure), json={"error": {"message": "synthetic rejected auth"}}
            )
        if failure == "budget":
            return reply("call_limit")
        if failure == "bad_json":
            return reply("call_invalid", "execute_sql", "{")
        return reply("call_refused", "execute_sql", '{"sql":"SELECT * FROM orders"}')

    model = adapter(handle, max_requests=1)
    try:
        state = QueryAgent(retail_engine, model, source_id="retail_gold").run(
            "合成零售验证"
        )
    finally:
        model.close()
    assert model.attempts == 1 and not state["references"]
    if failure == "budget":
        assert state["status"] == AgentStatus.BUDGET_EXHAUSTED
    elif failure in {"401", "402"}:
        assert model.http_errors == [int(failure)] and not model.usage
        assert state["error_code"] == ModelErrorCode.PROVIDER
    elif failure == "bad_json":
        assert state["status"] == AgentStatus.DENIED and not state["records"]
    else:
        evidence = state["records"][0].result.evidence
        assert state["status"] == AgentStatus.DENIED
        assert evidence.error.code == ErrorCode.DENIED and not evidence.error.retryable
        assert not evidence.execution_started


@pytest.mark.parametrize("call_id,many", [("", False), ("multi", True)])
def test_missing_id_and_parallel_calls_are_refused(call_id, many):
    model = adapter(lambda _: reply(call_id, many=many))
    try:
        with pytest.raises(ModelError) as error:
            model.complete(ModelInput("Synthetic", None), TOOLS)
    finally:
        model.close()
    assert error.value.code == ModelErrorCode.RESPONSE
    assert model.attempts == 1 and len(model.usage) == 1


def test_previous_tool_message_cannot_extend_model_input_budget():
    model = adapter(lambda _: pytest.fail("budget must be checked before network"))
    try:
        context = ModelInput(
            "Synthetic",
            None,
            last_tool_call=ToolCall("execute_sql", "x" * 300, "prior"),
            max_input_bytes=256,
        )
        with pytest.raises(ModelError) as error:
            model.complete(context, TOOLS)
    finally:
        model.close()
    assert error.value.code == ModelErrorCode.BUDGET and model.attempts == 0


def test_verification_cli_requires_explicit_paid_opt_in(monkeypatch, capsys):
    monkeypatch.setattr(
        "sys.argv",
        ["verify", "smoke", "--max-requests", "1", "--max-output-tokens", "32"],
    )
    with pytest.raises(SystemExit) as error:
        verify_main()
    assert error.value.code == 2
    assert "Explicit approval is required" in capsys.readouterr().err


def plan_selection(metric: str, start: str) -> dict:
    return {
        "metric": metric,
        "analysis_type": "total",
        "window_start": start,
        "window_end_exclusive": "2025-05-01",
        "dimension": None,
    }


_RETAIL_PLAN = plan_selection("net_revenue", "2025-02-01")
_RIDES_PLAN = plan_selection("trip_revenue", "2025-04-01")


def test_model_selected_plans_execute_for_both_sources():
    from datapilot.llm.deepseek_verify import run_decision_cases
    from datapilot.llm.models import ScriptedModel, ToolCall

    class SchemaCheckingModel(ScriptedModel):
        def complete(self, context, tools):
            if tools[0].name == "select_plan":
                assert set(tools[0].parameters["properties"]["metric"]["enum"]) == set(
                    context.business_scope
                )
            return super().complete(context, tools)

    model = SchemaCheckingModel(
        [
            ToolCall("select_plan", json.dumps(_RETAIL_PLAN)),
            ToolCall("analyze_metric", "{}"),
            ToolCall("select_plan", json.dumps(_RIDES_PLAN)),
            ToolCall("analyze_metric", "{}"),
        ]
    )
    results = run_decision_cases(model, Path("tests/fixtures"))
    assert [(row["actual"], row["passed"]) for row in results] == [
        ("380", True),
        ("80", True),
    ]
    assert all(row["query_ids"] for row in results)


def test_retest_exercises_real_adapter_and_both_verified_studies(tmp_path):
    audit = tmp_path / "b2.jsonl"
    selected = iter((_RETAIL_PLAN, _RIDES_PLAN))
    seen = []

    def handler(request):
        body = json.loads(request.content)
        assert len(request.content) <= 8192 and body["max_tokens"] == 512
        assert body["thinking"] == {"type": "disabled"}
        assert body["tool_choice"] == "required"
        function = body["tools"][0]["function"]
        name = function["name"]
        seen.append(name)
        if name == "select_plan":
            plan = next(selected)
            assert (
                plan["metric"] in function["parameters"]["properties"]["metric"]["enum"]
            )
            assert set(function["parameters"]["required"]) == set(plan)
            return reply("test-plan", name, json.dumps(plan))
        return reply("test-analysis", name)

    settings = ModelSettings.from_env(_ENV)
    transport = httpx.MockTransport(handler)
    assert run_suite(settings, audit, decisions_only=True, transport=transport)
    events = [json.loads(line) for line in audit.read_text().splitlines()]
    assert seen == ["select_plan", "analyze_metric"] * 2
    cases = [event for event in events if event["event"] == "decision_finished"]
    assert [(case["actual"], case["currency"]) for case in cases] == [
        ("380", "CNY"),
        ("80", "USD"),
    ]
    for case, plan in zip(cases, (_RETAIL_PLAN, _RIDES_PLAN), strict=True):
        assert case["plan"] == plan and case["claims_verified"]
        assert case["query_ids"] and all(
            item["status"] == "ok" and item["snapshot_id"] and item["sql_sha256"]
            for item in case["query_evidence"]
        )
    assert events[-1]["requests_attempted"] == 4
    with pytest.raises(FileExistsError):
        run_suite(settings, audit, decisions_only=True, transport=transport)
    assert len(seen) == 4


@pytest.mark.parametrize(
    ("override", "field", "kind"),
    [
        ({"metric": "unlisted-local-diagnostic"}, "metric", "unregistered_metric_id"),
        (
            {"window_end_exclusive": "2025-05-15"},
            "window_end_exclusive",
            "not_end_of_latest_complete_month",
        ),
        (
            {"dimension": "unlisted-local-diagnostic"},
            "dimension",
            "dimension_not_available_for_metric",
        ),
        ({"unlisted-local-diagnostic": "raw content"}, "arguments", "extra_forbidden"),
    ],
)
def test_retest_stops_with_sanitized_field_diagnostics(tmp_path, override, field, kind):
    audit = tmp_path / "b2.jsonl"
    request_count = 0

    def handler(request):
        nonlocal request_count
        request_count += 1
        return reply(
            "invalid-plan", "select_plan", json.dumps({**_RETAIL_PLAN, **override})
        )

    assert not run_suite(
        ModelSettings.from_env(_ENV),
        audit,
        decisions_only=True,
        transport=httpx.MockTransport(handler),
    )
    saved = audit.read_text()
    assert "unlisted-local-diagnostic" not in saved and "raw content" not in saved
    events = [json.loads(line) for line in saved.splitlines()]
    assert any(
        event.get("field") == field and event.get("error") == kind for event in events
    )
    assert events[-1]["requests_attempted"] == request_count == 1
