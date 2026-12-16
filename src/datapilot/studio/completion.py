"""Completion and reporting contracts for the governed analyst."""

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import Field

from datapilot.semantic.analytics import shift_month
from datapilot.semantic.registry import Definition, Identifier
from datapilot.studio.specs import FieldRef, StudioError, Text, WindowSpec

AnalysisKind = Literal[
    "kpi",
    "trend",
    "breakdown",
    "compare",
    "dimension_compare",
    "contribution",
    "rank",
    "anomaly",
    "funnel",
    "retention",
]
COMPARISONS = {"compare", "dimension_compare", "contribution", "anomaly"}
_OVERALL_KINDS = {"kpi", "compare", "trend", "anomaly", "funnel", "retention"}
_DIMENSIONAL_KINDS = {"breakdown", "dimension_compare", "contribution", "rank"}
_NO_DIM_KINDS = {"kpi", "compare", "anomaly", "retention"}
_ABSENT_METRIC_CONCEPTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("净利润", ("净利", "net_profit", "profit")),
    ("毛利润", ("毛利", "gross_profit", "margin")),
    ("利润率", ("利润率", "margin", "profit_rate")),
    ("利润", ("利润", "profit", "margin")),
    ("投资回报率", ("roi", "回报率", "return_on_investment")),
    ("ROI", ("roi", "回报率")),
    ("退款率", ("退款率", "refund_rate", "refund")),
    ("退款金额", ("退款", "refund")),
    ("平台净收入", ("平台净收入", "net_income", "platform_net")),
    ("复购率", ("复购", "repurchase", "repeat")),
)


@dataclass(frozen=True)
class CompletionBudget:
    model_requests: int = 6

    def __post_init__(self):
        if not 5 <= self.model_requests <= 10:
            raise ValueError("Completion requires a model budget of 5–10 requests.")

    @property
    def exploration(self):
        return self.model_requests - 2


class RequiredAnalysis(Definition):
    kind: AnalysisKind
    metric: Identifier | None = None
    dimensions: tuple[FieldRef, ...] = Field(default=(), max_length=2)
    comparison: Literal["mom", "yoy"] = "mom"
    grain: Literal["day", "week", "month"] = "month"
    when: Literal["always", "decline"] = "always"


class Issue(Definition):
    text: Text
    basis: tuple[Identifier, ...] = Field(min_length=1, max_length=4)


class ReportAction(Definition):
    action: Text
    owner: Text
    cadence: Text
    priority: Literal["high", "medium", "low"]
    monitoring: Identifier
    basis: tuple[Identifier, ...] = Field(min_length=1, max_length=4)


class CompletedStrategy(Definition):
    issue: Issue
    judgment: Issue
    hypothesis: Text
    missing_data: tuple[Text, ...] = Field(min_length=1, max_length=3)
    actions: tuple[ReportAction, ...] = Field(min_length=1, max_length=3)


def goal_checks(question):
    """Check explicit task language only; ambiguous intent remains model-planned."""
    return {
        "comparison": bool(
            re.search(
                r"同比|环比|上[个一]?[月期]|近一个月的变化|和.+比|与.+比|month.over.month|year.over.year",
                question,
                re.I,
            )
        ),
        "follow_up": bool(
            re.search(
                r"依据.{0,12}结果|若.{0,6}下滑|再(?:按|查|看|核对|比较|检查|定位)|随后|then",
                question,
                re.I,
            )
        ),
        "decline_only_followup": bool(
            re.search(
                r"若.{0,8}(?:下滑|下降|降低|减少)|如果.{0,8}(?:下滑|下降|降低|减少)|if.{0,12}decline",
                question,
                re.I,
            )
        ),
        "comparison_kind": "yoy"
        if re.search(r"同比|year.over.year", question, re.I)
        else None,
    }


def _ordered_literal_matches(question: str, catalog: dict) -> list[str]:
    tokens: list[tuple[str, str]] = []
    for key, spec in catalog.items():
        label = spec["label"] if isinstance(spec, dict) else spec.label
        tokens.append((label, key))
        tokens.append((key, key))
    tokens.sort(key=lambda pair: (-len(pair[0]), pair[1]))
    occupied: list[tuple[int, int]] = []
    hits: list[tuple[int, str]] = []
    for phrase, key in tokens:
        if not phrase:
            continue
        pos = 0
        while True:
            idx = question.find(phrase, pos)
            if idx == -1:
                break
            end = idx + len(phrase)
            if not any(not (end <= s or idx >= e) for s, e in occupied):
                occupied.append((idx, end))
                hits.append((idx, key))
                break
            pos = idx + 1
    hits.sort(key=lambda item: item[0])
    return list(dict.fromkeys(key for _, key in hits))


def explicit_metrics(question, catalog):
    """Match registered names literally (longest-first). Synonyms stay model-owned."""
    return set(_ordered_literal_matches(question, catalog))


def resolve_required_metrics(
    question: str,
    permitted: dict,
    host_required: tuple[str, ...] = (),
    all_registered: dict | None = None,
) -> tuple[str, ...]:
    """Identify authorized required metrics deterministically or raise clarification/permission_denied."""
    if not set(host_required) <= permitted.keys():
        raise StudioError(
            "permission_denied", "Required metric is outside authorized catalog."
        )
    if all_registered:
        reg_catalog = {
            k: {"label": (v[1].label if isinstance(v, tuple) else v["label"])}
            for k, v in all_registered.items()
        }
        reg_hits = set(_ordered_literal_matches(question, reg_catalog))
        unpermitted_hits = reg_hits - permitted.keys()
        if unpermitted_hits:
            permitted_labels = {v["label"] for v in permitted.values()}
            for bad_id in unpermitted_hits:
                bad_label = reg_catalog[bad_id]["label"]
                if bad_id in question or bad_label not in permitted_labels:
                    raise StudioError(
                        "permission_denied",
                        "Explicitly requested metric is outside authorized catalog.",
                    )

    by_label: dict[str, list[str]] = {}
    for key, spec in permitted.items():
        by_label.setdefault(spec["label"], []).append(key)
    for label, keys in by_label.items():
        if len(keys) > 1 and label in question and not (set(keys) & set(host_required)):
            stripped = question.replace(label, " ")
            if not any(
                re.search(rf"(?<![a-z0-9_]){re.escape(k)}(?![a-z0-9_])", stripped)
                for k in keys
            ):
                raise StudioError(
                    "clarification",
                    "Duplicate metric label requires explicit disambiguation.",
                )

    corpus_parts = [f"{k} {v['label']}" for k, v in permitted.items()]
    if all_registered:
        for k, v in all_registered.items():
            if k in permitted:
                spec_obj = v[1] if isinstance(v, tuple) else v
                desc = getattr(spec_obj, "description", "")
                corpus_parts.append(str(desc))
    corpus = " ".join(corpus_parts).casefold()
    lower_q = question.casefold()
    for concept, synonyms in _ABSENT_METRIC_CONCEPTS:
        if concept.casefold() in lower_q and not any(tok in corpus for tok in synonyms):
            raise StudioError(
                "clarification",
                f"Requested metric concept ({concept}) is not registered for this source.",
            )

    explicit_ordered = _ordered_literal_matches(question, permitted)
    return tuple(dict.fromkeys((*host_required, *explicit_ordered)))


def complete_plan_requirements(
    proposed: list[RequiredAnalysis],
    required_metric_ids: tuple[str, ...],
    goal: dict,
    window: WindowSpec,
    pinned_dimensions: dict[str, set[str]] | None = None,
) -> list[RequiredAnalysis]:
    """Deterministically normalize operator structure and retain all explicitly required metrics."""
    normalized: list[RequiredAnalysis] = []
    for item in proposed:
        if item.dimensions and pinned_dimensions and item.metric in pinned_dimensions:
            blocked = pinned_dimensions[item.metric]
            kept = tuple(d for d in item.dimensions if d not in blocked)
            if kept and kept != item.dimensions:
                item = item.model_copy(update={"dimensions": kept})
        if item.kind == "compare" and item.dimensions:
            item = item.model_copy(update={"kind": "dimension_compare"})
        elif item.kind in _NO_DIM_KINDS and item.dimensions:
            raise StudioError(
                "model_contract", "This overall operator does not accept dimensions."
            )
        elif item.kind in _DIMENSIONAL_KINDS and not item.dimensions:
            raise StudioError(
                "model_contract", "This dimensional operator requires dimensions."
            )
        normalized.append(item)

    is_complete_month = window.start.day == 1 and window.end == shift_month(
        window.start, 1
    )
    comp_choice = goal.get("comparison_kind") or next(
        (r.comparison for r in normalized if r.kind in COMPARISONS),
        "mom",
    )
    grain_choice = next(
        (r.grain for r in normalized if not r.dimensions),
        "month",
    )
    has_compare_plan = any(r.kind in COMPARISONS for r in normalized)
    if (goal.get("comparison") or has_compare_plan) and (
        is_complete_month
        or any(r.kind in COMPARISONS and not r.dimensions for r in normalized)
    ):
        overall_kind: AnalysisKind = "compare"
    else:
        overall_kind = next(
            (
                r.kind
                for r in normalized
                if not r.dimensions and r.kind in {"kpi", "trend", "anomaly"}
            ),
            "kpi",
        )

    def has_unconditional_overall(
        metric_id: str, items: list[RequiredAnalysis]
    ) -> bool:
        return any(
            r.metric == metric_id
            and not r.dimensions
            and r.when == "always"
            and r.kind in _OVERALL_KINDS
            for r in items
        )

    # Ensure every decline-conditioned item and every required metric has its unconditional overall task
    metrics_needing_overall = list(required_metric_ids)
    for item in normalized:
        if (
            item.when == "decline"
            and item.metric
            and item.metric not in metrics_needing_overall
        ):
            metrics_needing_overall.append(item.metric)

    synthesized_overalls: list[RequiredAnalysis] = []
    for metric_id in metrics_needing_overall:
        if not has_unconditional_overall(metric_id, normalized + synthesized_overalls):
            needed_kind: AnalysisKind = (
                "compare"
                if any(
                    r.metric == metric_id and r.when == "decline" for r in normalized
                )
                else overall_kind
            )
            synthesized_overalls.append(
                RequiredAnalysis(
                    kind=needed_kind,
                    metric=metric_id,
                    dimensions=(),
                    comparison=comp_choice,
                    grain=grain_choice,
                    when="always",
                )
            )

    existing_overalls = [
        r
        for r in normalized
        if not r.dimensions and r.when == "always" and r.kind in _OVERALL_KINDS
    ]
    followups = [
        r
        for r in normalized
        if not (not r.dimensions and r.when == "always" and r.kind in _OVERALL_KINDS)
    ]

    # Order: first existing overall (or synthesized required overall), then remaining required overalls, then followups
    ordered_overalls: list[RequiredAnalysis] = []
    if existing_overalls:
        ordered_overalls.append(existing_overalls[0])
    for syn in synthesized_overalls:
        if syn not in ordered_overalls:
            ordered_overalls.append(syn)
    for ext in existing_overalls[1:]:
        if ext not in ordered_overalls:
            ordered_overalls.append(ext)

    combined: list[RequiredAnalysis] = []
    seen_keys: set[tuple] = set()
    for item in (*ordered_overalls, *followups):
        key = (item.kind, item.metric, item.dimensions, item.grain, item.comparison)
        if key not in seen_keys:
            seen_keys.add(key)
            combined.append(item)

    if synthesized_overalls and len(combined) > 4:
        comp_Dims = {
            (r.metric, r.dimensions)
            for r in combined
            if r.kind in {"dimension_compare", "contribution"}
        }
        comp_Metrics = {
            r.metric for r in combined if r.kind == "compare" and not r.dimensions
        }
        combined = [
            r
            for r in combined
            if not (r.kind == "breakdown" and (r.metric, r.dimensions) in comp_Dims)
            and not (r.kind == "kpi" and not r.dimensions and r.metric in comp_Metrics)
        ]

    if len(combined) > 8:
        raise StudioError("tool_budget", "Required plan exceeds the 8-task budget.")
    return combined


def task_matches(requirement, task):
    result, request = task["result"], task["request"]
    if (
        result["status"] != "ok"
        or not result.get("evidence")
        or not result.get("rows")
        or any(row.get("value") is None for row in result["rows"])
        or result["window"] != request["window"]
        or result["source"] != request["source"]
        or result["snapshot"] != request["snapshot"]
        or result["metric_version"] != request["metric_version"]
    ):
        return False
    if any(
        request[key] != requirement[key] for key in ("kind", "metric", "dimensions")
    ):
        return False
    if request["kind"] == "trend" and request["grain"] != requirement["grain"]:
        return False
    if request["kind"] not in COMPARISONS:
        return True
    roles = {item.get("role") for item in result["evidence"]}
    return (
        request["comparison"] == requirement["comparison"]
        and result.get("comparison_window") is not None
        and {"baseline", "target"} <= roles
        and any(row.get("baseline") is not None for row in result["rows"])
    )


def decline_basis(requirement, tasks):
    """A conditional segment needs the same metric and comparison at total grain."""
    baseline = requirement | {"kind": "compare", "dimensions": [], "when": "always"}
    return next(
        (
            task
            for task in tasks
            if task_matches(baseline, task)
            and task["result"]["rows"][0].get("change") is not None
        ),
        None,
    )


def missing_analyses(requirements, tasks, missing):
    pending = []
    for name in missing:
        if name == "followup_analysis":
            marker = {"followup": "inspect_observed_facts_and_choose_segment_analysis"}
            if marker not in pending:
                pending.append(marker)
            continue
        if not name.startswith("requirement_"):
            continue
        item = requirements[int(name.rsplit("_", 1)[1]) - 1]
        if item["when"] == "decline" and decline_basis(item, tasks) is None:
            item = item | {"kind": "compare", "dimensions": [], "when": "always"}
        if item not in pending:
            pending.append(item)
    return pending


def completion_check(requirements, tasks, goal, *, followup_pending=False):
    missing = []
    satisfied = []
    baselined_metrics: set[str | None] = set()
    for index, requirement in enumerate(requirements):
        name = f"requirement_{index + 1}"
        if requirement["when"] == "decline":
            overall = decline_basis(requirement, tasks)
            if overall is None:
                missing.append(name)
                continue
            satisfied.append(overall["id"])
            if not overall["result"]["rows"][0]["change"].startswith("-"):
                continue
        is_initial_overall = (
            not requirement["dimensions"]
            and requirement["when"] == "always"
            and requirement["kind"] in _OVERALL_KINDS
            and requirement["metric"] not in baselined_metrics
        )
        if is_initial_overall:
            baselined_metrics.add(requirement["metric"])
        match = next((task for task in tasks if task_matches(requirement, task)), None)
        needs_basis = index > 0 and goal["follow_up"] and not is_initial_overall
        if match is None or (needs_basis and not match["basis"]):
            missing.append(name)
        else:
            satisfied.append(match["id"])
    if not requirements:
        missing.append("declared_plan")
    elif followup_pending:
        missing.append("followup_analysis")
    return {
        "ready": not missing,
        "missing": missing,
        "task_ids": list(dict.fromkeys(satisfied)),
    }


def validate_strategy(proposal, completion, metric_ids):
    expected = set(completion["task_ids"])
    references = [
        proposal.issue.basis,
        proposal.judgment.basis,
        *(item.basis for item in proposal.actions),
    ]
    if (
        any(not set(basis) <= expected for basis in references)
        or set().union(*map(set, references)) != expected
    ):
        raise StudioError(
            "report_references",
            "Cite authorized task IDs and cover every required task.",
        )
    if any(action.monitoring not in metric_ids for action in proposal.actions):
        raise StudioError(
            "report_monitoring", "Monitoring must be a registered authorized metric ID."
        )
    narratives = [
        proposal.issue.text,
        proposal.judgment.text,
        proposal.hypothesis,
        *proposal.missing_data,
    ]
    narratives.extend(
        text
        for action in proposal.actions
        for text in (action.action, action.owner, action.cadence)
    )
    if any(any(ch.isdecimal() for ch in text) for text in narratives):
        raise StudioError(
            "report_numeric_text", "Use task references for all numbers and dates."
        )
    if any(
        re.search(
            r"已证实.*(?:导致|造成)|证明了.*(?:导致|造成)|必然导致|guarantees|proves causation",
            text,
            re.I,
        )
        for text in narratives
    ):
        raise StudioError(
            "report_causal_claim",
            "A descriptive result cannot establish a causal claim.",
        )
    return proposal.model_dump(mode="json") | {"hypothesis_status": "unresolved"}
