from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from typing import Literal

from pydantic import model_validator

from datapilot.engine.models import Engine
from datapilot.semantic.query import MetricResult, query_metric
from datapilot.semantic.registry import (
    Definition,
    Identifier,
    MetricRegistry,
    QueryPlan,
    SemanticError,
    Window,
)


def shift_month(start: date, offset: int) -> date:
    year, month = divmod((start.year - 1) * 12 + start.month - 1 + offset, 12)
    if not 0 <= year < 9999:
        raise SemanticError("Month is outside the supported calendar.")
    return date(year + 1, month + 1, 1)


class Study(Definition):
    plan: QueryPlan
    breakdown: Identifier | None = None
    compare: Literal["mom", "yoy", "none"] = "mom"

    @model_validator(mode="after")
    def validate_period(self):
        plan = self.plan
        if plan.monthly or plan.dimension is not None:
            raise ValueError("Use a scalar plan as the analysis input.")
        window = plan.window
        if (
            window.start.day != 1
            or window.end.day != 1
            or window.end > plan.as_of.replace(day=1)
        ):
            raise ValueError("Analysis requires complete calendar months.")
        if (
            window.end.year - window.start.year
        ) * 12 + window.end.month - window.start.month > 24:
            raise ValueError("At most 24 monthly periods are supported.")
        return self


@dataclass(frozen=True)
class Comparison:
    current: Fraction | None
    baseline: Fraction | None
    change: Fraction | None
    percent: Fraction | None
    anomaly: bool


@dataclass(frozen=True)
class Contribution:
    label: str
    current: Fraction
    baseline: Fraction
    change: Fraction
    share: Fraction | None
    presence: Literal["new", "removed", "both"]


@dataclass(frozen=True)
class Analysis:
    study: Study
    components: tuple[tuple[str, MetricResult], ...]
    total: Fraction | None
    trend: tuple[tuple[str, Fraction | None], ...]
    breakdown: tuple[tuple[str, Fraction | None], ...]
    comparison: Comparison | None
    contribution: tuple[Contribution, ...]
    limitations: tuple[str, ...]


def compare_values(current: Fraction | None, baseline: Fraction | None) -> Comparison:
    delta = current - baseline if current is not None and baseline is not None else None
    percent = 100 * delta / abs(baseline) if delta is not None and baseline else None
    return Comparison(
        current,
        baseline,
        delta,
        percent,
        bool(percent is not None and abs(percent) >= 20),
    )


def contributions(
    current: dict[str, Fraction | None],
    baseline: dict[str, Fraction | None],
    change: Fraction,
) -> tuple[Contribution, ...]:
    values = []
    for label in sorted(current.keys() | baseline.keys()):
        now, before = current.get(label, Fraction(0)), baseline.get(label, Fraction(0))
        if now is None or before is None:
            raise SemanticError("A labeled aggregate is missing.")
        delta = now - before
        presence = (
            "new"
            if label not in baseline
            else "removed"
            if label not in current
            else "both"
        )
        values.append(
            Contribution(
                label,
                now,
                before,
                delta,
                100 * delta / change if change else None,
                presence,
            )
        )
    if sum(item.change for item in values) != change:
        raise SemanticError("Dimension contributions do not reconcile with the total.")
    return tuple(values)


def scalar(result: MetricResult) -> Fraction | None:
    return result.points[0].value(result.query.metric)


def group_values(result: MetricResult) -> dict[str, Fraction | None]:
    return {point.keys[0]: point.value(result.query.metric) for point in result.points}


def month_series(
    window: Window, groups: dict[str, Fraction | None], *, empty=None
) -> tuple[tuple[str, Fraction | None], ...]:
    month = window.start
    points = []
    while month < window.end:
        key = month.isoformat()
        points.append((key, groups.get(key, empty)))
        month = shift_month(month, 1)
    return tuple(points)


def comparison_windows(study: Study) -> tuple[Window, Window]:
    last_month = shift_month(study.plan.window.end, -1)
    previous = shift_month(last_month, -1 if study.compare == "mom" else -12)
    return (
        Window(start=last_month, end=study.plan.window.end),
        Window(start=previous, end=shift_month(previous, 1)),
    )


def summarize(
    study: Study, components: tuple[tuple[str, MetricResult], ...]
) -> Analysis:
    queries = dict(components)
    limitations = []
    total = scalar(queries["total"])
    trend_query = queries["trend"]
    # compile_query already enforces declared coverage. Only pure counts have a defined empty value.
    count_empty = (
        trend_query.query.metric.numerator.op == "distinct"
        and trend_query.query.metric.denominator is None
    )
    trend = month_series(
        study.plan.window,
        group_values(trend_query),
        empty=Fraction(0) if count_empty else None,
    )
    breakdown = (
        tuple(group_values(queries["breakdown"]).items())
        if "breakdown" in queries
        else ()
    )
    comparison = None
    contribution = ()
    if study.compare != "none" and "baseline" not in queries:
        limitations.append("base_outside_coverage")
    if "baseline" in queries:
        comparison = compare_values(
            scalar(queries["current"]), scalar(queries["baseline"])
        )
        if comparison.percent is None:
            limitations.append("missing_or_zero_base")
        if study.breakdown and not queries["total"].query.metric.additive:
            limitations.append("non_additive_metric")
        if "current_groups" in queries and comparison.change is not None:
            contribution = contributions(
                group_values(queries["current_groups"]),
                group_values(queries["baseline_groups"]),
                comparison.change,
            )
    if total is None:
        limitations.append("no_data")
    return Analysis(
        study,
        components,
        total,
        trend,
        breakdown,
        comparison,
        contribution,
        tuple(limitations),
    )


def build_study_plans(study: Study, registry: MetricRegistry) -> dict[str, QueryPlan]:
    plan = study.plan
    metric = registry.metrics.get(plan.metric)
    if metric is None:
        raise SemanticError("Unknown analysis metric.")
    plans = {"total": plan, "trend": plan.model_copy(update={"monthly": True})}
    if study.breakdown:
        plans["breakdown"] = plan.model_copy(update={"dimension": study.breakdown})
    if study.compare != "none":
        current, baseline = comparison_windows(study)
        if (
            registry.coverage.start <= baseline.start
            and baseline.end <= registry.coverage.end
        ):
            plans["current"] = plan.model_copy(update={"window": current})
            plans["baseline"] = plan.model_copy(update={"window": baseline})
            if study.breakdown and metric.additive:
                plans["current_groups"] = plans["current"].model_copy(
                    update={"dimension": study.breakdown}
                )
                plans["baseline_groups"] = plans["baseline"].model_copy(
                    update={"dimension": study.breakdown}
                )
    return plans


def analyze(engine: Engine, registry: MetricRegistry, study: Study) -> Analysis:
    components = tuple(
        (role, query_metric(engine, registry, plan))
        for role, plan in build_study_plans(study, registry).items()
    )
    return summarize(study, components)
