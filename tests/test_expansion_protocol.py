"""Wire-level failure-closed checks for the expansion-only single decision protocol."""

import json

import httpx
import pytest

from datapilot.llm.adapter import ModelSettings
from datapilot.llm.models import ModelError, ModelErrorCode, ModelInput, ToolDefinition
from datapilot.studio.egress import STAGE, ExpansionLedger, expansion_adapter

TOOL = ToolDefinition("choose_next", "One decision", {"type": "object"})


def function(
    name="choose_next", id_="call_valid", args='{"choice":"finish","finish":{}}'
):
    return {
        "id": id_,
        "type": "function",
        "function": {"name": name, "arguments": args},
    }


def response(calls):
    return httpx.Response(
        200,
        json={
            "id": "offline",
            "model": "deepseek-flash",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "tool_calls",
                    "message": {"role": "assistant", "tool_calls": calls},
                }
            ],
            "usage": {
                "prompt_tokens": 120,
                "completion_tokens": 40,
                "total_tokens": 160,
            },
        },
    )


def client(tmp_path, reply):
    ledger = ExpansionLedger(tmp_path / "budget.sqlite")
    ledger.begin(STAGE, "dev:one:1", 1)
    seen = []

    def transport(request):
        assert request.url == "https://api.deepseek.com/chat/completions"
        wire = json.loads(request.content)
        assert wire["tool_choice"] == {
            "type": "function",
            "function": {"name": "choose_next"},
        }
        assert [item["function"]["name"] for item in wire["tools"]] == ["choose_next"]
        assert wire["thinking"] == {"type": "disabled"}
        seen.append(wire)
        if isinstance(reply, BaseException):
            raise reply
        return response(reply)

    settings = ModelSettings(
        model="deepseek-flash",
        base_url="https://api.deepseek.com",
        api_key="offline-placeholder",
        provider="deepseek",
    )
    return (
        ledger,
        expansion_adapter(settings, ledger, httpx.MockTransport(transport)),
        seen,
    )


def test_one_tool_preserves_its_id_and_bills_the_actual_attempt(tmp_path):
    ledger, model, seen = client(tmp_path, [function()])
    with ledger:
        try:
            result = model.complete(
                ModelInput("Approved synthetic question", None), (TOOL,)
            )
            assert (
                result.call.call_id == "call_valid"
                and result.call.name == "choose_next"
            )
            assert len(seen) == ledger.attempts() == 1
        finally:
            model.close()


@pytest.mark.parametrize(
    "calls",
    [
        [function(id_="one"), function(id_="two")],
        [function(), function("forbidden_tool", id_="unauthorized")],
        [function(args="not-json")],
        [function(args="[1]")],
        [function(id_="")],
        [function(), function(id_="call_valid")],
        [function(id_=str(index)) for index in range(9)],
    ],
)
def test_no_member_of_an_invalid_response_is_returned_for_execution(tmp_path, calls):
    ledger, model, seen = client(tmp_path, calls)
    with ledger:
        try:
            with pytest.raises(ModelError) as failure:
                model.complete(ModelInput("Approved synthetic question", None), (TOOL,))
            assert failure.value.code == ModelErrorCode.RESPONSE
            assert len(seen) == ledger.attempts() == 1
            assert ledger.usage()["uncertain"] == 0
            assert ledger.trial_usage()["output_tokens"] == 40
        finally:
            model.close()


def test_timeout_stays_reserved_and_resume_never_repeats_unknown_attempt(tmp_path):
    ledger, model, seen = client(tmp_path, httpx.ReadTimeout("offline timeout"))
    with ledger:
        try:
            with pytest.raises(ModelError) as timeout:
                model.complete(ModelInput("Approved synthetic question", None), (TOOL,))
            assert timeout.value.code == ModelErrorCode.TIMEOUT
            assert len(seen) == ledger.attempts() == 1
            assert ledger.usage()["uncertain"] == 1
            with pytest.raises(ValueError, match="Interrupted"):
                ledger.begin(STAGE, "dev:one:1", 1)
            ledger.begin(STAGE, "dev:two:1", 1)
            with pytest.raises(ModelError, match=ModelErrorCode.BUDGET):
                model.complete(ModelInput("Approved synthetic question", None), (TOOL,))
            assert len(seen) == 1
        finally:
            model.close()
