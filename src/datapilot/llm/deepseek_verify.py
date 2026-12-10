"""Explicitly opted-in real API verification using only the retail gold fixture."""

import argparse
import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import BaseModel, ConfigDict, Field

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
from datapilot.llm.models import (
    Model,
    ModelError,
    ModelErrorCode,
    ModelInput,
    ModelReply,
    ToolDefinition,
)
from datapilot.semantic.analytics import Study, shift_month
from datapilot.semantic.registry import QueryPlan, SemanticError, Window, load_registry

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
        return self.model.complete(replace(context, system_prompt=prompt), tools)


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
            state = run_study(engine, registry, study, _STUDY, model=model)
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
    metric: str
    months: int = Field(ge=1, le=3)


def run_decision_cases(model: Model, fixtures: Path) -> list[dict]:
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
            reply = model.complete(
                ModelInput(
                    question,
                    _REFERENCE.isoformat(),
                    business_scope={
                        key: item.label for key, item in registry.metrics.items()
                    },
                    system_prompt="Select a registered metric and the number of complete months using select_plan.",
                ),
                (
                    ToolDefinition(
                        "select_plan",
                        "Select the metric and period.",
                        _PlanSelection.model_json_schema(),
                    ),
                ),
            )
            if reply.call.name != "select_plan":
                raise ModelError(ModelErrorCode.RESPONSE)
            plan = _PlanSelection.model_validate_json(reply.call.arguments)
            if plan.metric not in registry.metrics:
                raise ModelError(ModelErrorCode.RESPONSE)
            end = _REFERENCE.replace(day=1)
            study = Study(
                plan=QueryPlan(
                    metric=plan.metric,
                    as_of=_REFERENCE,
                    window=Window(
                        start=shift_month(end, -plan.months),
                        end=end,
                    ),
                )
            )
            source = DEMO_SOURCES[source_id].load(
                fixtures, Path(directory) / f"{source_id}.duckdb"
            )
            with DuckDBEngine([source]) as engine:
                state = run_study(engine, registry, study, question, model=model)
            report = state["report"]
            results.append(
                {
                    "source": source_id,
                    "selected_metric": plan.metric,
                    "selected_months": plan.months,
                    "query_ids": [
                        result.raw.evidence.query_id
                        for _, result in report.analysis.components
                    ]
                    if report
                    else [],
                    "actual": str(report.analysis.total) if report else None,
                    "passed": bool(
                        report
                        and plan.metric == expected_metric
                        and plan.months == expected_months
                        and report.analysis.total == expected
                        and all(
                            report.verify_claim(claim, claim.display)
                            for claim in report.claims
                        )
                    ),
                }
            )
            if not results[-1]["passed"]:
                break
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("smoke", "agent", "decisions"))
    parser.add_argument("--allow-paid", action="store_true")
    parser.add_argument("--max-requests", type=int, required=True)
    parser.add_argument("--max-output-tokens", type=int, required=True)
    args = parser.parse_args()
    if not args.allow_paid:
        parser.error("Explicit approval is required before sending a paid request.")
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
