"""Explicitly opted-in real API verification using synthetic gold fixtures."""

import argparse
import json
import os
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from httpx import BaseTransport
from openai import DefaultHttpxClient, OpenAI
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from datapilot.agent import AgentLimits, QueryAgent
from datapilot.agent.analysis import (
    RETAIL_ANALYSIS_COLUMNS,
    RetailQuestion,
    retail_question,
)
from datapilot.application import DEMO_SOURCES, plan_question, run_study
from datapilot.engine import DuckDBEngine, import_retail
from datapilot.engine.models import EngineError
from datapilot.llm.adapter import (
    DEEPSEEK_BASE_URL,
    ModelSettings,
    OpenAICompatibleModel,
)
from datapilot.llm.deepseek_budget import PHASES, VerificationBudget
from datapilot.llm.models import (
    Model,
    ModelError,
    ModelErrorCode,
    ModelInput,
    ModelReply,
    ToolDefinition,
)
from datapilot.semantic.analytics import Study, shift_month
from datapilot.semantic.registry import (
    MetricRegistry,
    QueryPlan,
    SemanticError,
    Window,
    load_registry,
)

_REFERENCE = date(2025, 5, 15)
_QUERIES = (
    ("recent_three_months", "最近三个完整月份的净营收是多少？", 38_000),
    ("recent_complete_month", "最近一个完整月份的净营收是多少？", 14_000),
)
_STUDY = "最近三个完整月净营收如何变化，按渠道"
_EXPECTED_GROUPS = {"online": 230, "store": 60, "partner": 90}
_DECISIONS = (
    ("retail_gold", "最近三个完整月净营收", "net_revenue", 3, 380),
    ("rides_gold", "最近一个完整月行程收入", "trip_revenue", 1, 80),
)
# USD per million at peak, captured from the official price table on 2026-12-10.
_PEAK_RATES = {
    "deepseek-flash": ("0.006", "0.30", "1.20"),
    "deepseek-v4-pro": ("0.044", "1.32", "3.96"),
}


class _ReviewedRetailModel:
    def __init__(self, model: Model, analysis: RetailQuestion):
        self.model = model
        self.analysis = analysis

    def complete(
        self, context: ModelInput, tools: tuple[ToolDefinition, ...]
    ) -> ModelReply:
        prompt = (
            f"{context.system_prompt}\n"
            "This is a local synthetic fixture verification. First call get_schema. "
            "After the schema, call execute_sql with the exact reviewed SQL below. "
            "Once its aggregate is available, call answer with its current evidence. "
            "Do not alter the SQL text.\n"
            f"{self.analysis.sql}"
        )
        reply = self.model.complete(replace(context, system_prompt=prompt), tools)
        if reply.call.name not in {"get_schema", "execute_sql", "answer"}:
            raise ModelError(ModelErrorCode.RESPONSE)
        if reply.call.name == "execute_sql":
            try:
                approved = json.loads(reply.call.arguments) == {
                    "sql": self.analysis.sql
                }
            except ValueError:
                approved = False
            if not approved:
                raise ModelError(ModelErrorCode.RESPONSE)
        return reply


def run_agent_cases(model: Model, fixture: Path) -> list[dict]:
    results = []
    with TemporaryDirectory(prefix="datapilot-deepseek-") as temporary:
        source = import_retail(
            fixture,
            Path(temporary) / "retail.duckdb",
            source_id="retail_gold",
            kind="csv",
            grants=RETAIL_ANALYSIS_COLUMNS,
        )
        with DuckDBEngine([source]) as engine:
            for identifier, question, expected in _QUERIES:
                analysis = retail_question(question, _REFERENCE)
                assert analysis is not None
                state = QueryAgent(
                    engine,
                    _ReviewedRetailModel(model, analysis),
                    source_id="retail_gold",
                    analysis_date=_REFERENCE,
                    analysis=analysis,
                    limits=AgentLimits(max_model_retries=0),
                ).run(question)
                claim = state["claim"]
                actual = claim.value_cents if claim else None
                results.append(
                    {
                        "case": identifier,
                        "expected_cents": expected,
                        "actual_cents": actual,
                        "query_ids": list(state["references"]),
                        "status": state["status"],
                        "reason": state["termination_reason"],
                        "model_rounds": state["model_calls"],
                        "window": [str(analysis.start), str(analysis.end)],
                        "passed": actual == expected
                        and bool(state["references"])
                        and "tool:get_schema" in state["trace"]
                        and "tool:execute_sql" in state["trace"],
                    }
                )
                if not results[-1]["passed"]:
                    return results

            registry = load_registry()
            study = plan_question(_STUDY, registry, _REFERENCE)
            state = run_study(
                engine,
                registry,
                study,
                _STUDY,
                model=model,
                limits=AgentLimits(max_model_retries=0),
            )
            report = state["report"]
            groups = (
                {key: str(value) for key, value in report.analysis.breakdown}
                if report
                else {}
            )
            expected_groups = {
                key: str(value) for key, value in _EXPECTED_GROUPS.items()
            }
            passed = (
                report is not None
                and report.analysis.total == 380
                and bool(report.claims)
                and groups == expected_groups
                and all(
                    report.verify_claim(claim, claim.display) for claim in report.claims
                )
            )
            results.append(
                {
                    "case": "grouped_semantic_study",
                    "expected_cny": expected_groups,
                    "actual_cny": groups,
                    "status": state["status"],
                    "reason": state["termination_reason"],
                    "model_rounds": state["model_calls"],
                    "query_ids": [
                        result.raw.evidence.query_id
                        for _, result in report.analysis.components
                    ]
                    if report
                    else [],
                    "passed": passed,
                }
            )
    return results


def usage_summary(model: OpenAICompatibleModel, model_name: str) -> dict:
    prompt = completion = cache_hits = cache_misses = reported = 0
    for usage in model.usage:
        if type(usage.input_tokens) is not int or type(usage.output_tokens) is not int:
            continue
        prompt += usage.input_tokens
        completion += usage.output_tokens
        hit = usage.cache_hit_tokens
        if type(hit) is int and 0 <= hit <= usage.input_tokens:
            cache_hits += hit
            cache_misses += usage.input_tokens - hit
        else:
            cache_misses += usage.input_tokens
        reported += 1
    hit_rate, miss_rate, output_rate = map(Decimal, _PEAK_RATES[model_name])
    estimate = (
        cache_hits * hit_rate + cache_misses * miss_rate + completion * output_rate
    ) / 1_000_000
    return {
        "requests_attempted": model.attempts,
        "requests_with_usage": reported,
        "input_tokens_reported": prompt,
        "output_tokens_reported": completion,
        "input_cache_hit_tokens_reported": cache_hits,
        "estimated_usd_for_reported_usage_at_peak": str(estimate),
        "http_errors": model.http_errors,
    }


class _PlanSelection(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    metric: str = Field(description="An exact registered metric ID.")
    analysis_type: Literal["total", "breakdown"]
    window_start: date = Field(description="Inclusive first day of the first month.")
    window_end_exclusive: date = Field(description="First day after the last month.")
    dimension: str | None = Field(
        description="A registered dimension for breakdowns, or null."
    )


def _validate_selection(
    arguments: str, registry: MetricRegistry, record: Callable[[dict], None]
) -> _PlanSelection:
    source_id = registry.source_id

    def reject(field: str, kind: str) -> None:
        record(
            {
                "event": "plan_rejected",
                "source": source_id,
                "field": field,
                "error": kind,
            }
        )
        raise ModelError(ModelErrorCode.RESPONSE)

    try:
        plan = _PlanSelection.model_validate_json(arguments)
    except ValidationError as error:
        for item in error.errors(
            include_input=False, include_context=False, include_url=False
        ):
            field = item["loc"][0] if item["loc"] else "arguments"
            record(
                {
                    "event": "plan_rejected",
                    "source": source_id,
                    "field": field
                    if field in _PlanSelection.model_fields
                    else "arguments",
                    "error": item["type"],
                }
            )
        raise ModelError(ModelErrorCode.RESPONSE) from None
    if plan.metric not in registry.metrics:
        reject("metric", "unregistered_metric_id")
    if plan.dimension is None and plan.analysis_type == "breakdown":
        reject("dimension", "dimension_required")
    if plan.dimension is not None:
        dimension = registry.dimensions.get(plan.dimension)
        if not dimension or registry.metrics[plan.metric].fact not in dimension.fields:
            reject("dimension", "dimension_not_available_for_metric")
        if plan.analysis_type == "total":
            reject("dimension", "dimension_not_allowed_for_total")
    end = _REFERENCE.replace(day=1)
    if plan.window_end_exclusive != end:
        reject("window_end_exclusive", "not_end_of_latest_complete_month")
    if plan.window_start not in {shift_month(end, -months) for months in (1, 2, 3)}:
        reject("window_start", "outside_supported_complete_months")
    if not registry.coverage.start <= plan.window_start < end <= registry.coverage.end:
        reject("window_start", "outside_source_coverage")
    return plan


def run_decision_cases(
    model: Model, fixtures: Path, record: Callable[[dict], None] = lambda _: None
) -> list[dict]:
    results = []
    with TemporaryDirectory(prefix="datapilot-provider-decisions-") as directory:
        for (
            source_id,
            question,
            expected_metric,
            expected_months,
            expected,
        ) in _DECISIONS:
            registry = load_registry(source_id)
            schema = _PlanSelection.model_json_schema()
            schema["properties"]["metric"]["enum"] = list(registry.metrics)
            schema["properties"]["dimension"]["anyOf"][0]["enum"] = list(
                registry.dimensions
            )
            record({"event": "plan_requested", "source": source_id})
            reply = model.complete(
                ModelInput(
                    question,
                    _REFERENCE.isoformat(),
                    business_scope={
                        key: item.label for key, item in registry.metrics.items()
                    },
                    system_prompt=(
                        "Call select_plan once. Choose an exact metric ID from the schema and an "
                        "analysis type. Use the analysis_date to compute the complete calendar "
                        "months requested. Return ISO dates with an inclusive start and exclusive "
                        "end. Use null for dimension when the question asks for a total."
                    ),
                ),
                (
                    ToolDefinition(
                        "select_plan",
                        "Select the business metric, analysis type, calendar window and grouping.",
                        schema,
                    ),
                ),
            )
            if reply.call.name != "select_plan":
                record(
                    {
                        "event": "plan_rejected",
                        "source": source_id,
                        "field": "name",
                        "error": "unexpected_tool",
                    }
                )
                raise ModelError(ModelErrorCode.RESPONSE)
            plan = _validate_selection(reply.call.arguments, registry, record)
            record(
                {
                    "event": "plan_validated",
                    "source": source_id,
                    "plan": plan.model_dump(mode="json"),
                }
            )
            study = Study(
                plan=QueryPlan(
                    metric=plan.metric,
                    as_of=_REFERENCE,
                    window=Window(
                        start=plan.window_start,
                        end=plan.window_end_exclusive,
                    ),
                ),
                breakdown=plan.dimension,
                compare="none",
            )
            source = DEMO_SOURCES[source_id].load(
                fixtures, Path(directory) / f"{source_id}.duckdb"
            )
            with DuckDBEngine([source]) as engine:
                state = run_study(
                    engine,
                    registry,
                    study,
                    question,
                    model=model,
                    limits=AgentLimits(max_model_retries=0),
                )
            report = state["report"]
            evidence = (
                [result.raw.evidence for _, result in report.analysis.components]
                if report
                else []
            )
            claims_verified = bool(
                report
                and report.claims
                and all(
                    report.verify_claim(claim, claim.display) for claim in report.claims
                )
            )
            end = _REFERENCE.replace(day=1)
            results.append(
                {
                    "source": source_id,
                    "selected_metric": plan.metric,
                    "plan": plan.model_dump(mode="json"),
                    "query_ids": [item.query_id for item in evidence],
                    "query_evidence": [
                        {
                            "query_id": item.query_id,
                            "snapshot_id": item.snapshot_id,
                            "status": item.status,
                            "sql_sha256": item.executed_sql_sha256,
                        }
                        for item in evidence
                    ],
                    "status": state["status"],
                    "reason": state["termination_reason"],
                    "claims_verified": claims_verified,
                    "currency": registry.metrics[plan.metric].unit,
                    "actual": str(report.analysis.total) if report else None,
                    "passed": bool(
                        report
                        and claims_verified
                        and evidence
                        and plan.metric == expected_metric
                        and plan.analysis_type == "total"
                        and plan.window_start == shift_month(end, -expected_months)
                        and plan.window_end_exclusive == end
                        and report.analysis.total == expected
                    ),
                }
            )
            record({"event": "decision_finished", **results[-1]})
            if not results[-1]["passed"]:
                break
    return results


def run_suite(
    settings: ModelSettings,
    audit: Path,
    *,
    decisions_only: bool = False,
    transport: BaseTransport | None = None,
) -> bool:
    if settings.model != "deepseek-flash" or settings.provider != "deepseek":
        raise ModelError(ModelErrorCode.CONFIG)
    with os.fdopen(
        os.open(audit, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w"
    ) as log:

        def record(event):
            log.write(
                json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n"
            )
            log.flush()
            os.fsync(log.fileno())

        guard = VerificationBudget(record, decisions_only=decisions_only)
        record(
            {
                "event": "start",
                "provider": "deepseek",
                "model": settings.model,
                "decisions_only": decisions_only,
            }
        )
        passed = False
        for phase, (count, output, _reserve, _cost) in PHASES.items():
            if decisions_only and phase != "decisions":
                continue
            if not decisions_only and phase != "smoke":
                guard.select(phase)
            http_client = DefaultHttpxClient(
                follow_redirects=False,
                trust_env=False,
                transport=transport,
                event_hooks={"request": [guard.before], "response": [guard.after]},
            )
            client = OpenAI(
                api_key=settings.api_key, http_client=http_client, max_retries=0
            )
            model = OpenAICompatibleModel(
                replace(settings, max_output_tokens=output),
                client=client,
                max_requests=count,
            )
            result = {"phase": phase}
            try:
                if phase == "smoke":
                    passed = model.smoke()
                else:
                    cases = (
                        run_agent_cases(model, Path("tests/fixtures/retail_gold"))
                        if phase == "agent"
                        else run_decision_cases(model, Path("tests/fixtures"), record)
                    )
                    result["cases"] = cases
                    passed = len(cases) == (3 if phase == "agent" else 2) and all(
                        case["passed"] for case in cases
                    )
                passed = (
                    passed
                    and not guard.failed
                    and not guard.pending
                    and guard.phase_attempts == count
                )
            except (ModelError, EngineError, ValueError) as error:
                passed = False
                result["error"] = (
                    str(error.code)
                    if isinstance(error, (ModelError, EngineError))
                    else "invalid_plan"
                )
            finally:
                model.close()
            record({"event": "phase_finished", "passed": passed, **result})
            if not passed:
                break
        record(
            {
                "event": "finished",
                "passed": passed,
                "requests_attempted": guard.attempts,
                "usage_complete": not guard.pending,
                "input_tokens_reported": guard.input_tokens,
                "output_tokens_reported": guard.output_tokens,
                "estimated_usd": str(guard.cost),
            }
        )
        return passed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "phase", choices=("smoke", "agent", "decisions", "suite", "decisions_retest")
    )
    parser.add_argument("--allow-paid", action="store_true")
    parser.add_argument("--max-requests", type=int)
    parser.add_argument("--max-output-tokens", type=int)
    parser.add_argument("--audit", type=Path)
    args = parser.parse_args()
    if not args.allow_paid:
        parser.error("Explicit approval is required before sending a paid request.")
    if args.phase in {"suite", "decisions_retest"}:
        if (
            args.audit is None
            or args.max_requests is not None
            or args.max_output_tokens is not None
        ):
            parser.error(
                "Suite requires a new --audit file and uses fixed approved budgets."
            )
        try:
            settings = ModelSettings.from_env(provider="deepseek")
            passed = run_suite(
                settings, args.audit, decisions_only=args.phase == "decisions_retest"
            )
        except ModelError:
            parser.error(
                "Set DEEPSEEK_API_KEY and the approved Flash model and endpoint."
            )
        except FileExistsError:
            parser.error(
                "Verification audit exists. Inspect its checkpoint before any repeat."
            )
        raise SystemExit(0 if passed else 1)
    if args.max_requests is None or args.max_output_tokens is None:
        parser.error(
            "--max-requests and --max-output-tokens are required in standalone mode."
        )
    if args.phase == "smoke" and (
        args.max_requests != 1 or not 1 <= args.max_output_tokens <= 32
    ):
        parser.error("Smoke requires exactly one request and at most 32 output tokens.")
    if args.phase != "smoke" and (
        not 1 <= args.max_requests <= 12 or not 1 <= args.max_output_tokens <= 512
    ):
        parser.error(
            "Agent supports 1–12 requests and up to 512 output tokens per request."
        )
    try:
        settings = replace(
            ModelSettings.from_env(provider="deepseek"),
            max_output_tokens=args.max_output_tokens,
        )
    except ModelError:
        parser.error(
            "Set DEEPSEEK_API_KEY and use the documented DeepSeek model and endpoint."
        )

    model = OpenAICompatibleModel(settings, max_requests=args.max_requests)
    result = {
        "phase": args.phase,
        "endpoint": DEEPSEEK_BASE_URL,
        "model": settings.model,
    }
    try:
        if args.phase == "smoke":
            result["passed"] = model.smoke() and bool(model.usage)
        elif args.phase == "agent":
            cases = run_agent_cases(model, Path("tests/fixtures/retail_gold"))
            result["cases"] = cases
            result["passed"] = len(cases) == 3 and all(case["passed"] for case in cases)
        else:
            cases = run_decision_cases(model, Path("tests/fixtures"))
            result["cases"] = cases
            result["passed"] = len(cases) == len(_DECISIONS) and all(
                case["passed"] for case in cases
            )
    except (ModelError, EngineError) as error:
        result.update(passed=False, error_code=error.code)
    except (SemanticError, ValueError):
        result.update(passed=False, error_code="unverified_study")
    finally:
        model.close()
    result.update(usage_summary(model, settings.model))
    if (
        result["passed"]
        and result["requests_with_usage"] != result["requests_attempted"]
    ):
        result.update(passed=False, error_code="usage_missing")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["passed"] else 1)


if __name__ == "__main__":
    main()
