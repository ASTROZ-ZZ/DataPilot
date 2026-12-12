"""Run-scoped facts from the existing verified-query boundary."""

import re
from copy import deepcopy
from decimal import Decimal, localcontext
from fractions import Fraction

from datapilot.llm.models import ToolDefinition
from datapilot.studio.specs import StudioError


def register_fact(run_id, task, result):
    request = task["request"]
    required = ("source", "snapshot", "window", "metric", "metric_version")
    if (
        result.get("status") != "ok"
        or any(row.get("value") is None for row in result.get("rows", []))
        or any(result[key] != request[key] for key in required)
        or not result["evidence"]
        or any(
            item["source_id"] != request["source"]
            or item["snapshot_id"] != request["snapshot"]
            for item in result["evidence"]
        )
    ):
        raise StudioError("unverified_evidence", "Unexpected scope for verified fact.")
    rows = deepcopy(result["rows"])
    derived = []
    for index, row in enumerate(rows):
        if "baseline" not in row:
            continue
        before, after = row["baseline"], row.get("value")
        difference = (
            Fraction(after) - Fraction(before) if None not in (before, after) else None
        )
        rate = (
            100 * difference / abs(Fraction(before))
            if difference is not None and Fraction(before)
            else None
        )
        derived.append(
            {
                "row": index,
                "source_values": ["baseline", "value"],
                "change": str(difference) if difference is not None else None,
                "relative_percent": str(rate) if rate is not None else None,
                "denominator": "absolute_baseline",
                "undefined": "missing_operand"
                if difference is None
                else ("zero_baseline" if rate is None else None),
            }
        )
    return {
        **({"scope": result["scope"]} if "scope" in result else {}),
        "fact_id": f"fact_{run_id[:16]}_{task['id'].removeprefix('task_')}",
        "run_id": run_id,
        "task_id": task["id"],
        **{key: result[key] for key in required},
        "comparison_window": result["comparison_window"],
        "unit": result["unit"],
        "dimensions": request["dimensions"],
        "rows": rows,
        "derived": derived,
        "evidence": result["evidence"],
        "query_ids": [item["query_id"] for item in result["evidence"]],
    }


def scoped_facts(facts, *, run_id, source, snapshot):
    return {
        fact["fact_id"]: fact
        for fact in facts
        if fact.get("run_id") == run_id
        and fact["source"] == source
        and fact["snapshot"] == snapshot
        and fact["evidence"]
        and all(
            row["source_id"] == source and row["snapshot_id"] == snapshot
            for row in fact["evidence"]
        )
    }


def reference_tool(tool, fact_ids, *, single_followup=False, metric_ids=None):
    schema = deepcopy(tool.parameters)

    def visit(node):
        props = node.get("properties", {})
        if "basis" in props:
            if single_followup:
                del props["basis"]
            else:
                props["basis"]["items"] = {"type": "string", "enum": list(fact_ids)}
                props["basis"].pop("default", None)
                props["basis"]["minItems"] = 1
                if "basis" not in node.setdefault("required", []):
                    node["required"].append("basis")
        if metric_ids is not None and "monitoring" in props:
            props["monitoring"] = {"type": "string", "enum": list(metric_ids)}
        for definition in node.get("$defs", {}).values():
            visit(definition)

    visit(schema)
    return ToolDefinition(tool.name, tool.description, schema)


def resolve_facts(references, available):
    if not references or not set(references) <= available.keys():
        raise StudioError(
            "unverified_evidence", "Use only current authorized fact IDs."
        )
    return list(dict.fromkeys(available[key]["task_id"] for key in references))


_PLACEHOLDER = re.compile(r"\{\{(fact_[0-9a-f]{16}_[1-8])\}\}")
_UNSUPPORTED = re.compile(
    r"已证实.*(?:导致|造成)|证明了.*(?:导致|造成)|必然导致|保证(?:收益|回报|增长)|"
    r"(?:预计|承诺|保证).{0,8}(?:获利|收益|营收增长|节省成本)|guarantees|proves causation|"
    r"[零一二三四五六七八九十百千万亿两]+\s*(?:个百分点|元|美元|倍)|百分之[零一二三四五六七八九十百千万亿两]+",
    re.I,
)


def _number(value, unit):
    if value is None:
        return "未定义"
    val = Fraction(value)
    if val.denominator == 1:
        text = str(val.numerator)
    else:
        with localcontext() as ctx:
            ctx.prec = 42
            text = "约 " + format(
                Decimal(val.numerator) / Decimal(val.denominator), ".2f"
            )
    return text + (
        "%" if unit == "%" else f" {unit}" if unit and unit != "count" else ""
    )


def _fact_text(fact, label):
    unit = fact["unit"]
    derived = {item["row"]: item for item in fact["derived"]}
    rows = []
    for index, row in enumerate(fact["rows"]):
        key = " / ".join(map(str, row["key"])) if row["key"] != ["total"] else "总体"
        value = _number(row.get("value"), unit)
        if "baseline" in row:
            detail = derived[index]
            value = (
                f"{_number(row['baseline'], unit)} → {value}"
                f"（变化 {_number(detail['change'], '个百分点' if unit == '%' else unit)}"
                f"，相对变化 {_number(detail['relative_percent'], '%')}）"
            )
        rows.append(f"{key} {value}")
    return f"{label} · " + "；".join(rows)


class ReportFieldError(StudioError):
    def __init__(self, code, field, message):
        super().__init__(code, message)
        self.field = field


def _escape(value):
    return re.sub(r"([\`*_{}\[\]<>|])", r"\", value)


def render_strategy(proposal, available, metric_labels):
    required = set(available)
    used = set()
    numbers = {
        key: _fact_text(fact, metric_labels.get(fact["metric"], "事件分析"))
        for key, fact in available.items()
    }
    markers = {key: f"［证据 {index}］" for index, key in enumerate(available, 1)}

    def safe(text, field, basis=()):
        refs = set(basis)
        found = set(_PLACEHOLDER.findall(text))
        if not found <= refs or not refs <= required:
            raise ReportFieldError(
                "report_references",
                field,
                "Reference only facts selected for this statement.",
            )
        narrative = _PLACEHOLDER.sub("", text)
        if any(ch.isdecimal() for ch in narrative):
            raise ReportFieldError(
                "report_numeric_text", field, "Use cited placeholders for numbers."
            )
        if _UNSUPPORTED.search(narrative):
            raise ReportFieldError(
                "report_causal_claim",
                field,
                "No unsupported figures, returns or causal claims.",
            )
        used.update(refs)
        rendered = _PLACEHOLDER.sub(lambda hit: numbers[hit[1]], text)
        footnotes = "".join(markers[key] for key in dict.fromkeys(basis))
        # Display model/fixture content as text within the Markdown document.
        return re.sub(r"([\\`*_{}\[\]<>|])", r"\\\1", rendered) + footnotes

    lines = ["## 已验证数据事实"]
    for key, fact in available.items():
        window = fact["window"]
        scope = f"本期 {window['start']} 至 {window['end']}（不含结束日）"
        if compare := fact["comparison_window"]:
            scope += f"，基期 {compare['start']} 至 {compare['end']}（不含结束日）"
        query_links = "、".join(f"`{query_id}`" for query_id in fact["query_ids"])
        lines.append(
            f"- {markers[key]} {_escape(numbers[key])}。{scope}。查询 {query_links}。"
        )
    lines.extend(
        (
            "",
            "## 经营发现与判断",
            f"- **发现** {safe(proposal.issue.text, 'issue.text', proposal.issue.basis)}",
            f"- **判断** {safe(proposal.judgment.text, 'judgment.text', proposal.judgment.basis)}",
            "",
            "## 待验证假设",
            safe(proposal.hypothesis, "hypothesis"),
            "",
            "## 建议行动",
        )
    )
    priorities = {"high": "高", "medium": "中", "low": "低"}
    for index, item in enumerate(proposal.actions):
        field = f"actions[{index}]"
        if item.monitoring not in metric_labels:
            raise ReportFieldError(
                "report_monitoring",
                f"{field}.monitoring",
                "Use an authorized monitoring metric.",
            )
        lines.append(
            f"- **{priorities[item.priority]}优先级** {safe(item.action, field + '.action', item.basis)}"
            f"。负责人 {safe(item.owner, field + '.owner')}。频率 {safe(item.cadence, field + '.cadence')}。监控指标 {_escape(metric_labels[item.monitoring])}。"
        )
    if used != required:
        raise StudioError(
            "report_references",
            "Cite each required fact across findings, judgment or actions.",
        )
    lines.extend(
        (
            "",
            "## 数据和证据限制",
            *(
                [
                    "- 部分事实的数据覆盖未声明，数值仅表示已提供记录的观察结果，不能证明期间数据完整。"
                ]
                if any(
                    "unknown"
                    in fact.get("scope", {}).get("coverage_status", {}).values()
                    for fact in available.values()
                )
                else []
            ),
            *(
                f"- {safe(item, f'missing_data[{index}]')}"
                for index, item in enumerate(proposal.missing_data)
            ),
            "- 描述性比较只能定位需核查的现象。行动由负责人审核。",
        )
    )
    return proposal.model_dump(mode="json") | {
        "hypothesis_status": "unresolved",
        "markdown": "\n".join(lines),
    }
