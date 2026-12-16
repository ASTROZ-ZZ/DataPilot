import plotly.graph_objects as go
import streamlit as st

from datapilot.application import DEMO_SOURCES
from datapilot.data.nyc_taxi import SOURCE_ID as NYC_SOURCE
from datapilot.engine.models import EngineError
from datapilot.product import LIVE_EXAMPLES, NYC_END, NYC_QUESTIONS, ProductError
from datapilot.semantic.evidence import format_value, limitation_text, markdown_report
from datapilot.semantic.registry import SemanticError, load_registry
from datapilot.service import ApplicationService
from datapilot.studio.model_config import inspect_model_status
from datapilot.studio.ui import inject_workbench_style

_PAGES = [
    "AI Analyst",
    "Quick Start",
    "Model Settings",
    "Data Studio",
    "Metric Studio",
    "Dashboard Studio",
    "Strategy Advisor",
    "Automation & Reports",
]

_PAGE_LABELS = {
    "AI Analyst": "📊 AI 商业分析工作台",
    "Quick Start": "🚀 快速开始 (新用户向导)",
    "Model Settings": "⚙️ 模型设置",
    "Data Studio": "🗄️ Data Studio (多表/快照)",
    "Metric Studio": "📐 Metric Studio (指标中心)",
    "Dashboard Studio": "📊 Dashboard Studio (看板)",
    "Strategy Advisor": "💡 Strategy Advisor (策略)",
    "Automation & Reports": "📑 Automation & Reports",
}


def chart(points, *, trend=False) -> go.Figure:
    labels, values = zip(*points, strict=True) if points else ((), ())
    y = [float(value) if value is not None else None for value in values]
    if trend:
        figure = go.Figure(
            go.Scatter(
                x=labels,
                y=y,
                mode="lines+markers",
                line={"color": "#0f766e", "width": 2.5},
            )
        )
    else:
        figure = go.Figure(
            go.Bar(
                x=labels,
                y=y,
                marker_color=[
                    "#be4b42" if value is not None and value < 0 else "#0f766e"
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
        f"指标 v{metric.version} · 粒度 {metric.fact} · {analysis.study.plan.window.start} 至 {analysis.study.plan.window.end}（不含结束日）"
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
            st.text(f"数据快照 {evidence.snapshot_id}")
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


def show_product(result):
    if result.state is not None:
        show_report(result.state)
        return
    st.subheader(result.metric_label)
    st.caption(
        f"状态 {result.status} · 指标 v{result.metric_version} · [{result.start}, {result.end})"
    )
    if "total" in result.result:
        st.metric(result.metric_label, result.result["total"])
    if result.points:
        st.plotly_chart(chart(result.points, trend=True), width="stretch")
    if len(result.result) > 1:
        st.dataframe(
            [
                {"分组": key, "已验证数值": value}
                for key, value in result.result.items()
            ],
            hide_index=True,
        )
    for item in result.limitations:
        st.info(item)
    if result.plan:
        with st.expander("已校验的分析计划"):
            st.json(result.plan)
    with st.expander("查询证据"):
        st.caption("证据已复核。SHA-256 为执行 SQL 的内容指纹。")
        for item in result.evidence:
            st.text(f"{item.role} · {item.status} · Query ID {item.query_id}")
            st.text(f"数据快照 {item.snapshot_id}")
            st.text(f"执行指纹 {item.sql_sha256}")
    st.download_button(
        "下载 Markdown 报告", result.markdown(), "datapilot-report.md", "text/markdown"
    )


def main() -> None:
    st.set_page_config(page_title="DataPilot · AI 商业分析平台", layout="wide")
    inject_workbench_style()
    st.title("DataPilot · AI 商业分析与经营决策平台")

    service = ApplicationService.from_env()
    store = service.studio()
    model_status = inspect_model_status(store)
    custom_sources = store.sources()

    requested_page = st.session_state.pop("nav_page", None)
    if requested_page in _PAGES:
        st.session_state["workspace_nav_radio"] = requested_page

    page = st.sidebar.radio(
        "功能导航",
        _PAGES,
        format_func=_PAGE_LABELS.__getitem__,
        key="workspace_nav_radio",
    )

    model_badge = (
        f"模型：{model_status.provider} ({model_status.model})"
        if model_status.configured
        else "模式：本地确定性分析"
    )
    st.sidebar.caption(f"{model_badge} · 自有数据集：{len(custom_sources)} 个")

    if page == "Quick Start":
        from datapilot.studio.ui import quick_start_studio

        quick_start_studio(service)
        return
    if page == "Model Settings":
        from datapilot.studio.ui import model_settings_studio

        model_settings_studio(service)
        return
    if page == "Strategy Advisor":
        from datapilot.studio.ui import strategy_studio

        strategy_studio(service)
        return
    if page == "Automation & Reports":
        from datapilot.studio.ui import report_studio

        report_studio(service)
        return
    if page == "Dashboard Studio":
        from datapilot.studio.ui import dashboard_studio

        dashboard_studio(service)
        return
    if page in {"Data Studio", "Metric Studio"}:
        from datapilot.studio.ui import data_studio, metric_studio

        (data_studio if page == "Data Studio" else metric_studio)(store)
        return
    if st.sidebar.checkbox("高级：自定义算子 JSON 调试"):
        from datapilot.studio.ui import operator_studio

        operator_studio(service)
        return

    builtin_sources = service.sources()
    all_sources = {
        **builtin_sources,
        **{k: f"📁 自有数据 · {v}" for k, v in custom_sources.items()},
    }
    source_keys = list(all_sources)
    preferred_source = st.session_state.get("active_source")
    default_source_idx = (
        source_keys.index(preferred_source) if preferred_source in source_keys else 0
    )
    source = st.sidebar.selectbox(
        "数据源",
        source_keys,
        index=default_source_idx,
        format_func=all_sources.__getitem__,
    )
    st.session_state["active_source"] = source

    if source in custom_sources:
        from datapilot.studio.ui import unified_custom_workbench

        unified_custom_workbench(service, source)
        return

    st.markdown(
        f"""
        <div class="dp-hero">
            <h4>👋 欢迎使用 DataPilot 商业分析工作台</h4>
            <p>当前正在浏览内置演示数据源（<strong>{builtin_sources[source]}</strong>）。
            若要分析您自己的 CSV / XLSX / Parquet 数据，请使用左侧或下方的 <strong>「🚀 快速开始」</strong> 一站式完成数据接入、指标推荐、可交互 BI 看板与经营策略报告。</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    engine = st.sidebar.selectbox(
        "查询引擎", service.engines(source), key=f"engine-{source}"
    )
    modes = (
        ["offline", "deepseek"]
        if source in LIVE_EXAMPLES and service.enable_deepseek
        else ["offline"]
    )
    mode = st.sidebar.selectbox(
        "模型模式",
        modes,
        format_func={
            "offline": "本地离线",
            "deepseek": "DeepSeek 真实试用",
        }.__getitem__,
        key=f"mode-{source}",
    )
    if source == NYC_SOURCE:
        reference = NYC_END
        st.caption("NYC Taxi 真实样本 · 2025 年 1 月 · 仅限本地分析")
        example = st.sidebar.selectbox(
            "样本问题示例", [item[0] for item in NYC_QUESTIONS.values()]
        )
    elif mode == "deepseek":
        reference = DEMO_SOURCES[source].as_of
        st.caption("DeepSeek 真实试用 · 单次提交最多 1 次付费调用 · 仅限下方合成示例")
        example = LIVE_EXAMPLES[source]
        st.sidebar.caption(f"固定参考日 {reference}")
    else:
        st.caption("离线演示 · 确定性工具路由 · 本地合成数据")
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
    scope = (source, reference, engine, mode, example if source == NYC_SOURCE else None)
    with st.form("analysis"):
        key = f"question-{source}-{mode}" if source != NYC_SOURCE else f"nyc-{example}"
        question = st.text_input(
            "业务问题", value=example, key=key, disabled=mode == "deepseek"
        )
        submitted = st.form_submit_button("运行分析", type="primary")
    prior = st.session_state.get("previous_report")
    if submitted:
        previous = (
            prior[1]["report"].analysis.study
            if prior and prior[0] == scope and prior[1]
            else None
        )
        st.session_state.pop("previous_report", None)
        try:
            with st.spinner("正在执行受控查询并复核证据"):
                result = service.product_analyze(
                    source,
                    question,
                    reference,
                    previous=previous,
                    backend=engine,
                    mode=mode,
                    include_knowledge=mode == "deepseek",
                )
            st.session_state.previous_report = (scope, result.state, result)
        except PermissionError:
            st.error("权限拒绝。请使用已注册的聚合指标。")
        except ProductError as exc:
            if exc.http_status == 403:
                st.error(str(exc))
            else:
                st.warning(f"{exc}（{exc.code}）")
        except (SemanticError, EngineError):
            st.warning("无法分析该问题。请检查指标、日期范围及维度，再试一次。")
    current = st.session_state.get("previous_report")
    if current and current[0] == scope:
        show_product(current[2])

    st.divider()
    q_col1, q_col2, q_col3 = st.columns(3)
    if q_col1.button("🚀 快速开始：上传自有数据集", type="primary", key="home-goto-qs"):
        st.session_state["nav_page"] = "Quick Start"
        st.rerun()
    if q_col2.button("⚙️ 配置 AI 模型与连接测试", key="home-goto-ms"):
        st.session_state["nav_page"] = "Model Settings"
        st.rerun()
    if custom_sources:
        first_custom = next(iter(custom_sources))
        if q_col3.button(
            f"📁 切换到我的数据：{custom_sources[first_custom]}",
            key="home-goto-custom",
        ):
            st.session_state["active_source"] = first_custom
            st.rerun()
    else:
        q_col3.caption(
            "提示：上传 CSV / XLSX / Parquet 后可自动推荐指标并生成 BI 看板。"
        )


main()
