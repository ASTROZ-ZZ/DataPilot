import json
import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from datapilot.agent.state import Action, ToolIntent, ToolRecord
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


_DEFINITIONS = {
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
}
TOOLS = tuple(
    ToolDefinition(action.value, description, arguments.model_json_schema())
    for action, (arguments, description) in _DEFINITIONS.items()
)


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
    records: tuple[ToolRecord, ...], max_bytes: int
) -> tuple[dict[str, object], ...]:
    """Project tool metadata only; result rows, plans, and errors stay local."""
    visible: list[dict[str, object]] = []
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
                    ],
                }
                for table in record.schema.tables
                if _SAFE_NAME.fullmatch(table.name)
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
        encoded = json.dumps(
            [*visible, item], ensure_ascii=False, separators=(",", ":")
        )
        if len(encoded.encode("utf-8")) <= max_bytes:
            visible.append(item)
    return tuple(reversed(visible))
