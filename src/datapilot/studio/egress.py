"""Independent expansion quota and host-owned disclosure permits."""

import json
import os
import re
from contextlib import contextmanager, suppress
from copy import deepcopy
from dataclasses import replace
from datetime import date
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from openai import DefaultHttpxClient, OpenAI
from pydantic import Field

from datapilot.llm.adapter import ModelSettings, OpenAICompatibleModel
from datapilot.llm.models import (
    ModelError,
    ModelErrorCode,
    ModelReply,
    ToolCall,
    ToolDefinition,
    validate_ids,
)
from datapilot.llm.p5_budget import (
    COST_CAP,
    INPUT_RESERVE,
    OUTPUT_CAP,
    OUTPUT_RESERVE,
    RESERVE,
)
from datapilot.llm.product_budget import ProductLedger
from datapilot.llm.r1_budget import ACTUAL_INPUT_CAP, NOMINAL_INPUT_CAP, REQUEST_CAP
from datapilot.semantic.registry import Definition
from datapilot.studio.facts import ReportFieldError
from datapilot.studio.metrics import metrics
from datapilot.studio.specs import FieldRef, Key, SourceId, StudioError, Text

STAGE = "p5_02_expansion"
CAPS = {
    "dev": 12,
    "custom": 8,
    "metric": 6,
    "dashboard": 6,
    "analysis": 16,
    "strategy": 8,
    "acceptance": 12,
    "retry": 8,
    "closeout_dev": 6,
    "closeout_recheck": 20,
    "closeout_holdout": 12,
    "closeout_retry": 2,
    "product_final_dev": 8,
    "product_final_live": 24,
    "strategy_evidence": 24,
}
LEDGER = Path("logs/p5/budget.sqlite")


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


class StudioAdapter(OpenAICompatibleModel):
    """One declared function, with bounded repetition only for analysis."""

    def __init__(self, settings, *, client, ledger):
        super().__init__(settings, client=client)
        self.ledger = ledger

    def complete(self, context, tools):
        self.ledger.require_capacity(STAGE, 1)
        if len(tools) != 1:
            raise ModelError(ModelErrorCode.RESPONSE)
        tool = tools[0]
        response, usage = self._create(
            self._messages(context),
            tools=[
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters,
                    },
                }
            ],
            tool_choice={"type": "function", "function": {"name": tool.name}},
        )
        try:
            [choice] = response.choices
            raw = choice.message.tool_calls or []
            if (
                choice.finish_reason == "length"
                and tool.name == "submit_strategy"
                and len(raw) == 1
                and raw[0].type == "function"
                and raw[0].function.name == tool.name
            ):
                # Discard the fragment. Only the existing bounded report repair may retry.
                raise ReportFieldError(
                    "report_truncated",
                    "submit_strategy.arguments",
                    "Output limit reached.",
                )
            if choice.finish_reason != "tool_calls" or not 1 <= len(raw) <= 4:
                raise ValueError
            calls = []
            for item in raw:
                if item.type != "function" or item.function.name != tool.name:
                    raise ValueError
                args = item.function.arguments
                decoded = json.loads(args, object_pairs_hook=_unique_object)
                if not isinstance(args, str) or not isinstance(decoded, dict):
                    raise ValueError
                if len(raw) > 1 and not (
                    tool.name == "analyze"
                    or (
                        tool.name == "choose_next"
                        and decoded.get("choice") == "analyze"
                    )
                ):
                    raise ValueError
                calls.append(ToolCall(tool.name, args, item.id))
            validate_ids(calls)
            return ModelReply(calls[0], usage, tuple(calls[1:]))
        except ReportFieldError:
            raise
        except (ValueError, TypeError, AttributeError, RecursionError):
            raise ModelError(ModelErrorCode.RESPONSE) from None


def expansion_adapter(settings, ledger, transport=None):
    if settings.provider != "deepseek" or settings.model != "deepseek-flash":
        raise ModelError(ModelErrorCode.CONFIG)
    client = OpenAI(
        api_key=settings.api_key,
        max_retries=0,
        http_client=DefaultHttpxClient(
            follow_redirects=False,
            trust_env=False,
            transport=transport,
            event_hooks={"request": [ledger.before], "response": [ledger.after]},
        ),
    )
    return StudioAdapter(
        replace(settings, max_output_tokens=512), client=client, ledger=ledger
    )


class ExpansionLedger(ProductLedger):
    def before(self, request):
        if len(request.content) > 6144:
            raise ModelError(ModelErrorCode.BUDGET)
        super().before(request)
        self.wire_digest = sha256(request.content).hexdigest()

    def require_capacity(self, stage, count):
        usage = self.usage()
        records = self.db.execute(
            "SELECT trial,input,output,cost FROM requests WHERE stage=?", (STAGE,)
        ).fetchall()
        lane = self.trace[1].split(":", 1)[0] if self.trace else ""
        count_with_reserve = len(records) + count
        closeout = sum(row["trial"].startswith("closeout_") for row in records)
        final_uses = sum(row["trial"].startswith("product_final_") for row in records)
        current_attempts = sum(row["trial"].startswith(lane + ":") for row in records)
        phase_cost = sum((Decimal(row["cost"] or "0") for row in records), Decimal(0))
        if (
            stage != STAGE
            or count < 0
            or usage["uncertain"]
            or lane not in CAPS
            or count_with_reserve > 76
            or current_attempts + count > CAPS[lane]
            or (lane == "strategy_evidence" and count_with_reserve > 63)
            or (
                lane.startswith("closeout_")
                and (closeout + count > 40 or count_with_reserve > 60)
            )
            or (
                lane.startswith("product_final_")
                and (final_uses + count > 32 or count_with_reserve > 60)
            )
            or usage["attempts"] + count > REQUEST_CAP
            or (usage["attempts"] + count) * INPUT_RESERVE > NOMINAL_INPUT_CAP
            or usage["input"] + count * INPUT_RESERVE > ACTUAL_INPUT_CAP
            or usage["output"] + count * OUTPUT_RESERVE > OUTPUT_CAP
            or usage["cost"] + count * RESERVE > COST_CAP
            or sum(row["input"] or 0 for row in records) + count * INPUT_RESERVE
            > 622592
            or sum(row["output"] or 0 for row in records) + count * OUTPUT_RESERVE
            > 38912
            or phase_cost + count * RESERVE > Decimal("0.24")
        ):
            raise ModelError(ModelErrorCode.BUDGET)


class Permit(Definition):
    source: SourceId
    snapshot: Key
    revision: int = Field(ge=1)
    signature: str
    expires_on: date
    questions: tuple[Text, ...] = Field(min_length=1, max_length=24)
    metrics: tuple[Text, ...] = Field(min_length=1, max_length=12)
    fields: tuple[FieldRef, ...] = Field(default=(), max_length=32)
    group_values: tuple[Text, ...] = Field(default=(), max_length=24)
    tool_results: bool = False
    knowledge: tuple[Text, ...] = Field(default=(), max_length=3)


class HostPolicy(Definition):
    permits: tuple[Permit, ...] = Field(min_length=1, max_length=8)


def signature(store, snapshot):
    definition = snapshot.definition.model_dump(mode="json")
    # Preserve permits for pre-coverage snapshots. A real declaration remains signed.
    if not definition.get("coverage"):
        definition.pop("coverage", None)
    for table in definition["tables"]:
        table["file_id"] = snapshot.digests[table["file_id"]]
    data = (
        definition,
        {
            key: [version, spec.model_dump(mode="json")]
            for key, (version, spec) in metrics(
                store, snapshot.definition.source_id
            ).items()
        },
    )
    return sha256(
        json.dumps(data, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


def permit_for(store, source, question):
    filename = os.getenv("DATAPILOT_STUDIO_POLICY")
    if os.getenv("DATAPILOT_ENABLE_DEEPSEEK") != "1" or not filename:
        raise StudioError(
            "egress_denied", "External modeling is disabled for this workspace."
        )
    path = Path(filename)
    if (
        not path.is_file()
        or path.is_symlink()
        or path.stat().st_mode & 0o077
        or path.stat().st_size > 32768
    ):
        raise StudioError(
            "egress_denied", "Host policy is missing or not privately configured."
        )
    snapshot = store.snapshot(source)
    policy = HostPolicy.model_validate_json(path.read_bytes())
    for permit in policy.permits:
        if (
            permit.source == source
            and permit.snapshot == snapshot.id
            and permit.revision == snapshot.revision
            and permit.expires_on >= date.today()
            and question in permit.questions
            and permit.signature == signature(store, snapshot)
        ):
            available = metrics(store, source)
            if all(
                key in available and available[key][1].disclose
                for key in permit.metrics
            ):
                return permit
    raise StudioError(
        "egress_denied",
        "Question, snapshot, metric or policy version is outside the host permit.",
    )


def _reportable_tool(tool, permit):
    # A trend always has ISO date keys. Without a permitted date no trend
    # can receive a fact ID. Never change the shared schema or disclose new keys.
    if tool.name not in {"plan", "analyze"} or any(
        re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value)
        for value in permit.group_values
    ):
        return tool
    schema = deepcopy(tool.parameters)
    for node in (schema, *schema.get("$defs", {}).values()):
        kinds = node.get("properties", {}).get("kind", {}).get("enum", [])
        if "trend" in kinds:
            kinds.remove("trend")
    return replace(tool, parameters=schema)


class GovernedModel:
    def __init__(self, store, permit, ledger, client, purpose, run_id, limit):
        self.store, self.permit, self.ledger, self.client = (
            store,
            permit,
            ledger,
            client,
        )
        self.purpose, self.run_id, self.limit = purpose, run_id, limit
        self.counter = ledger.db.execute(
            "SELECT COUNT(*) FROM requests WHERE stage=? AND trial LIKE ?",
            (STAGE, f"{purpose}:{run_id}:%"),
        ).fetchone()[0]
        self.approved_observations = {}

    def observations(self, task, fact=None):
        result = task["result"]
        output = {
            "task_id": task["id"],
            "kind": task["request"]["kind"],
            "metric": task["request"]["metric"],
            "status": result["status"],
            "dimensions": [
                name
                for name in task["request"].get("dimensions", [])
                if name in self.permit.fields
            ],
            "comparison_window": result.get("comparison_window"),
        }
        if self.permit.tool_results and result["evidence"]:
            rows = []
            for row in result["rows"][:10]:
                clean = {
                    key: val
                    for key, val in row.items()
                    if key
                    in {
                        "value",
                        "baseline",
                        "change",
                        "change_percent",
                        "count",
                        "entered",
                        "observed",
                        "retained",
                        "censored",
                        "anomaly",
                    }
                }
                if all(str(key) in self.permit.group_values for key in row["key"]):
                    clean["key"] = row["key"]
                rows.append(clean)
            if len(json.dumps(rows, ensure_ascii=False).encode()) <= 2048:
                output["rows"] = rows
                if (
                    fact is not None
                    and fact["run_id"] == self.run_id
                    and fact["source"] == self.permit.source
                    and fact["snapshot"] == self.permit.snapshot
                    and (
                        fact["metric"] is None or fact["metric"] in self.permit.metrics
                    )
                    and set(fact["dimensions"]) <= set(self.permit.fields)
                    and len(rows) == len(fact["rows"])
                    and all("key" in row for row in rows)
                ):
                    output["fact_id"] = fact["fact_id"]
        self.approved_observations[task["id"]] = output
        return output

    def complete(self, context, tools):
        if (
            self.counter >= self.limit
            or permit_for(self.store, self.permit.source, context.question)
            != self.permit
        ):
            raise ModelError(ModelErrorCode.BUDGET)
        self.counter += 1
        sanitized = []
        for item in context.observations:
            if "metrics" in item:
                original = item["metrics"]
                group = (
                    list(original.values()) if isinstance(original, dict) else original
                )
                selected = {}
                for definition in group:
                    name = definition.get("id")
                    if name in self.permit.metrics:
                        selected[name] = {
                            "id": name,
                            "label": definition["label"],
                            "additive": definition.get("additive"),
                            "dimensions": [
                                key
                                for key in definition["dimensions"]
                                if key in self.permit.fields
                            ],
                        }
                sanitized.append(
                    {
                        "metrics": list(selected.values()),
                        "event_mapping_available": bool(
                            item.get("event_mapping_available")
                        ),
                        **(
                            {"authorized_knowledge": list(self.permit.knowledge)}
                            if self.permit.knowledge
                            else {}
                        ),
                    }
                )
            elif item.get("task_id") in self.approved_observations:
                sanitized.append(self.approved_observations[item["task_id"]])
        folded = len(tools) == 2 and {tool.name for tool in tools} == {
            "analyze",
            "finish",
        }
        if folded:
            options = {}
            definitions = {}
            for option in tools:
                schema = dict(option.parameters)
                definitions.update(schema.pop("$defs", {}))
                options[option.name] = schema
            tools = (
                ToolDefinition(
                    "choose_next",
                    "Choose exactly one action and supply only its corresponding object.",
                    {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["choice"],
                        "properties": {
                            "choice": {"type": "string", "enum": ["analyze", "finish"]},
                            **options,
                        },
                        "$defs": definitions,
                    },
                ),
            )
            context = replace(
                context,
                system_prompt=(context.system_prompt or "")
                + " Use choose_next with only the matching object. Independent analyses may share a turn. Finish alone.",
            )
        if not folded:
            tools = tuple(_reportable_tool(t, self.permit) for t in tools)
        name = f"{self.purpose}:{self.run_id}:{self.counter}"
        existing = self.ledger.begin(STAGE, name, 1)
        if existing is not None:
            raise ModelError(ModelErrorCode.BUDGET)
        try:
            reply = self.client.complete(
                replace(context, observations=tuple(sanitized), last_tool_call=None),
                tools,
            )
            if not folded:
                return reply
            try:
                decoded = []
                for call in reply.calls:
                    if call.name != "choose_next":
                        raise ValueError
                    proposal = json.loads(call.arguments)
                    selected = proposal["choice"]
                    if (
                        selected not in {"analyze", "finish"}
                        or set(proposal) != {"choice", selected}
                        or not isinstance(proposal[selected], dict)
                        or (reply.additional and selected != "analyze")
                    ):
                        raise ValueError
                    decoded.append(
                        ToolCall(
                            selected,
                            json.dumps(proposal[selected], ensure_ascii=False),
                            call.call_id,
                        )
                    )
                return ModelReply(decoded[0], reply.usage, tuple(decoded[1:]))
            except (ValueError, TypeError, KeyError):
                raise ModelError(ModelErrorCode.RESPONSE) from None
        finally:
            if self.ledger.attempts():
                self.ledger.complete(
                    {
                        "source": self.permit.source,
                        "snapshot": self.permit.snapshot,
                        "policy_signature": self.permit.signature,
                        "task": self.purpose,
                        "wire_sha256": self.ledger.wire_digest,
                        "authorized_metric_ids": self.permit.metrics,
                        "authorized_field_roles": self.permit.fields,
                        "usage": self.ledger.trial_usage(),
                    }
                )


@contextmanager
def paid_model(store, source, question, purpose, key, limit, *, completed_calls=0):
    if os.getenv("DATAPILOT_STUDIO_EVIDENCE_LANE") == "1" and purpose == "analysis":
        purpose = "strategy_evidence"
    if os.getenv("DATAPILOT_STUDIO_FINAL_LANE") == "1" and purpose in {
        "analysis",
        "dashboard",
        "metric",
        "strategy",
    }:
        purpose = "product_final_live"
    if purpose not in CAPS or not LEDGER.is_file():
        raise StudioError(
            "model_configuration", "The authorized expansion ledger is unavailable."
        )
    from datapilot.studio.model_config import resolve_model_settings

    permit = permit_for(store, source, question)
    ws_settings, ws_status = resolve_model_settings(store)
    settings = (
        ws_settings
        if ws_settings is not None
        and ws_status.active_source == "workspace"
        and ws_settings.provider == "deepseek"
        else ModelSettings.from_env(provider="deepseek")
    )
    with ExpansionLedger(LEDGER) as ledger:
        ledger.check_history()
        ledger.trace = (STAGE, f"{purpose}:{key}:estimate", 1)
        ledger.require_capacity(STAGE, limit - completed_calls)
        client = expansion_adapter(settings, ledger)
        try:
            model = GovernedModel(store, permit, ledger, client, purpose, key, limit)
            model.counter = completed_calls
            yield model
        finally:
            with suppress(Exception):
                client.close()


class MetricCandidate(Definition):
    title: Text
    metric: Text
    reason: Text


def recommend_metric(store, source, question, model, allowed):
    available = metrics(store, source)
    # A first recommendation identifies a supported template from already configured field roles.
    options = [
        {
            "id": name,
            "label": item.label,
            "dimensions": list(item.dimensions),
        }
        for name, (_, item) in available.items()
        if name in allowed
    ]
    tool = ToolDefinition(
        "recommend_metric",
        "Recommend one configured metric template as an unpublished draft",
        MetricCandidate.model_json_schema(),
    )
    from datapilot.llm.models import ModelInput

    reply = model.complete(
        ModelInput(
            question,
            None,
            ({"metrics": options},),
            system_prompt="Suggest a configured template that addresses the question. Explain its scope without invented figures. Return a draft only.",
        ),
        (tool,),
    ).call
    if reply.name != tool.name:
        raise StudioError("model_contract", "Unexpected metric recommendation tool.")
    item = MetricCandidate.model_validate_json(reply.arguments)
    if item.metric not in allowed or item.metric not in available:
        raise StudioError(
            "permission_denied", "The recommended template is not authorized."
        )
    return {
        "status": "draft",
        "recommendation": item.model_dump(mode="json"),
        "template": available[item.metric][1].model_dump(mode="json"),
    }
