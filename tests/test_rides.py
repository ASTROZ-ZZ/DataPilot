import json
from datetime import date
from pathlib import Path

import pytest

from datapilot.application import explore
from datapilot.data.rides import RIDES_TABLES
from datapilot.engine import DuckDBEngine, QueryRequest
from datapilot.engine.ingest import import_fixture
from datapilot.engine.models import ErrorCode

FIXTURES = Path(__file__).parent / "fixtures"
EXPECTED = json.loads((FIXTURES / "rides_gold" / "expected.json").read_text())
REFERENCE = date.fromisoformat(EXPECTED["reference"])


def test_shared_agent_works_with_independent_trip_fixture():
    state = explore(
        "rides_gold",
        "最近三个完整月的行程收入如何变化，按出行区域",
        REFERENCE,
        FIXTURES,
    )
    report = state["report"]
    assert state["status"] == "completed" and state["source_id"] == "rides_gold"
    assert state["model_calls"] == state["tool_calls"] == 1
    assert report.analysis.total == EXPECTED["charged_cents"] / 100
    assert dict(report.analysis.trend) == {
        key: value / 100 for key, value in EXPECTED["monthly_cents"].items()
    }
    assert dict(report.analysis.breakdown) == {
        key: value / 100 for key, value in EXPECTED["markets_cents"].items()
    }
    assert {item.label: item.change for item in report.analysis.contribution} == {
        key: value / 100
        for key, value in EXPECTED["april_vs_march_market_delta_cents"].items()
    }
    assert all(claim.query_ids for claim in report.claims)


def test_trip_yoy_checks_real_comparable_window():
    state = explore("rides_gold", "行程收入同比如何变化", REFERENCE, FIXTURES)
    assert (
        state["report"].analysis.comparison.baseline
        == EXPECTED["april_prior_year_cents"] / 100
    )
    assert state["report"].analysis.comparison.change == 45


def test_trip_fixture_does_not_authorize_retail_tables(tmp_path):
    source = import_fixture(
        FIXTURES / "rides_gold", tmp_path / "rides.duckdb", "rides_gold", RIDES_TABLES
    )
    with DuckDBEngine([source]) as engine:
        result = engine.execute_readonly(
            QueryRequest("rides_gold", "SELECT order_id FROM orders")
        )
    assert result.evidence.error.code == ErrorCode.DENIED
    assert not result.evidence.execution_started


def test_dashboard_switches_to_trip_source():
    streamlit = pytest.importorskip("streamlit.testing.v1")
    app = streamlit.AppTest.from_file(
        str(FIXTURES.parents[1] / "app" / "streamlit_app.py"), default_timeout=45
    ).run()
    app.sidebar.selectbox[0].set_value("rides_gold").run()
    app.button[0].click().run()
    assert not app.exception and app.metric[0].value == "150.00 USD"
    assert app.get("download_button") and len(app.get("plotly_chart")) == 3
    app.sidebar.date_input[0].set_value(date(2024, 8, 1)).run()
    app.button[0].click().run()
    assert not app.exception and app.warning
    assert app.metric[0].value == "不可计算"
