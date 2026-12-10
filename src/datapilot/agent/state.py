from dataclasses import dataclass
from enum import StrEnum
from typing import TypedDict

from datapilot.engine.models import QueryResult, SourceSchema
from datapilot.knowledge import KnowledgeChunk
from datapilot.llm.models import TokenUsage, ToolCall
from datapilot.semantic.evidence import VerifiedReport


class AgentStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    DENIED = "denied"
    CANCELLED = "cancelled"
    BUDGET_EXHAUSTED = "budget_exhausted"


class Action(StrEnum):
    SCHEMA = "get_schema"
    SQL = "execute_sql"
    EXPLAIN = "explain_sql"
    FINISH = "finish"
    ANSWER = "answer"
    STUDY = "analyze_metric"
    KNOWLEDGE = "retrieve_business_knowledge"


@dataclass(frozen=True)
class AgentLimits:
    max_model_calls: int = 6
    max_tool_calls: int = 4
    max_sql_repairs: int = 2
    max_model_retries: int = 1
    model_input_bytes: int = 4096
    model_observation_bytes: int = 2048

    def __post_init__(self) -> None:
        for value, minimum, maximum in (
            (self.max_model_calls, 1, 12),
            (self.max_tool_calls, 1, 8),
            (self.max_sql_repairs, 0, 2),
            (self.max_model_retries, 0, 2),
            (self.model_input_bytes, 128, 8192),
            (self.model_observation_bytes, 64, 4096),
        ):
            if type(value) is not int or not minimum <= value <= maximum:
                raise ValueError("Agent limit is outside the supported range.")


@dataclass(frozen=True)
class AggregateClaim:
    query_id: str
    field: str
    value_cents: int | None


@dataclass(frozen=True)
class SqlRepair:
    attempt: int
    error_code: str
    query_id: str


@dataclass(frozen=True)
class ToolIntent:
    action: Action
    sql: str | None = None
    references: tuple[str, ...] = ()
    claim: AggregateClaim | None = None


@dataclass(frozen=True)
class ToolRecord:
    action: Action
    schema: SourceSchema | None = None
    result: QueryResult | None = None


class AgentState(TypedDict):
    # The host initializes the binding, budgets, and record store.
    request_id: str
    question: str
    source_id: str
    analysis_date: str | None
    source_schema: SourceSchema | None
    status: AgentStatus
    termination_reason: str | None
    error_code: str | None
    trace: tuple[str, ...]
    model_calls: int
    tool_calls: int
    sql_repairs: int
    model_retries: int
    usage: tuple[TokenUsage, ...]
    # Model proposals become validated intents and never write trusted records.
    proposal: ToolCall | None
    last_tool_call: ToolCall | None
    intent: ToolIntent | None
    records: tuple[ToolRecord, ...]
    references: tuple[str, ...]
    feedback: str | None
    claim: AggregateClaim | None
    repairs: tuple[SqlRepair, ...]
    report: VerifiedReport | None
    knowledge: tuple[KnowledgeChunk, ...]
