from types import SimpleNamespace

import pytest

from datapilot.studio.egress import _reportable_tool
from datapilot.studio.workflow import _PLAN, _TASK


@pytest.mark.parametrize("tool", [_PLAN, _TASK])
def test_trend_requires_potentially_disclosable_period_keys(tool):
    def kinds(t):
        schema = t.parameters
        return next(
            node["properties"]["kind"]["enum"]
            for node in (schema, *schema.get("$defs", {}).values())
            if "kind" in node.get("properties", {})
        )

    reduced = _reportable_tool(tool, SimpleNamespace(group_values=("web", "total")))
    assert set(kinds(reduced)) == set(kinds(tool)) - {"trend"}
    assert "trend" in kinds(tool)
    assert _reportable_tool(tool, SimpleNamespace(group_values=("2025-03-01",))) is tool


def test_conditional_group_needs_overall_comparison():
    from datapilot.studio.completion import completion_check, missing_analyses

    requirement = dict(
        kind="dimension_compare",
        metric="ratio",
        when="decline",
        comparison="yoy",
        dimensions=["region.name"],
    )
    overall = requirement | dict(kind="compare", when="always", dimensions=[])
    scope = dict(window={}, source="demo", snapshot="abc", metric_version=1)
    result = scope | dict(
        status="ok",
        evidence=[{"role": "baseline"}, {"role": "target"}],
        comparison_window={},
        rows=[dict(value="1", baseline="2", change="-1")],
    )
    segment = dict(id="segment", request=scope | requirement, result=result)
    other = dict(
        id="other", request=scope | overall | dict(comparison="mom"), result=result
    )
    tasks = [segment, other]
    goal = {"follow_up": True}
    state = completion_check([requirement], tasks, goal)
    assert not state["ready"]
    assert missing_analyses([requirement], tasks, state["missing"]) == [overall]
    tasks.append(dict(id="base", request=scope | overall, result=result))
    state = completion_check([requirement], tasks, goal)
    assert state["ready"] and set(state["task_ids"]) == {"base", "segment"}


def test_only_truncated_report_can_use_reserved_repair(tmp_path):
    import httpx
    from test_expansion_protocol import function, response

    from datapilot.llm.adapter import ModelSettings
    from datapilot.llm.models import ModelError, ModelInput
    from datapilot.studio.egress import STAGE, ExpansionLedger, expansion_adapter
    from datapilot.studio.facts import ReportFieldError
    from datapilot.studio.workflow import _COMPLETE

    def wire(request):
        tool = json.loads(request.content)["tools"][0]["function"]["name"]
        payload = response([function(tool, args='{"issue":')]).json()
        payload["choices"][0]["finish_reason"] = "length"
        return httpx.Response(200, json=payload)

    import json

    with ExpansionLedger(tmp_path / "offline.sqlite") as ledger:
        settings = ModelSettings.from_env(
            {"DEEPSEEK_API_KEY": "offline"}, provider="deepseek"
        )
        client = expansion_adapter(settings, ledger, httpx.MockTransport(wire))
        try:
            for tool, error in [(_COMPLETE, ReportFieldError), (_PLAN, ModelError)]:
                ledger.begin(STAGE, "dev:" + tool.name, 1)
                with pytest.raises(error) as failure:
                    client.complete(ModelInput("offline", None, ()), (tool,))
                if tool is _COMPLETE:
                    assert failure.value.code == "report_truncated"
                    assert failure.value.field == "submit_strategy.arguments"
            assert ledger.usage()["attempts"] == 2
        finally:
            client.close()
