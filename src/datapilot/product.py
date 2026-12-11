"""Product presentation and disclosure rules for the shared analysis service."""

from dataclasses import dataclass, field
from datetime import date
from fractions import Fraction
from pathlib import Path

from datapilot.agent.state import AgentState
from datapilot.data.p5_nyc import SCOPE, query_local
from datapilot.engine.models import QueryStatus
from datapilot.llm.adapter import ModelSettings
from datapilot.llm.models import ModelError, ModelErrorCode
from datapilot.llm.product_budget import ProductLedger
from datapilot.llm.r1_planner import evaluate_r1
from datapilot.p5_evaluation import adapter
from datapilot.semantic.evidence import format_value, limitation_text, markdown_report
from datapilot.semantic.registry import load_registry

DEMO_REFERENCE = date(2025, 5, 15)
NYC_START, NYC_END = date(2025, 1, 1), date(2025, 2, 1)
PRODUCT_LEDGER = Path("logs/p5/budget.sqlite")
LIVE_EXAMPLES = {
    "retail_gold": "最近三个完整月的净营收是多少？",
    "rides_gold": "最近一个完整月的行程收入是多少？",
}
NYC_QUESTIONS = {
    "count": ("NYC 样本有多少条行程记录？", "行程记录数", "count"),
    "metered_fare": ("NYC 样本计价器车费合计是多少？", "计价器车费合计", "USD"),
    "recorded_charge": ("NYC 样本记录收费总额是多少？", "记录收费总额", "USD"),
    "average_charge": ("NYC 样本平均记录收费是多少？", "平均记录收费", "USD"),
    "daily": ("NYC 样本记录收费按日趋势如何？", "每日记录收费", "USD"),
    "platform_net_income": ("NYC 样本平台净收入是多少？", "平台净收入", "USD"),
}
NYC_JOBS = tuple(key for key in NYC_QUESTIONS if key != "platform_net_income")


class ProductError(ValueError):
    def __init__(self, code: str, message: str, http_status: int = 422):
        super().__init__(message)
        self.code = code
        self.http_status = http_status


@dataclass(frozen=True)
class ProductEvidence:
    role: str
    query_id: str
    status: str
    elapsed_ms: float
    snapshot_id: str
    sql_sha256: str


@dataclass
class ProductResult:
    agent_run_id: str | None
    metric: str
    metric_label: str
    metric_version: int
    start: date
    end: date
    result: dict[str, str]
    evidence: list[ProductEvidence]
    limitations: tuple[str, ...]
    status: str = "completed"
    state: AgentState | None = None
    points: list[tuple[str, Fraction]] = field(default_factory=list)
    citations: tuple[str, ...] = ()
    plan: dict = field(default_factory=dict)
    usage: dict = field(default_factory=dict)

    def markdown(self) -> str:
        if self.state is not None:
            return markdown_report(self.state["report"])
        lines = [
            f"# {self.metric_label}",
            "",
            f"指标：`{self.metric}` v{self.metric_version}",
            f"覆盖范围：[{self.start}, {self.end})",
            "",
            *(f"- {key}：{value}" for key, value in self.result.items()),
            "",
            "## 查询证据",
            "",
            *(
                f"- {item.role} · Query ID `{item.query_id}` · "
                f"snapshot `{item.snapshot_id}` · SHA-256 `{item.sql_sha256}`"
                for item in self.evidence
            ),
            "",
            "## 限制",
            "",
            *(f"- {item}" for item in self.limitations),
        ]
        if self.plan:
            lines += ["", f"通过校验的分析计划：`{self.plan}`"]
        if self.citations:
            lines += ["", "知识来源：" + "、".join(self.citations)]
        return "\n".join(lines) + "\n"


def from_study(state: AgentState) -> ProductResult:
    report = state["report"]
    if report is None:
        raise ProductError("analysis_unverified", "本次未得到能够复核的分析结果。")
    analysis = report.analysis
    plan = analysis.study.plan
    metric = analysis.components[0][1].query.metric
    return ProductResult(
        state["request_id"],
        plan.metric,
        metric.label,
        metric.version,
        plan.window.start,
        plan.window.end,
        {"/".join(claim.key): claim.display for claim in report.claims},
        [
            ProductEvidence(
                role,
                evidence.query_id,
                evidence.status,
                evidence.elapsed_ms,
                evidence.snapshot_id,
                evidence.executed_sql_sha256,
            )
            for role, component in analysis.components
            for evidence in (component.raw.evidence,)
        ],
        tuple(analysis.limitations),
        state=state,
    )


def nyc_task(question):
    text = "".join(question.split()).rstrip("？?。").casefold()
    for task, (example, label, _) in NYC_QUESTIONS.items():
        if text in {"".join(example.split()).rstrip("？").casefold(), label}:
            return task
    raise ProductError(
        "clarification",
        "请使用 NYC 样本的行程记录数、计价器车费合计、记录收费总额、平均记录收费或每日记录收费示例。",
    )


def nyc_result(engine, task, audit):
    raw = query_local(engine, task)
    _, label, unit = NYC_QUESTIONS[task]
    if raw["status"] == "no_answer":
        raise ProductError("no_answer", raw["reason"])
    values = raw["value"]
    if task == "daily":
        amounts = {str(day): Fraction(cents) / 100 for day, _, _, cents in values}
    elif task == "average_charge":
        amounts = {"total": Fraction(values) if values is not None else None}
    else:
        amounts = {"total": Fraction(values[0][0]) / (100 if unit == "USD" else 1)}
    evidence = raw["evidence"]
    return ProductResult(
        None,
        task,
        label,
        1,
        NYC_START,
        NYC_END,
        {key: format_value(value, unit) for key, value in amounts.items()},
        [
            ProductEvidence(
                "sample",
                evidence["query_id"],
                evidence["status"],
                audit.last_query_ms,
                evidence["snapshot_id"],
                evidence["sql_sha256"],
            )
        ],
        (SCOPE,),
        points=list(amounts.items()) if task == "daily" else [],
    )


def live_result(engine, source, question, reference, retriever, audit, control):
    if not PRODUCT_LEDGER.is_file():
        raise ProductError("model_configuration", "本机缺少既有 P5 预算台账。", 503)
    try:
        settings = ModelSettings.from_env(provider="deepseek")
        with ProductLedger(PRODUCT_LEDGER) as ledger:
            ledger.check_history()
            ledger.require_capacity("product", 1)
            ledger.begin("product", audit.analysis_run_id, 1)
            model = adapter(settings, ledger)
            try:
                control.check()
                decision = evaluate_r1(
                    engine,
                    model,
                    {
                        "source": source,
                        "question": question,
                        "reference": reference.isoformat(),
                    },
                    retriever,
                    limit=1,
                    use_rag=retriever is not None,
                )
            finally:
                model.close()
            usage = ledger.trial_usage()
            ledger.complete({"status": decision["status"]})
    except ModelError as exc:
        code = (
            "model_budget"
            if exc.code == ModelErrorCode.BUDGET
            else "model_configuration"
        )
        raise ProductError(code, "真实模型配置或产品试用预算不可用。", 503) from None
    control.check()
    audit.emit("model_finished", status=decision["status"], **usage)
    if decision["status"] != "answer" or not decision["evidence_valid"]:
        status = decision["status"]
        raise ProductError(
            status,
            "真实模型未返回通过分析契约及证据复核的结果。",
            503 if status in {"provider_error", "budget"} else 422,
        )
    schema = engine.inspect_schema(source)
    if not decision["evidence"] or any(
        item["status"] != QueryStatus.OK
        or item["source"] != source
        or item["snapshot"] != schema.snapshot_id
        or not item["id"]
        or not item["authorized_matches"]
        for item in decision["evidence"]
    ):
        raise ProductError("evidence_rejected", "查询证据与当前数据源不一致。")
    plan = decision["decision"]
    metric = load_registry(source).metrics[plan["metric"]]
    values = {
        key: Fraction(value) if value is not None else None
        for key, value in decision["values"].items()
    }
    return ProductResult(
        audit.agent_run_id,
        plan["metric"],
        metric.label,
        metric.version,
        date.fromisoformat(plan["start"]),
        date.fromisoformat(plan["end"]),
        {key: format_value(value, metric.unit) for key, value in values.items()},
        [
            ProductEvidence(
                item["role"],
                item["id"],
                item["status"],
                item["elapsed_ms"],
                item["snapshot"],
                item["sql_sha256"],
            )
            for item in decision["evidence"]
        ],
        (
            *(limitation_text(item) for item in decision.get("limitations", [])),
            "证据验证覆盖查询和数值来源，业务意图仍需人工核对。",
        ),
        points=[(key, value) for key, value in values.items() if value is not None]
        if plan["kind"] == "trend"
        else [],
        citations=tuple(decision["citations"]),
        plan=plan,
        usage=usage,
    )
