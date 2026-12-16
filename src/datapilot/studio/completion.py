"""Completion and reporting contracts for the governed analyst."""

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import Field

from datapilot.semantic.registry import Definition, Identifier
from datapilot.studio.specs import FieldRef, StudioError, Text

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
        "comparison_kind": "yoy"
        if re.search(r"同比|year.over.year", question, re.I)
        else None,
    }


def explicit_metrics(question, catalog):
    """Match registered names literally. Interpretation of synonyms stays model-owned."""
    return {
        key
        for key, spec in catalog.items()
        if key in question or spec["label"] in question
    }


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
        item = requirements[int(name.rsplit("_", 1)[1]) - 1]
        if item["when"] == "decline" and decline_basis(item, tasks) is None:
            item = item | {"kind": "compare", "dimensions": [], "when": "always"}
        if item not in pending:
            pending.append(item)
    return pending


def completion_check(requirements, tasks, goal):
    missing = []
    satisfied = []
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
        match = next((task for task in tasks if task_matches(requirement, task)), None)
        if match is None or (index > 0 and goal["follow_up"] and not match["basis"]):
            missing.append(name)
        else:
            satisfied.append(match["id"])
    if not requirements:
        missing.append("declared_plan")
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
