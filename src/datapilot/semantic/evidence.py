from dataclasses import dataclass
from fractions import Fraction
from typing import Literal
from uuid import uuid4

from datapilot.engine.models import Engine, EngineError, QueryResult
from datapilot.semantic.analytics import Analysis, Study, build_study_plans, summarize
from datapilot.semantic.query import compile_query, metric_result
from datapilot.semantic.registry import MetricRegistry, SemanticError


def format_value(value: Fraction | None, unit: str) -> str:
    """Render an exact rational using half-up rounding, at publication only."""
    if value is None:
        return "不可计算"
    places = 0 if unit == "count" and value.denominator == 1 else 2
    scale = 10**places
    rounded, remainder = divmod(abs(value.numerator) * scale, value.denominator)
    rounded += 2 * remainder >= value.denominator
    whole, decimal = divmod(rounded, scale)
    sign = "-" if value < 0 and rounded else ""
    number = f"{sign}{whole}.{decimal:02d}" if places else f"{sign}{whole}"
    if unit == "percent":
        return f"{number}%"
    return f"{number} {unit}" if unit != "count" else number


@dataclass(frozen=True)
class Claim:
    key: tuple[str, ...]
    value: Fraction | None
    unit: str
    kind: Literal["verified_fact", "deterministic"]
    query_ids: tuple[str, ...]

    @property
    def display(self) -> str:
        return format_value(self.value, self.unit)


@dataclass(frozen=True)
class VerifiedReport:
    evidence_id: str
    analysis: Analysis
    claims: tuple[Claim, ...]

    def verify_claim(self, claim: Claim, display: str) -> bool:
        return (
            claim in _claims(self.analysis)
            and claim.display == display
            and bool(claim.query_ids)
        )


class EvidenceRun:
    """In-process ledger of results acquired directly from the trusted Engine."""

    def __init__(self, engine: Engine, registry: MetricRegistry, study: Study):
        self._schema = engine.inspect_schema(registry.source_id)
        self._study = study.model_copy(deep=True)
        plans = build_study_plans(self._study, registry)
        self._queries = {
            role: compile_query(registry, self._schema, plan)
            for role, plan in plans.items()
        }
        self._results: dict[str, QueryResult] = {}
        ids = set()
        for role, query in self._queries.items():
            result = engine.execute_readonly(query.request)
            if result.evidence.error is not None:
                error = result.evidence.error
                raise EngineError(error.code, error.message)
            metric_result(query, result)
            query_id = result.evidence.query_id
            if (
                query_id in ids
                or len(query_id) != 32
                or any(c not in "0123456789abcdef" for c in query_id)
            ):
                raise SemanticError(
                    "Invalid or duplicate query ID in this analysis run."
                )
            ids.add(query_id)
            self._results[role] = result
        self._id = uuid4().hex

    def analysis(self) -> Analysis:
        components = tuple(
            (role, metric_result(query, self._results[role]))
            for role, query in self._queries.items()
        )
        return summarize(self._study, components)

    def verify(self, candidate: Analysis) -> VerifiedReport:
        if any(
            self._results.get(role) is not result.raw
            for role, result in candidate.components
        ):
            raise SemanticError("Analysis refers to evidence outside this run.")
        authoritative = self.analysis()
        if candidate != authoritative:
            raise SemanticError(
                "Analysis conflicts with the registered metric, period or result."
            )
        return VerifiedReport(self._id, authoritative, _claims(authoritative))


def _claims(analysis: Analysis) -> tuple[Claim, ...]:
    components = dict(analysis.components)
    unit = components["total"].query.metric.unit
    result = []

    def add(key, value, *, roles, kind="verified_fact", value_unit=unit):
        ids = tuple(components[role].raw.evidence.query_id for role in roles)
        result.append(Claim(key, value, value_unit, kind, ids))

    add(("total",), analysis.total, roles=("total",))
    for date, value in analysis.trend:
        add(("trend", date), value, roles=("trend",))
    for dimension, value in analysis.breakdown:
        add(("breakdown", dimension), value, roles=("breakdown",))
    if analysis.comparison:
        comparison = analysis.comparison
        add(("comparison", "current"), comparison.current, roles=("current",))
        add(("comparison", "baseline"), comparison.baseline, roles=("baseline",))
        roles = ("current", "baseline")
        add(
            ("comparison", "change"),
            comparison.change,
            roles=roles,
            kind="deterministic",
        )
        add(
            ("comparison", "percent"),
            comparison.percent,
            roles=roles,
            kind="deterministic",
            value_unit="percent",
        )
    for contributor in analysis.contribution:
        roles = ("current_groups", "baseline_groups", "current", "baseline")
        add(
            ("contribution", contributor.label),
            contributor.change,
            roles=roles,
            kind="deterministic",
        )
        add(
            ("contribution_share", contributor.label),
            contributor.share,
            roles=roles,
            kind="deterministic",
            value_unit="percent",
        )
    return tuple(result)


def run_verified(
    engine: Engine, registry: MetricRegistry, study: Study
) -> VerifiedReport:
    run = EvidenceRun(engine, registry, study)
    return run.verify(run.analysis())


_LIMITATIONS = {
    "base_outside_coverage": "数据源不覆盖所选基期。",
    "missing_or_zero_base": "缺少当期或基期值，或基期为零，无法计算变化率。",
    "non_additive_metric": "该指标需在目标粒度重新聚合，未发布贡献度。",
    "no_data": "所选范围没有可计算的聚合值。",
}


def limitation_text(code: str) -> str:
    return _LIMITATIONS[code]


def _text(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("|", "&#124;")
        .replace("\n", " ")
        .replace("\r", " ")
    )


def markdown_report(report: VerifiedReport) -> str:
    analysis = report.analysis
    if report.claims != _claims(analysis):
        raise SemanticError("Report contains conflicting or missing claims.")
    plan = analysis.study.plan
    metric = analysis.components[0][1].query.metric
    lines = [
        f"# {_text(metric.label)}分析报告",
        "",
        f"证据 ID `{report.evidence_id}`，指标 `{plan.metric}` v{metric.version}。",
        f"统计区间 `[{plan.window.start}, {plan.window.end})`，参考日 `{plan.as_of}`。",
        "",
        "| 声明 | 结果 | 类型 | Query ID |",
        "|---|---:|---|---|",
    ]
    for claim in report.claims:
        label = "/".join(map(_text, claim.key))
        lines.append(
            f"| {label} | {claim.display} | {claim.kind} | {', '.join(claim.query_ids)} |"
        )
    lines.extend(["", "## 查询证据", ""])
    for role, result in analysis.components:
        evidence = result.raw.evidence
        period = result.query.plan.window
        lines.append(
            f"- {role} `{evidence.query_id}`，源 `{evidence.source_id}`，"
            f"快照 `{evidence.snapshot_id}`，统计区间 `[{period.start}, {period.end})`，"
            f"执行指纹 `{evidence.executed_sql_sha256}`。"
        )
    lines.extend(
        ["", "## 限制", "", "- 数值取自查询或确定性计算。变化与贡献属于描述性统计。"]
    )
    lines.extend(f"- {limitation_text(code)}" for code in analysis.limitations)
    lines.extend(["- 模型解释及未验证的商业假设未作为事实发布。", ""])
    return "\n".join(lines)
