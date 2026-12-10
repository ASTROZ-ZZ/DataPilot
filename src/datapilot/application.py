"""Offline product orchestration over registered sources and the shared Agent."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from datapilot.agent import QueryAgent
from datapilot.agent.state import AgentState
from datapilot.data.rides import RIDES_TABLES
from datapilot.engine import DuckDBEngine, Engine, import_retail
from datapilot.engine.catalog import RegisteredSource
from datapilot.engine.ingest import import_fixture
from datapilot.knowledge import Retriever
from datapilot.llm.models import Model, ScriptedModel, ToolCall
from datapilot.semantic.analytics import Study, shift_month
from datapilot.semantic.evidence import run_verified
from datapilot.semantic.registry import (
    MetricRegistry,
    QueryPlan,
    SemanticError,
    Window,
    load_registry,
)


@dataclass(frozen=True)
class DemoSource:
    label: str
    as_of: date
    load: Callable[[Path, Path], RegisteredSource]


def _retail(root: Path, database: Path) -> RegisteredSource:
    return import_retail(
        root / "retail_gold", database, source_id="retail_gold", kind="csv"
    )


def _rides(root: Path, database: Path) -> RegisteredSource:
    return import_fixture(root / "rides_gold", database, "rides_gold", RIDES_TABLES)


DEMO_SOURCES = {
    "retail_gold": DemoSource("合成零售", date(2025, 5, 15), _retail),
    "rides_gold": DemoSource("合成出行", date(2025, 5, 15), _rides),
}


def plan_question(
    question: str,
    registry: MetricRegistry,
    reference: date,
    previous: Study | None = None,
) -> Study:
    text = "".join(question.split()).rstrip("？?。")
    if not text or len(text) > 120:
        raise SemanticError("请输入简短的指标问题。")
    if text == "请展示订单的所有字段":
        raise PermissionError("明细列请求超出分析工具授权。")
    selected = [
        name
        for name, definition in registry.metrics.items()
        if definition.label in text
    ]
    if len(selected) > 1:
        raise SemanticError("请在工作台逐个指标提问。")
    metric = selected[0] if selected else None
    dimension = next(
        (
            name
            for name, definition in registry.dimensions.items()
            if definition.label in text
        ),
        None,
    )
    if metric is None:
        if previous is None or text != (
            "按" + registry.dimensions[dimension].label if dimension else ""
        ):
            raise SemanticError(
                "请指定已注册指标，或在已有分析上输入「按渠道」等维度追问。"
            )
        return Study(plan=previous.plan, breakdown=dimension, compare=previous.compare)
    if (
        dimension
        and registry.metrics[metric].fact not in registry.dimensions[dimension].fields
    ):
        raise SemanticError("这个指标没有所选维度的粒度契约。")
    if "同比" in text and "环比" in text:
        raise SemanticError("请分别询问环比或同比。")
    comparison = "yoy" if "同比" in text else "mom"
    end = reference.replace(day=1)
    months = (
        1 if any(phrase in text for phrase in ("最近一个", "最近1个", "上个月")) else 3
    )
    return Study(
        plan=QueryPlan(
            metric=metric,
            window=Window(start=shift_month(end, -months), end=end),
            as_of=reference,
        ),
        breakdown=dimension,
        compare=comparison,
    )


def run_study(
    engine: Engine,
    registry: MetricRegistry,
    study: Study,
    question: str,
    *,
    model: Model | None = None,
    retriever: Retriever | None = None,
) -> AgentState:
    if model is None:
        steps = [ToolCall("analyze_metric", "{}")]
        if retriever is not None:
            steps.insert(0, ToolCall("retrieve_business_knowledge", "{}"))
        model = ScriptedModel(steps)
    return QueryAgent(
        engine,
        model,
        source_id=registry.source_id,
        analysis_date=study.plan.as_of,
        study_tool=lambda: run_verified(engine, registry, study),
        retriever=retriever,
    ).run(question)


def explore(
    source_id: str,
    question: str,
    reference: date,
    fixture_root: Path = Path("tests/fixtures"),
    previous: Study | None = None,
) -> AgentState:
    source = DEMO_SOURCES.get(source_id)
    if source is None:
        raise SemanticError("请选择已注册的数据源。")
    registry = load_registry(source_id)
    study = plan_question(question, registry, reference, previous)
    with TemporaryDirectory(prefix="datapilot-study-") as directory:
        registered = source.load(fixture_root, Path(directory) / "analysis.duckdb")
        with DuckDBEngine([registered]) as engine:
            return run_study(engine, registry, study, question)
