from datetime import date
from pathlib import Path

import pytest
from test_business_analysis import study

from datapilot.application import plan_question, run_study
from datapilot.llm.models import ScriptedModel, ToolCall
from datapilot.semantic.registry import load_registry

APP = Path(__file__).parents[1] / "app" / "streamlit_app.py"


def test_dashboard_renders_verified_retail_charts_and_report():
    testing = pytest.importorskip("streamlit.testing.v1")
    app = testing.AppTest.from_file(str(APP), default_timeout=45).run()
    assert not app.exception
    app.button[0].click().run()
    assert not app.exception
    assert app.metric[0].value == "380.00 CNY"
    assert len(app.get("plotly_chart")) == 3 and app.get("download_button")
    assert any("执行指纹 " in item.value for item in app.text)
    app.text_input[0].set_value("按地区")
    app.button[0].click().run()
    assert not app.exception
    assert (
        app.session_state["previous_report"][1]["report"].analysis.study.breakdown
        == "region"
    )


def test_dashboard_denial_and_clarification_do_not_publish():
    testing = pytest.importorskip("streamlit.testing.v1")
    app = testing.AppTest.from_file(str(APP), default_timeout=30).run()
    app.text_input[0].set_value("请展示订单的所有字段")
    app.button[0].click().run()
    assert app.error and not app.metric
    app.text_input[0].set_value("不支持的开放问题")
    app.button[0].click().run()
    assert app.warning and not app.get("download_button")


def test_study_mode_declines_model_sql_and_preserves_scope(retail_engine):
    registry = load_registry()
    tool = ScriptedModel([ToolCall("execute_sql", '{"sql":"SELECT * FROM orders"}')])
    state = run_study(retail_engine, registry, study(), "净营收", model=tool)
    assert (
        state["status"] == "denied"
        and state["tool_calls"] == 0
        and state["report"] is None
    )


def test_scoped_followup_preserves_time_window():
    registry = load_registry()
    date_ref = date(2025, 5, 15)
    previous = plan_question("最近三个完整月净营收如何变化，按渠道", registry, date_ref)
    followup = plan_question("按地区", registry, date_ref, previous)
    assert followup.plan == previous.plan and followup.breakdown == "region"
