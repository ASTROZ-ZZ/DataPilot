"""Independent calendar, coverage and NULL regressions. Frozen V2 artifacts stay read-only."""

import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest
from test_studio import table

from datapilot.application import DEMO_SOURCES
from datapilot.engine import DuckDBEngine
from datapilot.knowledge import project_retriever
from datapilot.llm.models import ScriptedModel, ToolCall
from datapilot.llm.r1_intent import resolve_facts
from datapilot.llm.r1_planner import evaluate_r1
from datapilot.semantic.analytics import compare_values
from datapilot.semantic.registry import load_registry
from datapilot.studio.facts import register_fact
from datapilot.studio.metrics import save_metric
from datapilot.studio.operators import OperatorRequest, run_operator
from datapilot.studio.specs import MetricSpec, SourceSpec, StudioError
from datapilot.studio.store import StudioStore

V2 = Path("benchmarks/p5_v2")


@pytest.mark.parametrize("case_id", ["v2-retail-10", "v2-rides-10", "v2-rides-07"])
def test_frozen_historical_cases(tmp_path, case_id):
    case = next(
        c for c in json.loads((V2 / "questions.json").read_text()) if c["id"] == case_id
    )
    gold = json.loads((V2 / "gold.json").read_text())[case_id]
    source = DEMO_SOURCES[case["source"]].load(V2 / "fixtures", tmp_path / "v2.duckdb")
    # Deliberately wrong candidate proves the host interprets the user window.
    proposal = dict(
        metric=gold["metric"],
        kind="total",
        target_window=dict(start="2025-04-01", end="2025-05-01"),
    )
    with DuckDBEngine([source]) as engine, project_retriever() as rag:
        result = evaluate_r1(
            engine,
            ScriptedModel([ToolCall("analyze", json.dumps(proposal))]),
            case,
            rag,
            limit=1,
            use_rag=False,
        )
    assert result["status"] == "answer", result
    assert result["values"] == gold["values"]
    assert result["target_window"] == dict(start=gold["start"], end=gold["end"])
    assert result["evidence_valid"]


@pytest.mark.parametrize(
    "question,ref,start,end,mode",
    [
        (
            "参考日为2025年5月15日，2025年3月净营收",
            "2025-05-15",
            "2025-03-01",
            "2025-04-01",
            None,
        ),
        ("上一个完整月净营收", "2025-01-01", "2024-12-01", "2025-01-01", None),
        ("2024年2月净营收同比", "2024-03-01", "2024-02-01", "2024-03-01", "yoy"),
        ("2025年1月净营收环比", "2025-02-01", "2025-01-01", "2025-02-01", "mom"),
        ("本月净营收", "2024-03-31", "2024-03-01", "2024-03-31", None),
        ("最近30天净营收", "2024-03-01", "2024-01-31", "2024-03-01", None),
        (
            "2024年2月28日至2024年2月29日净营收",
            "2024-03-01",
            "2024-02-28",
            "2024-03-01",
            None,
        ),
    ],
)
def test_calendar(question, ref, start, end, mode):
    f = resolve_facts(question, date.fromisoformat(ref), load_registry())
    assert f.target.model_dump(mode="json") == dict(start=start, end=end)
    assert f.compare == mode and f.clarify is None


@pytest.mark.parametrize("question", ["最近一段时间净营收", "净营收和之前比较"])
def test_ambiguous_window(question):
    assert resolve_facts(question, date(2025, 5, 15), load_registry()).clarify


@pytest.fixture
def custom(tmp_path, request):
    store = StudioStore(tmp_path)
    spec = table(
        store,
        "sales",
        "ID,Day,Amount,User\n1,2024-02-01,0,a\n2,2024-02-02,,a\n3,2024-03-01,,b\n",
        [("id", "integer"), ("day", "date"), ("amount", "integer"), ("user", "text")],
        ("id",),
    )
    definition = SourceSpec.model_validate(
        dict(
            source_id="custom_nulls",
            label="NULL test",
            tables=[spec],
            coverage={"sales.day": {"start": "2024-01-01", "end": "2024-04-01"}},
        )
    )
    if getattr(request, "param", True) is False:
        definition = definition.model_copy(update={"coverage": {}})
    snap = store.publish(definition)
    for key, op, field in [
        ("n", "count_rows", None),
        ("users", "count_distinct", "sales.user"),
        ("sales", "sum", "sales.amount"),
        ("average", "avg", "sales.amount"),
    ]:
        save_metric(
            store,
            "custom_nulls",
            MetricSpec.model_validate(
                dict(
                    id=key,
                    label=key,
                    description="test contract",
                    fact="sales",
                    time="sales.day",
                    value=dict(op=op, **({"field": field} if field else {})),
                )
            ),
        )
    return store, snap


def query(fixture, metric, month, kind="kpi"):
    store, snap = fixture
    from datapilot.semantic.analytics import shift_month

    start = date.fromisoformat(month)
    req = OperatorRequest(
        source="custom_nulls",
        snapshot=snap.id,
        metric=metric,
        kind=kind,
        window={"start": start, "end": shift_month(start, 1)},
    )
    return req, run_operator(store, req)


def test_counts_coverage_nulls_and_real_zero(custom):
    for name in ["n", "users"]:
        _, r = query(custom, name, "2024-01-01")
        assert r["rows"][0]["value"] == "0" and r["status"] == "ok"
        _, r = query(custom, name, "2023-12-01")
        assert r["rows"][0]["value"] is None and r["status"] == "insufficient_data"
    for month, value in [
        ("2024-02-01", "0"),
        ("2024-03-01", None),
        ("2024-01-01", None),
    ]:
        _, r = query(custom, "sales", month)
        assert r["rows"][0]["value"] == value
    for name in ["average", "sales"]:
        req, r = query(custom, name, "2024-03-01")
        assert r["rows"][0]["value"] is None
        with pytest.raises(StudioError):
            register_fact(
                "a" * 32,
                {
                    "id": "task_1",
                    "request": req.model_dump(mode="json") | {"metric_version": 1},
                },
                r,
            )
    assert compare_values(1, 0).percent is None
    db = sqlite3.connect(":memory:")
    db.executescript("create table s(x);insert into s values(NULL),(NULL);")
    assert db.execute("select sum(x),avg(x),count(x) from s").fetchone() == (
        None,
        None,
        0,
    )


@pytest.mark.parametrize("custom", [False], indirect=True)
def test_unknown_coverage_and_trend(custom):
    _, r = query(custom, "n", "2024-01-01")
    assert r["rows"][0]["value"] is None and r["scope"]["coverage_window"] is None
    _, r = query(custom, "n", "2024-01-01", "trend")
    assert r["rows"][0]["value"] is None


def test_comparison_scope(custom):
    _, r = query(custom, "n", "2024-02-01", "compare")
    assert r["rows"][0]["baseline"] == "0" and r["rows"][0]["change_percent"] is None
    assert r["scope"]["comparison_window"] == dict(start="2024-01-01", end="2024-02-01")
    _, r = query(custom, "n", "2024-01-01", "compare")
    assert r["rows"][0]["baseline"] is None
    assert r["scope"]["coverage_status"]["baseline"] == "outside_coverage"


def test_dashboard_window_recomputes_scope(custom):
    from datapilot.studio.dashboard import DashboardSpec, render_dashboard
    from datapilot.studio.specs import WindowSpec

    store, snap = custom
    req, _ = query(custom, "n", "2024-02-01")
    req = req.model_copy(update={"metric_version": 1})
    spec = DashboardSpec.model_validate(
        dict(
            id="coverage_board",
            title="Coverage",
            source=req.source,
            snapshot=snap.id,
            window=req.window,
            components=[dict(id="n", title="Count", chart="kpi", query=req)],
        )
    )
    first = render_dashboard(store, spec)["components"][0]["data"]
    second = render_dashboard(
        store, spec, window=WindowSpec(start=date(2023, 12, 1), end=date(2024, 1, 1))
    )["components"][0]["data"]
    assert first["rows"][0]["value"] == "2"
    assert second["rows"][0]["value"] is None
    assert second["status"] == "insufficient_data"
    assert first["scope"]["target_window"] != second["scope"]["target_window"]
    assert first["evidence"][0]["query_id"] != second["evidence"][0]["query_id"]


def test_ratio_zero_and_distinct_reaggregate(custom):
    store, snap = custom
    save_metric(
        store,
        "custom_nulls",
        MetricSpec.model_validate(
            dict(
                id="ratio",
                label="Ratio",
                description="Amount per user",
                fact="sales",
                time="sales.day",
                value={"op": "sum", "field": "sales.amount"},
                other={"op": "count_distinct", "field": "sales.user"},
                combine="ratio",
            )
        ),
    )
    _, r = query(custom, "ratio", "2024-01-01")
    assert r["rows"][0]["value"] is None
    _, r = query(custom, "users", "2024-02-01")
    assert r["rows"][0]["value"] == "1"
    _, r = query(custom, "average", "2024-02-01")
    assert r["rows"][0]["value"] == "0"


def test_month_start_and_metric_ambiguity():
    ref = date(2025, 5, 1)
    registry = load_registry()
    assert (
        resolve_facts("本月净营收", ref, registry).clarify == "no_elapsed_current_month"
    )
    names = dict(registry.metrics)
    names["alternative"] = names["net_revenue"]
    duplicate = registry.model_copy(update={"metrics": names})
    assert (
        resolve_facts("2025年4月净营收", ref, duplicate).clarify == "ambiguous_metric"
    )
