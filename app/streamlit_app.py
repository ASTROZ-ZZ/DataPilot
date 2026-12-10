from datetime import date

import plotly.graph_objects as go
import streamlit as st

from datapilot.application import DEMO_SOURCES, explore
from datapilot.engine.models import EngineError
from datapilot.semantic.evidence import format_value, limitation_text, markdown_report
from datapilot.semantic.registry import SemanticError, load_registry


def chart(points, *, trend=False) -> go.Figure:
    labels, values = zip(*points, strict=True) if points else ((), ())
    y = [float(value) if value is not None else None for value in values]
    if trend:
        figure = go.Figure(
            go.Scatter(x=labels, y=y, mode="lines+markers", line={"color": "#057a71"})
        )
    else:
        figure = go.Figure(
            go.Bar(
                x=labels,
                y=y,
                marker_color=[
                    "#be4b42" if value is not None and value < 0 else "#057a71"
                    for value in y
                ],
            )
        )
    figure.update_layout(height=310, margin={"l": 12, "r": 12, "t": 20, "b": 20})
    return figure


def show_report(state) -> None:
    report = state["report"]
    analysis = report.analysis
    metric = analysis.components[0][1].query.metric
    col1, col2, col3 = st.columns(3)
    col1.metric(metric.label, format_value(analysis.total, metric.unit))
    if analysis.comparison is not None:
        col2.metric(
            "最近完整月", format_value(analysis.comparison.current, metric.unit)
        )
        col3.metric(
            "同比变化" if analysis.study.compare == "yoy" else "环比变化",
            format_value(analysis.comparison.percent, "percent"),
        )
    st.caption(
        f"指标 v{metric.version} · {analysis.study.plan.window.start} 至 {analysis.study.plan.window.end}（不含结束日）"
    )
    for code in analysis.limitations:
        st.warning(limitation_text(code))
    st.subheader("月度趋势")
    st.plotly_chart(chart(analysis.trend, trend=True), width="stretch")
    st.dataframe(
        [
            {"月份": bucket, metric.label: format_value(value, metric.unit)}
            for bucket, value in analysis.trend
        ],
        hide_index=True,
    )
    if analysis.breakdown:
        st.subheader("维度拆解")
        st.plotly_chart(chart(analysis.breakdown), width="stretch")
    if analysis.contribution:
        st.subheader("指标变化贡献")
        st.plotly_chart(
            chart([(item.label, item.change) for item in analysis.contribution]),
            width="stretch",
        )
        lowest = min(analysis.contribution, key=lambda item: item.change)
        if lowest.change < 0:
            st.text(
                f"{lowest.label} 的分组降幅最大，变化 {format_value(lowest.change, metric.unit)}。"
            )
        st.caption("贡献描述数值变化，无法据此判断因果。")
    if analysis.comparison is not None and analysis.comparison.anomaly:
        st.info("变化幅度达到 20% 描述性规则阈值。")
    with st.expander("查询证据与 SQL"):
        st.text(
            f"证据 ID {report.evidence_id} · 状态 {state['status']} · 工具调用 {state['tool_calls']}"
        )
        for role, item in analysis.components:
            evidence = item.raw.evidence
            st.text(f"{role} · {evidence.status} · Query ID {evidence.query_id}")
            st.text(f"执行指纹 {evidence.executed_sql_sha256}")
            st.caption(
                "本地可复核的编译 SQL，与原始输入指纹对应。执行文本经过引擎改写，仅保存执行指纹。"
            )
            st.code(item.query.request.sql, language="sql")
    st.download_button(
        "下载 Markdown 报告",
        markdown_report(report),
        "datapilot-report.md",
        "text/markdown",
    )


def main() -> None:
    st.set_page_config(page_title="DataPilot · 商业分析", layout="wide")
    st.title("DataPilot 商业分析")
    st.caption("离线演示 · 确定性工具路由 · 本地合成数据")
    source = st.sidebar.selectbox(
        "数据源", list(DEMO_SOURCES), format_func=lambda key: DEMO_SOURCES[key].label
    )
    registry = load_registry(source)
    reference = st.sidebar.date_input(
        "参考日", DEMO_SOURCES[source].as_of, key=f"reference-{source}"
    )
    labels = [metric.label for metric in registry.metrics.values()]
    st.sidebar.caption("可用指标")
    st.sidebar.write("、".join(labels))
    dimension = next(iter(registry.dimensions.values()), None)
    example = f"最近三个完整月的{labels[0]}如何变化" + (
        f"，按{dimension.label}" if dimension else ""
    )
    with st.form("analysis"):
        question = st.text_input("业务问题", value=example, key=f"question-{source}")
        submitted = st.form_submit_button("运行分析", type="primary")
    prior = st.session_state.get("previous_report")
    if submitted:
        previous = (
            prior[1]["report"].analysis.study
            if prior and prior[0] == source and prior[2] == reference
            else None
        )
        st.session_state.pop("previous_report", None)
        try:
            with st.spinner("正在执行受控查询并复核证据"):
                state = explore(
                    source, question, reference or date.today(), previous=previous
                )
            if state["report"] is None:
                st.error(f"分析未发布，状态 {state['status']}。")
            else:
                st.session_state.previous_report = (source, state, reference)
        except PermissionError:
            st.error("权限拒绝。请使用已注册的聚合指标。")
        except (SemanticError, EngineError):
            st.warning("无法分析该问题。请检查指标、日期范围及维度，再试一次。")
    current = st.session_state.get("previous_report")
    if current and current[0] == source and current[2] == reference:
        show_report(current[1])


main()
