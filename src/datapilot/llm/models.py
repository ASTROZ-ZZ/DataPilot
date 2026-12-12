import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol


class ModelErrorCode(StrEnum):
    CONFIG = "model_configuration_missing"
    TIMEOUT = "model_timeout"
    TEMPORARY = "model_temporary_failure"
    PROVIDER = "model_provider_failure"
    RESPONSE = "model_invalid_response"
    BUDGET = "model_budget_exhausted"


class ModelError(Exception):
    def __init__(self, code: ModelErrorCode):
        super().__init__(code.value)
        self.code = code

    @property
    def retryable(self) -> bool:
        return self.code in {ModelErrorCode.TIMEOUT, ModelErrorCode.TEMPORARY}


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    cache_hit_tokens: int | None = None
    cache_miss_tokens: int | None = None


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    parameters: dict[str, object]


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: str = field(repr=False)
    call_id: str | None = None


@dataclass(frozen=True)
class ModelReply:
    first: ToolCall
    usage: TokenUsage | None = None
    additional: tuple[ToolCall, ...] = ()

    @property
    def calls(self):
        return (self.first, *self.additional)

    @property
    def call(self):
        # Consumers without a batch executor must never drop a suffix.
        if self.additional:
            raise ModelError(ModelErrorCode.RESPONSE)
        return self.first


def validate_ids(calls, *, required=True):
    ids = [item.call_id for item in calls]
    if len(ids) == 1 and not required and ids[0] is None:
        return
    if (
        not 1 <= len(ids) <= 4
        or any(
            not isinstance(key, str)
            or not 1 <= len(key) <= 256
            or not key.isprintable()
            or key.strip() != key
            for key in ids
        )
        or len(ids) != len(set(ids))
    ):
        raise ModelError(ModelErrorCode.RESPONSE)


@dataclass(frozen=True)
class ModelInput:
    question: str
    analysis_date: str | None
    observations: tuple[dict[str, object], ...] = ()
    feedback: str | None = None
    business_scope: dict[str, str] | None = None
    system_prompt: str | None = field(default=None, repr=False)
    last_tool_call: ToolCall | None = field(default=None, repr=False)
    max_input_bytes: int = 4096
    previous_tools: tuple[tuple[ToolCall, str], ...] = field(default=(), repr=False)

    def to_json(self) -> str:
        return json.dumps(
            {
                "question": self.question,
                "analysis_date": self.analysis_date,
                "observations": self.observations,
                "feedback": self.feedback,
                **(
                    {"business_scope": self.business_scope}
                    if self.business_scope
                    else {}
                ),
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )


class Model(Protocol):
    def complete(
        self, context: ModelInput, tools: tuple[ToolDefinition, ...]
    ) -> ModelReply: ...


type ScriptResult = ToolCall | ModelReply
type ScriptStep = ScriptResult | ModelErrorCode | Callable[[ModelInput], ScriptResult]


class ScriptedModel:
    """Deterministic offline model with no imports from any provider."""

    def __init__(self, steps: Iterable[ScriptStep]):
        self._steps = iter(steps)

    def complete(
        self, context: ModelInput, tools: tuple[ToolDefinition, ...]
    ) -> ModelReply:
        step = next(self._steps, ModelErrorCode.RESPONSE)
        if isinstance(step, ModelErrorCode):
            raise ModelError(step)
        result = step(context) if callable(step) else step
        return result if isinstance(result, ModelReply) else ModelReply(result)
