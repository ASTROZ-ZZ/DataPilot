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
    call: ToolCall
    usage: TokenUsage | None = None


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


type ScriptStep = ToolCall | ModelErrorCode | Callable[[ModelInput], ToolCall]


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
        return ModelReply(step(context) if callable(step) else step)
