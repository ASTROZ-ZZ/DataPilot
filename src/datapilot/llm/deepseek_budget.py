"""Wire-level controls for the one authorized DeepSeek verification run."""

import json
from decimal import Decimal
from typing import Callable

from datapilot.llm.models import ModelError, ModelErrorCode

PHASES = {
    "smoke": (1, 32, 256, Decimal("0.001")),
    "agent": (7, 512, 8192, Decimal("0.039")),
    "decisions": (4, 512, 8192, Decimal("0.039")),
}
_ACTIONS = {"get_schema", "execute_sql", "answer", "analyze_metric", "select_plan"}


class VerificationBudget:
    def __init__(self, record: Callable[[dict], None], *, decisions_only: bool = False):
        self.record = record
        self.attempts = 0
        self.phase_attempts = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.cost = Decimal(0)
        self.smoke_cost = Decimal(0)
        self.decisions_only = decisions_only
        self.phase = "decisions" if decisions_only else "smoke"
        self.max_attempts = 4 if decisions_only else 12
        self.max_outputs = 2048 if decisions_only else 5664
        self.max_cost = Decimal("0.015") if decisions_only else Decimal("0.04")
        self.pending = False
        self.failed = False
        self.metric_ids: set[str] = set()

    @staticmethod
    def estimate(prompt: int, completion: int, hits: int = 0) -> Decimal:
        return (
            Decimal("0.006") * hits
            + Decimal("0.30") * (prompt - hits)
            + Decimal("1.20") * completion
        ) / 1_000_000

    def select(self, phase: str) -> None:
        order = tuple(PHASES)
        if (
            self.decisions_only
            or self.failed
            or self.pending
            or order.index(phase) != order.index(self.phase) + 1
        ):
            raise ModelError(ModelErrorCode.BUDGET)
        if self.phase_attempts != PHASES[self.phase][0]:
            raise ModelError(ModelErrorCode.BUDGET)
        self.phase, self.phase_attempts = phase, 0

    def before(self, request) -> None:
        requests, output, input_reserve, limit = PHASES[self.phase]
        body = json.loads(request.content)
        reserve = self.estimate(input_reserve, output)
        previous = self.cost if self.phase == "smoke" else self.cost - self.smoke_cost
        if (
            self.failed
            or self.pending
            or self.attempts >= self.max_attempts
            or self.phase_attempts >= requests
            or self.output_tokens + output > self.max_outputs
            or previous + reserve > limit
            or self.cost + reserve > self.max_cost
            or len(request.content) > 8192
            or (self.phase == "smoke" and len(request.content) > 256)
            or str(request.url) != "https://api.deepseek.com/chat/completions"
            or request.method != "POST"
            or body.get("model") != "deepseek-flash"
            or body.get("thinking") != {"type": "disabled"}
            or body.get("max_tokens") != output
        ):
            raise ModelError(ModelErrorCode.BUDGET)
        messages = body["messages"]
        paired = messages[-1]["role"] == "tool"
        if (
            paired
            and messages[-2]["tool_calls"][0]["id"] != messages[-1]["tool_call_id"]
        ):
            raise ModelError(ModelErrorCode.RESPONSE)
        self.attempts += 1
        self.phase_attempts += 1
        self.pending = True
        self.metric_ids = set()
        if self.phase == "decisions":
            for tool in body.get("tools", ()):
                function = tool["function"]
                if function["name"] == "select_plan":
                    self.metric_ids.update(
                        function["parameters"]["properties"]["metric"]["enum"]
                    )
        self.record(
            {
                "event": "attempt",
                "phase": self.phase,
                "sequence": self.attempts,
                "json_bytes": len(request.content),
                "tool_call_id_matched": paired,
            }
        )

    def after(self, response) -> None:
        attempt = {
            "phase": self.phase,
            "sequence": self.attempts,
            "status": response.status_code,
        }
        if response.status_code != 200:
            self.failed = True
            self.record({"event": "http_error", **attempt})
            return
        try:
            response.read()
            payload = response.json()
            usage = payload["usage"]
            prompt, completion = usage["prompt_tokens"], usage["completion_tokens"]
            hits = usage.get("prompt_cache_hit_tokens", 0)
            if not all(type(n) is int for n in (prompt, completion, hits)) or not (
                0 <= hits <= prompt and completion >= 0
            ):
                raise ValueError
            choices = payload["choices"]
            if not isinstance(choices, list) or len(choices) != 1:
                raise ValueError
            choice = choices[0]
            message = choice["message"]
            calls = message.get("tool_calls") or []
            actions = [tool["function"]["name"] for tool in calls]
            if not all(isinstance(action, str) for action in actions):
                raise ValueError
        except (KeyError, TypeError, ValueError, IndexError):
            self.failed = True
            self.record({"event": "usage_or_response_invalid", **attempt})
            raise ModelError(ModelErrorCode.RESPONSE) from None

        self.input_tokens += prompt
        self.output_tokens += completion
        self.cost += self.estimate(prompt, completion, hits)
        if self.phase == "smoke":
            self.smoke_cost = self.cost
        safe_plan = {}
        if actions == ["select_plan"]:
            try:
                args = json.loads(message["tool_calls"][0]["function"]["arguments"])
                metric = args.get("metric")
                safe_plan = {
                    "known_metric_id": isinstance(metric, str)
                    and metric in self.metric_ids,
                }
            except (KeyError, ValueError, TypeError, AttributeError):
                safe_plan = {"valid_arguments_json": False}
        reason = choice.get("finish_reason")
        self.record(
            {
                "event": "response",
                **attempt,
                "input_tokens": prompt,
                "output_tokens": completion,
                "input_cache_hit_tokens": hits,
                "cost_total_usd": str(self.cost),
                "actions": [name for name in actions if name in _ACTIONS],
                "finish_reason": reason
                if reason in ("tool_calls", "stop", "length", "content_filter")
                else None,
                "tool_call_count": len(actions),
                "tool_call_shape": [
                    {
                        "function_type": call.get("type") == "function",
                        "valid_id": isinstance(call.get("id"), str)
                        and 0 < len(call["id"]) <= 256,
                        "arguments_string": isinstance(
                            call["function"].get("arguments"), str
                        ),
                    }
                    for call in calls[:2]
                ],
                "plan": safe_plan,
                "smoke_ok": self.phase == "smoke" and message.get("content") == "OK",
            }
        )
        self.pending = False
        _, output, input_reserve, limit = PHASES[self.phase]
        previous = self.cost if self.phase == "smoke" else self.cost - self.smoke_cost
        if (
            prompt > input_reserve
            or completion > output
            or self.output_tokens > self.max_outputs
            or self.cost > self.max_cost
            or previous > limit
        ):
            self.failed = True
            raise ModelError(ModelErrorCode.BUDGET)
