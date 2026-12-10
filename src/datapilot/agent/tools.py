import json
import re
from dataclasses import asdict
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from datapilot.agent.analysis import RETAIL_ANALYSIS_COLUMNS, RetailQuestion
from datapilot.agent.state import Action, AggregateClaim, ToolIntent, ToolRecord
from datapilot.engine import Engine, QueryRequest
from datapilot.engine.models import QueryStatus, SourceSchema
from datapilot.llm.models import ToolCall, ToolDefinition

_SAFE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")


class _SchemaArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _SqlArgs(_SchemaArgs):
    sql: str = Field(min_length=1, max_length=16_384)


type EvidenceId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]


class _FinishArgs(_SchemaArgs):
    query_ids: list[EvidenceId] = Field(max_length=8)


class _AnswerArgs(_SchemaArgs):
    query_id: EvidenceId
    field: str = Field(max_length=64, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    value_cents: int | None = Field(ge=-(2**127), lt=2**127)


_DEFINITIONS = {
    Action.KNOWLEDGE: (
        _SchemaArgs,
        "Look up local business vocabulary for the bound question.",
    ),
    Action.STUDY: (
        _SchemaArgs,
        "Run the host-approved metric, date and dimension analysis.",
    ),
    Action.SCHEMA: (_SchemaArgs, "Return the bound authorized schema."),
    Action.SQL: (_SqlArgs, "Run one authorized read-only SQL query."),
    Action.EXPLAIN: (
        _SqlArgs,
        "Return the plan of one authorized read-only SQL query.",
    ),
    Action.FINISH: (
        _FinishArgs,
        "Finish with successful SELECT query IDs from this request.",
    ),
    Action.ANSWER: (_AnswerArgs, "Propose a single approved aggregate claim."),
}


def tool_definitions(
    final_action: Action, *, knowledge: bool = False
) -> tuple[ToolDefinition, ...]:
    actions = (
        {Action.STUDY}
        if final_action == Action.STUDY
        else {Action.SCHEMA, Action.SQL, Action.EXPLAIN, final_action}
    )
    if knowledge:
        actions.add(Action.KNOWLEDGE)
    return tuple(
        ToolDefinition(action.value, description, arguments.model_json_schema())
        for action, (arguments, description) in _DEFINITIONS.items()
        if action in actions
    )


TOOLS = tool_definitions(Action.FINISH)
ANALYSIS_TOOLS = tool_definitions(Action.ANSWER)
STUDY_TOOLS = tool_definitions(Action.STUDY)


def parse_tool(call: ToolCall) -> ToolIntent | None:
    try:
        action = Action(call.name)
        if len(call.arguments.encode("utf-8")) > 20_480:
            return None
        argument_model, _ = _DEFINITIONS[action]
        args = argument_model.model_validate_json(call.arguments)
    except (ValueError, TypeError):
        return None

    if isinstance(args, _SqlArgs):
        return ToolIntent(action, sql=args.sql) if args.sql.strip() else None
    if isinstance(args, _FinishArgs):
        return ToolIntent(action, references=tuple(dict.fromkeys(args.query_ids)))
    if isinstance(args, _AnswerArgs):
        return ToolIntent(
            action, claim=AggregateClaim(args.query_id, args.field, args.value_cents)
        )
    return ToolIntent(action)


def execute_tool(
    engine: Engine, schema: SourceSchema, intent: ToolIntent
) -> ToolRecord:
    if intent.action == Action.SCHEMA:
        return ToolRecord(intent.action, schema=schema)
    assert intent.sql is not None
    request = QueryRequest(schema.source_id, intent.sql)
    if intent.action == Action.SQL:
        return ToolRecord(intent.action, result=engine.execute_readonly(request))
    assert intent.action == Action.EXPLAIN
    return ToolRecord(intent.action, result=engine.explain(request))


def model_observations(
    records: tuple[ToolRecord, ...],
    max_bytes: int,
    analysis: RetailQuestion | None = None,
) -> tuple[dict[str, object], ...]:
    """Project bounded metadata and at most one approved scalar aggregate."""
    visible: list[dict[str, object]] = []
    aggregate_added = False
    for record in reversed(records):
        item: dict[str, object] = {"tool": record.action.value}
        if record.schema is not None:
            item["schema"] = [
                {
                    "table": table.name,
                    "columns": [
                        {"name": column.name, "type": column.type}
                        for column in table.columns
                        if _SAFE_NAME.fullmatch(column.name)
                        and _SAFE_NAME.fullmatch(column.type)
                        and (
                            analysis is None
                            or column.name in RETAIL_ANALYSIS_COLUMNS[table.name]
                        )
                    ],
                    **(
                        {
                            "grain": {
                                "orders": "one order",
                                "channels": "one sales channel",
                            }[table.name],
                            "primary_key": list(table.primary_key),
                            "foreign_keys": [
                                (column, parent, key)
                                for column, parent, key in table.foreign_keys
                                if column in RETAIL_ANALYSIS_COLUMNS[table.name]
                                and key in RETAIL_ANALYSIS_COLUMNS.get(parent, ())
                            ],
                        }
                        if analysis is not None and table.name in {"orders", "channels"}
                        else {}
                    ),
                }
                for table in record.schema.tables
                if _SAFE_NAME.fullmatch(table.name)
                and (analysis is None or table.name in RETAIL_ANALYSIS_COLUMNS)
            ]
        if record.result is not None:
            evidence = record.result.evidence
            item["status"] = evidence.status.value
            if evidence.status == QueryStatus.OK and record.action == Action.SQL:
                item.update(
                    query_id=evidence.query_id,
                    returned_rows=evidence.returned_rows,
                    truncated=evidence.truncated,
                )
            elif evidence.error is not None:
                item["error_code"] = evidence.error.code.value
        if analysis is not None and not aggregate_added:
            if (claim := analysis.aggregate(record)) is not None:
                item["aggregate"] = asdict(claim)
        encoded = json.dumps(
            [*visible, item], ensure_ascii=False, separators=(",", ":")
        )
        if len(encoded.encode("utf-8")) <= max_bytes:
            visible.append(item)
            aggregate_added |= "aggregate" in item
    return tuple(reversed(visible))
