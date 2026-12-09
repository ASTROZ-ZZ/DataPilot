import json
import logging

import httpx
import pytest
from openai import OpenAI

from datapilot.agent.tools import TOOLS
from datapilot.llm.adapter import ModelSettings, OpenAICompatibleModel
from datapilot.llm.models import ModelError, ModelErrorCode, ModelInput, TokenUsage

_ENV = {
    "OPENAI_API_KEY": "offline-fixture-credential",
    "DATAPILOT_MODEL": "fixture-model",
    "DATAPILOT_MODEL_BASE_URL": "https://model.example.invalid/v1",
}


def _adapter(handler):
    settings = ModelSettings.from_env(_ENV)
    client = OpenAI(
        api_key="mock-transport-placeholder",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    return OpenAICompatibleModel(settings, client=client)


def _completion(calls):
    return {
        "id": "fixture-completion",
        "object": "chat.completion",
        "created": 1,
        "model": "fixture-model",
        "choices": [
            {
                "index": 0,
                "finish_reason": "tool_calls",
                "message": {"role": "assistant", "tool_calls": calls},
            }
        ],
        "usage": {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6},
    }


def test_settings_read_explicit_env_without_disclosing_key():
    settings = ModelSettings.from_env(
        {
            **_ENV,
            "DATAPILOT_MODEL_TIMEOUT_S": "2.5",
            "DATAPILOT_MODEL_MAX_OUTPUT_TOKENS": "64",
        }
    )
    assert settings.model == "fixture-model"
    assert settings.timeout_s == 2.5 and settings.max_output_tokens == 64
    assert _ENV["OPENAI_API_KEY"] not in repr(settings)


@pytest.mark.parametrize(
    "changes",
    [
        {"OPENAI_API_KEY": ""},
        {"DATAPILOT_MODEL": ""},
        {"DATAPILOT_MODEL_BASE_URL": ""},
        {"DATAPILOT_MODEL_BASE_URL": "http://model.example.invalid"},
        {"DATAPILOT_MODEL_TIMEOUT_S": "NaN"},
        {"DATAPILOT_MODEL_MAX_OUTPUT_TOKENS": "zero"},
    ],
)
def test_malformed_or_missing_settings_fail_closed(changes):
    with pytest.raises(ModelError) as exc:
        ModelSettings.from_env({**_ENV, **changes})
    assert exc.value.code == ModelErrorCode.CONFIG
    assert not exc.value.retryable
    assert _ENV["OPENAI_API_KEY"] not in str(exc.value)


def test_sdk_tool_response_and_usage_over_in_memory_transport():
    def handle(request):
        assert str(request.url) == "https://model.example.invalid/v1/chat/completions"
        body = json.loads(request.content)
        assert body["model"] == "fixture-model"
        assert body["parallel_tool_calls"] is False
        assert body["tool_choice"] == "required"
        assert body["max_completion_tokens"] == 512
        assert (
            body["tools"][0]["function"]["parameters"]["additionalProperties"] is False
        )
        assert _ENV["OPENAI_API_KEY"] not in request.content.decode()
        return httpx.Response(
            200,
            json=_completion(
                [
                    {
                        "id": "fixture-tool",
                        "type": "function",
                        "function": {"name": "get_schema", "arguments": "{}"},
                    }
                ]
            ),
        )

    model = _adapter(handle)
    try:
        reply = model.complete(ModelInput("Schema", None), TOOLS)
    finally:
        model.close()
    assert reply.call.name == "get_schema" and reply.call.arguments == "{}"
    assert reply.usage == TokenUsage(4, 2, 6)


@pytest.mark.parametrize(
    "kind,expected,retryable",
    [
        ("timeout", ModelErrorCode.TIMEOUT, True),
        ("network", ModelErrorCode.TEMPORARY, True),
        (429, ModelErrorCode.TEMPORARY, True),
        (503, ModelErrorCode.TEMPORARY, True),
        (401, ModelErrorCode.PROVIDER, False),
        ("missing-tool", ModelErrorCode.RESPONSE, False),
        ("many-tools", ModelErrorCode.RESPONSE, False),
    ],
)
def test_sdk_failure_classification_no_internal_retry_or_key_log(
    kind, expected, retryable, caplog
):
    attempts = 0
    caplog.set_level(logging.DEBUG)

    def handle(request):
        nonlocal attempts
        attempts += 1
        if kind == "timeout":
            raise httpx.ReadTimeout("simulated time limit", request=request)
        if kind == "network":
            raise httpx.ConnectError("simulated network failure", request=request)
        if isinstance(kind, int):
            return httpx.Response(
                kind, json={"error": {"message": _ENV["OPENAI_API_KEY"]}}
            )
        calls = (
            []
            if kind == "missing-tool"
            else [
                {
                    "id": str(n),
                    "type": "function",
                    "function": {"name": "get_schema", "arguments": "{}"},
                }
                for n in range(2)
            ]
        )
        return httpx.Response(200, json=_completion(calls))

    model = _adapter(handle)
    try:
        with pytest.raises(ModelError) as exc:
            model.complete(ModelInput("Schema", None), TOOLS)
    finally:
        model.close()
    assert attempts == 1
    assert exc.value.code == expected and exc.value.retryable is retryable
    assert _ENV["OPENAI_API_KEY"] not in str(exc.value) + caplog.text
