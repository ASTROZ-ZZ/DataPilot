import json
from decimal import Decimal

import httpx
import pytest

from datapilot.llm.deepseek_budget import VerificationBudget
from datapilot.llm.models import ModelError, ModelErrorCode


def request(max_tokens=32, extra=""):
    return httpx.Request(
        "POST",
        "https://api.deepseek.com/chat/completions",
        json={
            "model": "deepseek-flash",
            "thinking": {"type": "disabled"},
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": extra or "OK"}],
        },
    )


def response(prompt=20, completion=8):
    return httpx.Response(
        200,
        json={
            "usage": {"prompt_tokens": prompt, "completion_tokens": completion},
            "choices": [{"message": {"content": "OK"}}],
        },
    )


def test_all_approved_calls_reserve_budget_and_block_thirteenth():
    events = []
    guard = VerificationBudget(events.append)
    guard.before(request())
    guard.after(response())
    for stage, count in (("agent", 7), ("decisions", 4)):
        guard.select(stage)
        for _ in range(count):
            guard.before(request(512))
            guard.after(response(8192, 512))
    assert guard.attempts == 12 and guard.output_tokens == 5640
    assert guard.cost < Decimal("0.04")
    assert len([event for event in events if event["event"] == "attempt"]) == 12
    with pytest.raises(ModelError):
        guard.before(request(512))


def test_b2_retest_caps_attempts_output_and_peak_cost():
    guard = VerificationBudget(lambda _: None, decisions_only=True)
    assert guard.phase == "decisions" and guard.max_cost == Decimal("0.015")
    with pytest.raises(ModelError):
        guard.before(request(32))
    for _ in range(4):
        guard.before(request(512))
        guard.after(response(8192, 512))
    assert guard.attempts == 4 and guard.output_tokens == 2048
    assert guard.cost == Decimal("0.012288")
    with pytest.raises(ModelError):
        guard.before(request(512))


def test_b2_retest_reserves_next_call_and_stops_on_unreported_usage():
    guard = VerificationBudget(lambda _: None, decisions_only=True)
    guard.cost = Decimal("0.013")
    with pytest.raises(ModelError):
        guard.before(request(512))
    assert guard.attempts == 0
    guard.cost = Decimal(0)
    guard.before(request(512))
    guard.after(httpx.Response(401))
    assert guard.attempts == 1 and guard.pending
    with pytest.raises(ModelError):
        guard.before(request(512))


@pytest.mark.parametrize("failure", ["auth", "missing_usage", "over_cap", "unfinished"])
def test_failed_or_unacknowledged_request_prevents_any_retry(failure):
    guard = VerificationBudget(lambda _: None)
    guard.before(request())
    if failure == "auth":
        guard.after(httpx.Response(401))
    elif failure in {"missing_usage", "over_cap"}:
        with pytest.raises(ModelError):
            guard.after(
                httpx.Response(200, json={})
                if failure == "missing_usage"
                else response(257)
            )
    with pytest.raises(ModelError):
        guard.before(request())
    with pytest.raises(ModelError):
        guard.select("agent")
    assert guard.attempts == 1


def test_actual_transport_blocks_oversized_envelope_before_request():
    sent = []
    guard = VerificationBudget(lambda _: None)

    def handler(req):
        sent.append(json.loads(req.content))
        return response()

    with httpx.Client(
        transport=httpx.MockTransport(handler),
        event_hooks={"request": [guard.before], "response": [guard.after]},
    ) as client:
        with pytest.raises(ModelError) as error:
            client.send(request(extra="a" * 8192))
        assert error.value.code == ModelErrorCode.BUDGET
        assert not sent and guard.attempts == 0
        client.send(request())
        assert len(sent) == guard.attempts == 1
