from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

from datapilot.application import DEMO_SOURCES
from datapilot.data.nyc_taxi import SOURCE_ID as NYC_SOURCE
from datapilot.engine.models import EngineError
from datapilot.product import LIVE_EXAMPLES, NYC_END, NYC_QUESTIONS, ProductError
from datapilot.semantic.evidence import format_value, limitation_text, markdown_report
from datapilot.semantic.registry import SemanticError, load_registry
from datapilot.service import ApplicationService
from datapilot.studio.dashboard import dashboard_versions
from datapilot.studio.metrics import metrics
from datapilot.studio.model_config import inspect_model_status
from datapilot.studio.theme import (
    COLOR_BLUE,
    COLOR_GREEN,
    COLOR_NEGATIVE,
    apply_saas_chart_layout,
    inject_saas_theme,
    render_hub_bento,
    render_sidebar_brand,
    render_sidebar_footer,
    render_topbar,
)

_PAGES = [
    "Hub",
    "Quick Start",
    "AI Analyst",
    "Dashboard Studio",
    "Strategy Advisor",
    "Model Settings",
    "Data Studio",
    "Metric Studio",
    "Automation & Reports",
]

_PAGE_LABELS = {
    "Hub": "🏠 Hub · 首页总览",
    "Quick Start": "🚀 Quick Start · 快速接入",
    "AI Analyst": "💬 AI Analyst · 分析工作台",
    "Dashboard Studio": "📊 Dashboard Studio · 看板",
    "Strategy Advisor": "💡 Strategy Advisor · 策略",
    "Model Settings": "⚙️ Model Settings · API 设置",
    "Data Studio": "🗄️ Data Studio · 数据源",
    "Metric Studio": "📐 Metric Studio · 指标中心",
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
                line={"color": COLOR_GREEN, "width": 2.6, "shape": "spline"},
                marker={"size": 7, "color": COLOR_GREEN},
                fill="tozeroy",
                fillcolor="rgba(55, 201, 154, 0.12)",
            )
        )
    else:
        figure = go.Figure(
            go.Bar(
                x=labels,
                y=y,
                marker_color=[
                    COLOR_NEGATIVE if value is not None and value < 0 else COLOR_BLUE
                    for value in y
                ],
            )
        )
    return apply_saas_chart_layout(figure, height=305, show_legend=False)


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
    c_trend, c_break = st.columns(2) if analysis.breakdown else (st.container(), None)
    with c_trend:
        st.markdown("##### 月度趋势走势")
        st.plotly_chart(chart(analysis.trend, trend=True), width="stretch")
    if analysis.breakdown and c_break is not None:
        with c_break:
            st.markdown("##### 维度结构拆解")
            st.plotly_chart(chart(analysis.breakdown), width="stretch")
    if analysis.contribution:
        st.markdown("##### 指标变化贡献分解")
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
    st.dataframe(
        [
            {"月份": bucket, metric.label: format_value(value, metric.unit)}
            for bucket, value in analysis.trend
        ],
        hide_index=True,
        use_container_width=True,
    )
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
        "📄 下载 Markdown 分析报告",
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
            use_container_width=True,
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
        "📄 下载 Markdown 分析报告",
        result.markdown(),
        "datapilot-report.md",
        "text/markdown",
    )


def _render_builtin_playground(
    service, source: str, *, in_sidebar: bool = True
) -> None:
    engine = (st.sidebar if in_sidebar else st).selectbox(
        "查询引擎", service.engines(source), key=f"engine-{source}-{in_sidebar}"
    )
    modes = (
        ["offline", "deepseek"]
        if source in LIVE_EXAMPLES and service.enable_deepseek
        else ["offline"]
    )
    mode = (st.sidebar if in_sidebar else st).selectbox(
        "模型模式",
        modes,
        format_func={
            "offline": "本地离线",
            "deepseek": "DeepSeek 真实试用",
        }.__getitem__,
        key=f"mode-{source}-{in_sidebar}",
    )
    if source == NYC_SOURCE:
        reference = NYC_END
        st.caption("NYC Taxi 真实样本 · 2025 年 1 月 · 仅限本地确定性分析")
        example = (st.sidebar if in_sidebar else st).selectbox(
            "样本问题示例", [item[0] for item in NYC_QUESTIONS.values()]
        )
    elif mode == "deepseek":
        reference = DEMO_SOURCES[source].as_of
        st.caption("DeepSeek 真实试用 · 单次提交最多 1 次付费调用 · 仅限下方合成示例")
        example = LIVE_EXAMPLES[source]
        (st.sidebar if in_sidebar else st).caption(f"固定参考日 {reference}")
    else:
        registry = load_registry(source)
        reference = (st.sidebar if in_sidebar else st).date_input(
            "参考日", DEMO_SOURCES[source].as_of, key=f"reference-{source}-{in_sidebar}"
        )
        labels = [metric.label for metric in registry.metrics.values()]
        if in_sidebar:
            st.sidebar.caption("内置可用指标：" + "、".join(labels))
        else:
            st.caption("内置可用指标：" + "、".join(labels))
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
            with st.spinner("正在执行受控查询并复核证据..."):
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


def main() -> None:
    st.set_page_config(
        page_title="DataPilot · AI Business Analytics",
        page_icon="✦",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    inject_saas_theme()

    service = ApplicationService.from_env()
    store = service.studio()
    model_status = inspect_model_status(store)
    custom_sources = store.sources()
    boards = dashboard_versions(store)

    render_sidebar_brand(model_status, len(custom_sources), len(boards))

    requested_page = st.session_state.pop("nav_page", None)
    if requested_page in _PAGES:
        st.session_state["workspace_nav_radio"] = requested_page

    page = st.sidebar.radio(
        "WORKSPACE",
        _PAGES,
        format_func=_PAGE_LABELS.__getitem__,
        key="workspace_nav_radio",
        label_visibility="collapsed",
    )

    render_sidebar_footer(model_status, len(custom_sources), len(boards))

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

    builtin_sources = service.sources()

    if page == "AI Analyst":
        if st.sidebar.checkbox("高级：底层算子 JSON 调试"):
            from datapilot.studio.ui import operator_studio

            operator_studio(service)
            return

        all_sources = {
            **{k: f"📁 自有数据 · {v}" for k, v in custom_sources.items()},
            **{k: f"🧪 内置演示 · {v}" for k, v in builtin_sources.items()},
        }
        source_keys = list(all_sources)
        preferred = st.session_state.get("active_source")
        default_idx = source_keys.index(preferred) if preferred in source_keys else 0
        render_topbar(
            "AI Analyst · 智能商业分析工作台",
            "自然语言提问 → 语义口径解析 → 受控 SQL 查询 → 动态 BI 看板 → 经营策略报告",
            model_status=model_status,
        )
        source = st.selectbox(
            "当前分析数据源",
            source_keys,
            index=default_idx,
            format_func=all_sources.__getitem__,
        )
        st.session_state["active_source"] = source

        if source in custom_sources:
            from datapilot.studio.ui import unified_custom_workbench

            unified_custom_workbench(service, source)
        else:
            _render_builtin_playground(service, source, in_sidebar=False)
        return

    # Default page: Hub · 首页总览
    metric_counts = {sid: len(metrics(store, sid)) for sid in custom_sources}
    exports_dir = Path(store.root) / "exports"
    export_count = len(list(exports_dir.glob("*.md"))) if exports_dir.is_dir() else 0

    render_topbar(
        "Hub · 智能商业分析与经营决策平台",
        "统一管理业务数据接入、版本化语义指标、自然语言分析、动态 BI 看板与证据驱动的经营策略",
        model_status=model_status,
        extra_pill=(
            "dp-pill-orange",
            f"工作区资产 {len(custom_sources) + len(boards)} 项",
        ),
    )

    render_hub_bento(
        model_status=model_status,
        builtin_sources=builtin_sources,
        custom_sources=custom_sources,
        metric_counts=metric_counts,
        board_count=len(boards),
        export_count=export_count,
    )

    st.markdown("#### ⚡ 快速体验沙盒（内置基线实时验证）")
    demo_source = st.sidebar.selectbox(
        "演示沙盒数据源",
        list(builtin_sources),
        format_func=builtin_sources.__getitem__,
    )
    _render_builtin_playground(service, demo_source, in_sidebar=True)

    st.markdown("#### 🧭 核心产品主线快捷入口")
    nav1, nav2, nav3, nav4, nav5 = st.columns(5)
    if nav1.button(
        "🚀 快速接入自有数据",
        type="primary",
        key="hub-goto-qs",
        use_container_width=True,
    ):
        st.session_state["nav_page"] = "Quick Start"
        st.rerun()
    if nav2.button(
        "💬 AI Analyst 工作台",
        key="hub-goto-analyst",
        use_container_width=True,
    ):
        if custom_sources:
            st.session_state["active_source"] = next(iter(custom_sources))
        st.session_state["nav_page"] = "AI Analyst"
        st.rerun()
    if nav3.button(
        "📊 Dashboard 看板",
        key="hub-goto-board",
        use_container_width=True,
    ):
        st.session_state["nav_page"] = "Dashboard Studio"
        st.rerun()
    if nav4.button(
        "💡 Strategy 策略报告",
        key="hub-goto-strategy",
        use_container_width=True,
    ):
        st.session_state["nav_page"] = "Strategy Advisor"
        st.rerun()
    if nav5.button(
        "⚙️ API 模型设置",
        key="hub-goto-model",
        use_container_width=True,
    ):
        st.session_state["nav_page"] = "Model Settings"
        st.rerun()


main()
