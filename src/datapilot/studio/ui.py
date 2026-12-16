"""Local Streamlit pages sharing the workspace service."""

import json
from datetime import date, timedelta
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import plotly.graph_objects as go
import streamlit as st

from datapilot.llm.adapter import DEEPSEEK_BASE_URL, DEEPSEEK_MODEL, DEEPSEEK_MODELS
from datapilot.llm.models import ModelError
from datapilot.studio.dashboard import (
    DashboardSpec,
    dashboard_versions,
    load_dashboard,
    save_dashboard,
)
from datapilot.studio.metrics import metrics, save_metric
from datapilot.studio.model_config import (
    PRIORITY_RULES,
    PROVIDER_PROFILES,
    build_model_settings,
    delete_model_config,
    inspect_model_status,
    probe_model_connection,
    save_model_config,
)
from datapilot.studio.nl_workbench import (
    build_workbench_dashboard_spec,
    export_report_to_workspace,
    format_display_value,
    run_unified_workbench_analysis,
)
from datapilot.studio.onboarding import (
    build_column_drafts,
    build_single_table_source_spec,
    inspect_published_source_summary,
    load_source_context,
    publish_metric_batch,
    recommend_metrics_for_source,
    save_source_context,
    suggest_source_id,
    suggest_table_name,
    summarize_inspect_quality,
)
from datapilot.studio.specs import Filter, MetricSpec, SourceSpec, WindowSpec

_CHART_PRIMARY = "#0f766e"
_CHART_NEGATIVE = "#be4b42"
_CHART_ACCENT = "#1d4ed8"


def inject_workbench_style() -> None:
    st.markdown(
        """
        <style>
        .dp-hero {
            background: linear-gradient(135deg, #f0fdfa 0%, #f8fafc 100%);
            border: 1px solid #ccfbf1;
            border-left: 4px solid #0f766e;
            border-radius: 10px;
            padding: 1rem 1.25rem;
            margin-bottom: 1rem;
        }
        .dp-hero h4 {
            margin: 0 0 0.35rem 0;
            color: #0f172a;
            font-size: 1.05rem;
        }
        .dp-hero p {
            margin: 0;
            color: #475569;
            font-size: 0.9rem;
            line-height: 1.5;
        }
        .dp-card {
            background: #ffffff;
            border: 1px solid #e2e8f0;
            border-radius: 8px;
            padding: 0.85rem 1rem;
            margin-bottom: 0.75rem;
        }
        .dp-badge {
            display: inline-block;
            padding: 0.15rem 0.55rem;
            border-radius: 999px;
            font-size: 0.78rem;
            font-weight: 600;
            margin-right: 0.4rem;
        }
        .dp-badge-teal { background: #ccfbf1; color: #115e59; }
        .dp-badge-blue { background: #dbeafe; color: #1e40af; }
        .dp-badge-amber { background: #fef3c7; color: #92400e; }
        .dp-step-bar {
            display: flex;
            flex-wrap: wrap;
            gap: 0.5rem;
            margin: 0.5rem 0 1.1rem 0;
        }
        .dp-step {
            padding: 0.35rem 0.75rem;
            border-radius: 6px;
            font-size: 0.83rem;
            border: 1px solid #cbd5e1;
            background: #f8fafc;
            color: #475569;
        }
        .dp-step-done {
            border-color: #99f6e4;
            background: #f0fdfa;
            color: #0f766e;
            font-weight: 600;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def json_editor(label, value, key, *, height=260):
    return st.text_area(
        label, json.dumps(value, ensure_ascii=False, indent=2), key=key, height=height
    )


def show_error(error):
    if hasattr(error, "code"):
        st.error(f"[{error.code}] {error}")
    elif isinstance(error, ValueError) and str(error):
        st.error(f"校验未通过：{error}")
    else:
        st.error("配置未通过验证。请检查字段、值和格式。")


def model_settings_studio(service, *, embedded: bool = False):
    store = service.studio()
    status = inspect_model_status(store)
    summary = status.public_summary()
    prefix = "embed-ms-" if embedded else "page-ms-"

    if not embedded:
        st.header("⚙️ 模型设置")
        st.caption(
            "配置 AI 模型服务商与本地凭据。未配置外部 API 时，DataPilot 仍可完整运行本地确定性分析。"
        )

    badge_cls = "dp-badge-teal" if status.configured else "dp-badge-blue"
    mode_txt = (
        f"已启用：{status.provider} / {status.model}（来源：{summary['active_source_label']}）"
        if status.configured
        else "当前生效：本地确定性分析模式（零外部 API 调用）"
    )
    st.markdown(
        f'<div class="dp-card"><span class="dp-badge {badge_cls}">当前状态</span> '
        f"<strong>{mode_txt}</strong></div>",
        unsafe_allow_html=True,
    )

    with st.expander("配置优先级与数据隐私边界说明", expanded=not embedded):
        for rule in PRIORITY_RULES:
            st.write(rule)
        st.info(
            "安全说明：API Key 以本地 0600 权限保存于当前工作区，被 Git 忽略且不会进入任何日志、提示词或导出报告。"
            "配置 API Key 或上传数据不代表自动外发业务数据；自有数据默认在本地 DuckDB 内完成确定性聚合计算。"
        )

    default_provider = status.provider or "deepseek"
    provider = st.selectbox(
        "模型服务商",
        list(PROVIDER_PROFILES),
        index=list(PROVIDER_PROFILES).index(default_provider)
        if default_provider in PROVIDER_PROFILES
        else 0,
        format_func=lambda k: str(PROVIDER_PROFILES[k]["label"]),
        key=prefix + "provider",
    )
    profile = PROVIDER_PROFILES[provider]
    if profile["verified"]:
        st.caption(f"✅ {profile['notice']}")
    else:
        st.warning(str(profile["notice"]))

    if provider == "deepseek":
        base_url = st.text_input(
            "API Base URL",
            value=DEEPSEEK_BASE_URL,
            disabled=True,
            key=prefix + "deepseek-url",
        )
        ds_models = list(sorted(DEEPSEEK_MODELS))
        default_ds_idx = (
            ds_models.index(status.model)
            if status.model in ds_models
            else ds_models.index(DEEPSEEK_MODEL)
        )
        model_name = st.selectbox(
            "Model Name（已验证模型）",
            ds_models,
            index=default_ds_idx,
            key=prefix + "deepseek-model",
        )
    else:
        default_url = (
            status.base_url
            if status.provider == "openai-compatible" and status.base_url
            else "https://api.openai.com/v1"
        )
        base_url = st.text_input(
            "API Base URL（需 HTTPS，或本机 http://127.0.0.1 / localhost）",
            value=default_url,
            key=prefix + "compat-url",
        )
        default_compat_model = (
            status.model
            if status.provider == "openai-compatible" and status.model
            else "gpt-4o-mini"
        )
        model_name = st.text_input(
            "Model Name",
            value=default_compat_model,
            key=prefix + "compat-model",
        )

    key_placeholder = (
        "已保存本地密钥（不回显明文；留空保存将保留原密钥）"
        if status.workspace_saved
        else "请输入 API Key（本地 0600 权限存储）"
    )
    api_key = st.text_input(
        "API Key",
        value="",
        type="password",
        placeholder=key_placeholder,
        key=prefix + "api-key",
    )
    enabled = st.checkbox(
        "启用当前工作区模型配置（取消勾选可临时切回环境变量或本地确定性模式）",
        value=status.workspace_enabled if status.workspace_saved else True,
        key=prefix + "enabled",
    )

    col_save, col_test, col_del = st.columns(3)
    if col_save.button("💾 保存模型配置", type="primary", key=prefix + "save"):
        try:
            updated = save_model_config(
                store,
                provider=provider,
                api_key=api_key,
                base_url=base_url,
                model=model_name,
                enabled=enabled,
            )
            st.success(
                f"模型配置已安全保存（当前生效：{updated.public_summary()['active_source_label']}）。"
            )
        except (ValueError, OSError) as exc:
            show_error(exc)

    if col_test.button("🔌 测试连接（可能产生少量费用）", key=prefix + "test"):
        try:
            if api_key.strip():
                probe = build_model_settings(
                    provider=provider,
                    api_key=api_key,
                    base_url=base_url,
                    model=model_name,
                )
            else:
                from datapilot.studio.model_config import resolve_model_settings

                resolved, _ = resolve_model_settings(store)
                if resolved is None:
                    raise ValueError("请先填写或保存 API Key 后再执行连接测试。")
                probe = resolved
            with st.spinner("正在发送 1 次最小连通性请求（零业务数据）..."):
                outcome = probe_model_connection(probe, store=store)
            if outcome["ok"]:
                st.success(f"{outcome['message']}（耗时 {outcome['elapsed_ms']} ms）")
            else:
                st.error(
                    f"连接未通过：{outcome['message']}（耗时 {outcome['elapsed_ms']} ms）"
                )
            if outcome.get("usage"):
                st.caption(f"本次测试用量：{outcome['usage']}")
        except (ValueError, OSError) as exc:
            show_error(exc)

    if col_del.button(
        "🗑️ 删除本地配置",
        disabled=not status.workspace_saved,
        key=prefix + "delete",
    ):
        delete_model_config(store)
        st.info("已删除工作区保存的模型配置，已回退至宿主环境或本地确定性模式。")

    st.caption(
        "费用提示：「测试连接」仅在您点击按钮时向所选服务商发送 1 条最小验证消息（上限 32 输出 Tokens），可能产生极少量 API 费用。"
    )
    if status.last_test_at:
        verdict = "通过" if status.last_test_ok else "未通过"
        st.caption(
            f"最近一次连接测试：{status.last_test_at} · 结果：{verdict} · {status.last_test_summary or ''}"
        )


def _render_metric_recommendations_panel(
    store, source: str, *, key_prefix: str = "qs"
) -> list[dict[str, object]]:
    """Shared interactive metric recommendation, customization, and batch publishing UI."""
    meta = load_source_context(store, source)
    state_key = f"{key_prefix}-rec-candidates-{source}"
    published = metrics(store, source)

    if state_key not in st.session_state or st.button(
        "✨ 基于数据结构与业务背景刷新推荐指标", key=f"{key_prefix}-refresh-{source}"
    ):
        try:
            recs = recommend_metrics_for_source(
                store,
                source,
                business_context=meta.get("business_context") or "",
                primary_time=meta.get("primary_time") or None,
            )
            st.session_state[state_key] = [item.to_dict() for item in recs]
        except (ValueError, OSError) as exc:
            show_error(exc)
            return []

    candidates: list[dict[str, object]] = st.session_state.get(state_key, [])
    if not candidates:
        st.info("暂无可推荐的候选指标，请确认已授权日期字段及分析字段。")
        return []

    st.caption(
        "🔒 本地语义层指标推荐：严格基于已授权字段结构推导，不伪造数据中不存在的收入、利润或转化事实，不向外部模型发送业务数据。"
    )

    snapshot = store.snapshot(source)
    fact_name = candidates[0]["spec"]["fact"]
    fact_table = next(t for t in snapshot.definition.tables if t.name == fact_name)
    allowed_dims = [
        f"{t.name}.{c.name}"
        for t in snapshot.definition.tables
        for c in t.columns
        if c.allowed
        and (
            t.name == fact_name
            or any(
                r.child == fact_name and r.parent == t.name
                for r in snapshot.definition.relations
            )
        )
        and c.type in {"text", "boolean", "date"}
    ]

    selected_specs: list[dict[str, object]] = []
    for idx, item in enumerate(candidates):
        spec = dict(item["spec"])
        already_ver = published.get(spec["id"], (0, None))[0]
        status_tag = (
            f"（已发布 v{already_ver}，再次确认将升级版本）"
            if already_ver
            else "（待发布草稿）"
        )
        with st.container(border=True):
            top_cols = st.columns([0.08, 0.37, 0.25, 0.15, 0.15])
            checked = top_cols[0].checkbox(
                "选择",
                value=bool(item.get("selected", True)),
                key=f"{key_prefix}-chk-{source}-{idx}",
                label_visibility="collapsed",
            )
            new_label = top_cols[1].text_input(
                f"指标名称 {status_tag}",
                value=str(item["label"]),
                key=f"{key_prefix}-lbl-{source}-{idx}",
            )
            new_id = top_cols[2].text_input(
                "指标英文 ID",
                value=str(spec["id"]),
                key=f"{key_prefix}-id-{source}-{idx}",
            )
            new_unit = top_cols[3].text_input(
                "单位",
                value=str(spec.get("unit", "count")),
                key=f"{key_prefix}-unit-{source}-{idx}",
            )
            grain_opts = ["day", "week", "month"]
            rec_g = str(item.get("recommended_grain", "day"))
            top_cols[4].selectbox(
                "建议时间粒度",
                grain_opts,
                index=grain_opts.index(rec_g) if rec_g in grain_opts else 0,
                key=f"{key_prefix}-grain-{source}-{idx}",
            )
            new_desc = st.text_input(
                "业务含义与口径说明",
                value=str(item["description"]),
                key=f"{key_prefix}-desc-{source}-{idx}",
            )
            default_dims = [d for d in spec.get("dimensions", []) if d in allowed_dims]
            chosen_dims = st.multiselect(
                "可用分析维度（可增删）",
                allowed_dims,
                default=default_dims,
                max_selections=8,
                key=f"{key_prefix}-dims-{source}-{idx}",
            )
            st.caption(
                f"计算口径：`{item['formula_display']}` · 关联字段：{', '.join(item['related_fields'])} · "
                f"适用场景：{' / '.join(item['scenarios'])}"
            )
            if checked:
                updated_spec = dict(spec)
                updated_spec.update(
                    {
                        "id": new_id.strip(),
                        "label": new_label.strip(),
                        "description": new_desc.strip(),
                        "unit": new_unit.strip() or "count",
                        "dimensions": chosen_dims,
                        "disclose": False,
                    }
                )
                selected_specs.append(updated_spec)

    with st.expander("➕ 手动添加自定义指标（可选，支持条件过滤或均值/汇总）"):
        num_cols = [
            f"{fact_table.name}.{c.name}"
            for c in fact_table.columns
            if c.allowed and c.type in {"integer", "decimal"}
        ]
        all_fact_cols = [
            f"{fact_table.name}.{c.name}" for c in fact_table.columns if c.allowed
        ]
        c1, c2, c3 = st.columns(3)
        custom_id = c1.text_input(
            "自定义指标 ID", value="", key=f"{key_prefix}-cust-id-{source}"
        )
        custom_label = c2.text_input(
            "自定义指标名称", value="", key=f"{key_prefix}-cust-lbl-{source}"
        )
        custom_op = c3.selectbox(
            "聚合方式",
            ["count_rows", "count_distinct", "sum", "avg"],
            key=f"{key_prefix}-cust-op-{source}",
        )
        field_choices = num_cols if custom_op in {"sum", "avg"} else all_fact_cols
        custom_field = st.selectbox(
            "目标计算字段",
            [None] if custom_op == "count_rows" else (field_choices or [None]),
            key=f"{key_prefix}-cust-fld-{source}",
        )
        custom_unit = st.text_input(
            "单位", value="count", key=f"{key_prefix}-cust-unit-{source}"
        )
        custom_desc = st.text_input(
            "业务含义",
            value="用户自定义业务指标",
            key=f"{key_prefix}-cust-desc-{source}",
        )
        include_custom = st.checkbox(
            "将此自定义指标加入本次发布批次",
            value=False,
            key=f"{key_prefix}-cust-inc-{source}",
        )
        if include_custom and custom_id.strip() and custom_label.strip():
            val_obj = (
                {"op": "count_rows"}
                if custom_op == "count_rows"
                else {"op": custom_op, "field": custom_field}
            )
            selected_specs.append(
                {
                    "id": custom_id.strip(),
                    "label": custom_label.strip(),
                    "description": custom_desc.strip() or custom_label.strip(),
                    "fact": fact_name,
                    "time": candidates[0]["spec"]["time"],
                    "dimensions": allowed_dims[:8],
                    "value": val_obj,
                    "unit": custom_unit.strip() or "count",
                    "disclose": False,
                }
            )

    if st.button(
        f"✅ 校验并批量发布所选指标（共 {len(selected_specs)} 项）",
        type="primary",
        disabled=not selected_specs,
        key=f"{key_prefix}-publish-batch-{source}",
    ):
        try:
            results = publish_metric_batch(store, source, selected_specs)
            st.session_state[f"qs-published-metrics-{source}"] = results
            st.success(
                "已通过语义层与字段权限校验，成功发布指标："
                + "、".join(
                    f"{r['label']} ({r['id']} v{r['version']})" for r in results
                )
            )
        except (ValueError, OSError) as exc:
            show_error(exc)

    current_published = metrics(store, source)
    if current_published:
        st.caption(
            "当前数据源已生效指标："
            + " ｜ ".join(
                f"`{mid}` {mspec.label} (v{ver}, 单位: {mspec.unit})"
                for mid, (ver, mspec) in current_published.items()
            )
        )
    return list(current_published)


def quick_start_studio(service):
    store = service.studio()
    model_status = inspect_model_status(store)
    existing_sources = store.sources()
    active_source = st.session_state.get("qs_active_source")
    if active_source not in existing_sources:
        active_source = next(iter(existing_sources), None)
    has_draft = "qs_staged_draft" in st.session_state
    has_metrics = bool(active_source and metrics(store, active_source))

    st.header("🚀 快速开始（Quick Start）")
    st.caption(
        "面向首次使用的新用户：无需编写 Python、SQL 或 JSON，按步骤完成模型配置、数据上传、质量核验、指标推荐与商业分析。"
    )

    step1_cls = "dp-step dp-step-done"
    step2_cls = "dp-step dp-step-done" if (has_draft or active_source) else "dp-step"
    step3_cls = "dp-step dp-step-done" if active_source else "dp-step"
    step4_cls = "dp-step dp-step-done" if has_metrics else "dp-step"
    st.markdown(
        f"""
        <div class="dp-step-bar">
            <span class="{step1_cls}">① 模型设置（支持本地离线或 API）</span>
            <span class="{step2_cls}">② 上传数据与字段识别</span>
            <span class="{step3_cls}">③ 数据质量、业务背景与时间确认</span>
            <span class="{step4_cls}">④ AI 指标推荐与发布</span>
            <span class="{step4_cls}">⑤ 进入商业分析工作台</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Step 1: Model Settings
    step1_mode = (
        f"已启用 {model_status.provider} / {model_status.model}"
        if model_status.configured
        else "当前使用本地确定性分析（无需 API Key 即可继续）"
    )
    with st.expander(
        f"步骤 1 · 配置 AI 模型（{step1_mode}）",
        expanded=False,
    ):
        model_settings_studio(service, embedded=True)

    # Step 2: Upload & Inspect File
    st.subheader("步骤 2 · 上传数据集并自动识别字段")
    up_col1, up_col2 = st.columns([0.7, 0.3])
    upload = up_col1.file_uploader(
        "上传 CSV、XLSX 或 Parquet 数据表（单文件上限 32 MiB，XLSX 16 MiB）",
        type=["csv", "xlsx", "parquet"],
        max_upload_size=32,
        key="qs-uploader",
    )
    sheet = up_col2.text_input("XLSX 工作表名（单表可留空）", value="", key="qs-sheet")
    if st.button(
        "🔍 上传并自动识别字段与数据质量",
        type="primary" if not (has_draft or active_source) else "secondary",
        disabled=upload is None,
        key="qs-inspect-btn",
    ):
        try:
            upload.seek(0)
            ext = upload.name.rsplit(".", 1)[-1].lower()
            file_id = store.add(upload, ext)
            info = store.inspect(file_id, sheet.strip() or None)
            col_drafts = build_column_drafts(info)
            quality = summarize_inspect_quality(info, col_drafts)
            st.session_state["qs_staged_draft"] = {
                "file_id": file_id,
                "filename": upload.name,
                "sheet": sheet.strip() or None,
                "info": info,
                "columns": col_drafts,
                "quality": quality,
                "suggested_source_id": suggest_source_id(upload.name),
                "suggested_table": suggest_table_name(upload.name),
            }
            st.success(f"已成功读取「{upload.name}」并完成字段类型识别。")
        except (ValueError, OSError) as exc:
            show_error(exc)

    # Step 3-6: Field Type Confirmation, Quality Summary, Business Context & Time Coverage
    draft = st.session_state.get("qs_staged_draft")
    if draft is not None:
        st.subheader("步骤 3～6 · 核对字段识别、数据质量、业务背景与时间范围")
        info = draft["info"]
        col_drafts = draft["columns"]
        quality = draft["quality"]

        q1, q2, q3, q4 = st.columns(4)
        q1.metric("样本预览行数", f"{quality['rows_previewed']} 行")
        q2.metric("总字段数", f"{quality['column_count']} 列")
        q3.metric("识别时间字段", f"{len(quality['time_columns'])} 列")
        q4.metric(
            "识别数值/维度列",
            f"{len(quality['numeric_columns'])} / {len(quality['dimension_columns'])}",
        )

        if quality["sensitive_columns_flagged"]:
            st.warning(
                "检测到疑似敏感或个人隐私字段，已默认关闭分析授权："
                + ", ".join(quality["sensitive_columns_flagged"])
            )

        with st.expander("查看样本数据预览（前 10 行）", expanded=True):
            headers = [c["label"] for c in info["columns"]]
            st.dataframe(
                [dict(zip(headers, row, strict=True)) for row in info["preview"][:10]],
                hide_index=True,
            )

        st.markdown("**自动识别字段类型与质量摘要**")
        st.dataframe(
            [
                {
                    "字段标识 (英文)": c["name"],
                    "原始表头": c["label"],
                    "识别类型": c["type"],
                    "样本示例": c["sample_example"],
                    "样本缺失数": c["sample_missing"],
                    "默认授权分析": "是" if c["allowed"] else "否（默认保护）",
                }
                for c in col_drafts
            ],
            hide_index=True,
        )

        all_col_names = [str(c["name"]) for c in col_drafts]
        default_allowed = [str(c["name"]) for c in col_drafts if c["allowed"]]
        allowed_selected = st.multiselect(
            "允许参与 SQL 查询与指标计算的字段（未勾选字段将被引擎隔离保护）",
            all_col_names,
            default=default_allowed,
            format_func=lambda n: (
                f"{n}（{next(c['label'] for c in col_drafts if c['name'] == n)} · {next(c['type'] for c in col_drafts if c['name'] == n)}）"
            ),
            key=f"qs-allowed-{draft['file_id']}",
        )

        type_overrides: dict[str, str] = {}
        with st.expander("可选：修正个别字段的数据类型或主键"):
            valid_types = ["text", "integer", "decimal", "date", "timestamp", "boolean"]
            for c in col_drafts:
                cname = str(c["name"])
                type_overrides[cname] = st.selectbox(
                    f"{c['label']} ({cname})",
                    valid_types,
                    index=valid_types.index(str(c["type"])),
                    key=f"qs-type-{draft['file_id']}-{cname}",
                )
            pk_selected = st.multiselect(
                "声明唯一主键字段（可选；不确定时留空，系统将生成安全的内部行键）",
                all_col_names,
                default=[],
                key=f"qs-pk-{draft['file_id']}",
            )
        if not type_overrides:
            type_overrides = {str(c["name"]): str(c["type"]) for c in col_drafts}
            pk_selected = []

        meta_c1, meta_c2, meta_c3 = st.columns(3)
        src_label = meta_c1.text_input(
            "数据集显示名称",
            value=draft["filename"].rsplit(".", 1)[0][:40] or "自有业务数据集",
            key=f"qs-src-label-{draft['file_id']}",
        )
        src_id = meta_c2.text_input(
            "数据源标识（custom_ 开头）",
            value=draft["suggested_source_id"],
            key=f"qs-src-id-{draft['file_id']}",
        )
        table_name = meta_c3.text_input(
            "事实表英文名",
            value=draft["suggested_table"],
            key=f"qs-tbl-name-{draft['file_id']}",
        )
        grain_desc = st.text_input(
            "单行记录业务粒度说明",
            value="每行一条业务交易或事件记录",
            key=f"qs-grain-{draft['file_id']}",
        )
        business_ctx = st.text_area(
            "可选：填写业务背景与关注重点（仅保存在本地工作区，用于优化指标推荐与经营报告说明，不会外发）",
            placeholder="例如：城市出租车 2025 年 1 月运营记录，重点关注每日行程单量、计价器车费与记录收费趋势及高值日期分布。",
            height=72,
            key=f"qs-bctx-{draft['file_id']}",
        )

        effective_time_cols = [
            cname
            for cname in allowed_selected
            if type_overrides.get(cname) in {"date", "timestamp"}
        ]
        if effective_time_cols:
            primary_time_col = st.selectbox(
                "确认主业务时间字段",
                effective_time_cols,
                format_func=lambda n: (
                    f"{table_name}.{n}（{next(c['label'] for c in col_drafts if c['name'] == n)}）"
                ),
                key=f"qs-time-col-{draft['file_id']}",
            )
            bounds = quality["preview_date_bounds"].get(primary_time_col, {})
            default_cov_start = (
                date.fromisoformat(bounds["sample_min"])
                if "sample_min" in bounds
                else date(2025, 1, 1)
            )
            default_cov_end = (
                date.fromisoformat(bounds["sample_max"]) + timedelta(days=1)
                if "sample_max" in bounds
                else date(2025, 2, 1)
            )
            if bounds:
                st.caption(
                    f"样本观测到的日期范围：{bounds['sample_min']} 至 {bounds['sample_max']}（发布快照后将统计全表精确起止日期）。"
                )
            declare_cov = st.checkbox(
                "显式声明完整数据覆盖区间（仅当确认该区间内数据无漏采断档时勾选；不勾选则按未知覆盖保守处理空值）",
                value=False,
                key=f"qs-decl-cov-{draft['file_id']}",
            )
            cov_start = cov_end = None
            if declare_cov:
                dc1, dc2 = st.columns(2)
                cov_start = dc1.date_input(
                    "覆盖开始日（含）",
                    default_cov_start,
                    key=f"qs-cov-s-{draft['file_id']}",
                )
                cov_end = dc2.date_input(
                    "覆盖结束日（不含）",
                    default_cov_end,
                    key=f"qs-cov-e-{draft['file_id']}",
                )
        else:
            primary_time_col = None
            declare_cov = False
            cov_start = cov_end = None
            st.warning("当前未包含已授权的 date / timestamp 字段，请检查字段类型设置。")

        pub_col, discard_col = st.columns([0.75, 0.25])
        if pub_col.button(
            "📦 确认字段与质量并发布数据快照",
            type="primary",
            key=f"qs-publish-source-{draft['file_id']}",
        ):
            try:
                final_cols = [
                    {
                        "name": c["name"],
                        "label": c["label"],
                        "type": type_overrides.get(str(c["name"]), str(c["type"])),
                        "allowed": c["name"] in allowed_selected,
                    }
                    for c in col_drafts
                ]
                clean_src_id = src_id.strip()
                expected_rev = (
                    store.snapshot(clean_src_id).revision
                    if clean_src_id in store.sources()
                    else 0
                )
                full_time_ref = (
                    f"{table_name.strip()}.{primary_time_col}"
                    if primary_time_col
                    else None
                )
                spec = build_single_table_source_spec(
                    source_id=clean_src_id,
                    label=src_label,
                    table_name=table_name,
                    file_id=draft["file_id"],
                    grain=grain_desc,
                    columns=final_cols,
                    sheet=draft["sheet"],
                    primary_key=tuple(pk_selected),
                    coverage_field=full_time_ref if declare_cov else None,
                    coverage_start=cov_start if declare_cov else None,
                    coverage_end=cov_end if declare_cov else None,
                )
                snapshot = store.publish(spec, expected_rev)
                summary = inspect_published_source_summary(
                    store, spec.source_id, full_time_ref
                )
                save_source_context(
                    store,
                    spec.source_id,
                    business_context=business_ctx,
                    primary_time=summary.get("primary_time_field") or "",
                    observed_start=summary.get("observed_min_date"),
                    observed_end=summary.get("observed_max_date"),
                )
                st.session_state.pop("qs_staged_draft", None)
                st.session_state["qs_active_source"] = spec.source_id
                st.session_state["active_source"] = spec.source_id
                st.session_state[f"qs-summary-{spec.source_id}"] = summary
                st.session_state.pop(f"qs-rec-candidates-{spec.source_id}", None)
                st.success(
                    f"数据快照 {snapshot.id[:12]}...（版本 v{snapshot.revision}）已物化到受控 DuckDB！"
                )
                st.rerun()
            except (ValueError, OSError) as exc:
                show_error(exc)

        if discard_col.button("放弃此上传草稿", key=f"qs-discard-{draft['file_id']}"):
            store.discard(draft["file_id"])
            st.session_state.pop("qs_staged_draft", None)
            st.rerun()

    # Step 7-9: Post-publish Quality Summary, AI Metric Recommendation & Jump to Workbench
    existing_sources = store.sources()
    if existing_sources:
        st.divider()
        src_keys = list(existing_sources)
        default_idx = src_keys.index(active_source) if active_source in src_keys else 0
        chosen_source = st.selectbox(
            "当前配置中的已发布数据源",
            src_keys,
            index=default_idx,
            format_func=lambda k: f"{existing_sources[k]} ({k})",
            key="qs-published-source-select",
        )
        st.session_state["qs_active_source"] = chosen_source

        summary = st.session_state.get(f"qs-summary-{chosen_source}")
        if summary is None:
            meta_saved = load_source_context(store, chosen_source)
            summary = inspect_published_source_summary(
                store, chosen_source, meta_saved.get("primary_time") or None
            )
            st.session_state[f"qs-summary-{chosen_source}"] = summary

        s1, s2, s3, s4 = st.columns(4)
        s1.metric("已物化总行数", f"{summary['total_rows']:,} 行")
        s2.metric("全表缺失单元格", f"{summary['total_missing_cells']:,}")
        obs_span = (
            f"{summary['observed_min_date']} ~ {summary['observed_max_date']}"
            if summary.get("observed_min_date")
            else "未检测到日期"
        )
        s3.metric("实际观测日期覆盖", obs_span)
        s4.metric(
            "覆盖声明状态",
            "已声明完整覆盖"
            if summary.get("declared_coverage")
            else "未声明（按实测记录统计）",
        )
        if summary.get("time_profile_evidence"):
            ev = summary["time_profile_evidence"]
            st.caption(
                f"质量核验受控查询：Query ID `{ev['query_id']}` · 快照 `{ev['snapshot_id'][:12]}...` · 主时间字段 `{summary['primary_time_field']}`"
            )

        st.subheader("步骤 7～8 · 推荐业务指标、修改与批量发布")
        published_ids = _render_metric_recommendations_panel(
            store, chosen_source, key_prefix="qs"
        )

        if published_ids:
            st.divider()
            st.subheader("步骤 9 · 进入统一 AI 商业分析工作台")
            st.markdown(
                f"数据源 **{existing_sources[chosen_source]}** 已就绪（共发布 **{len(published_ids)}** 项可复核业务指标）。"
                "现在可以直接用自然语言提问、自动生成可调节 BI 看板并导出带查询证据的经营诊断报告。"
            )
            if st.button(
                "🚀 直接进入 AI 商业分析工作台 →",
                type="primary",
                key=f"qs-goto-workbench-{chosen_source}",
            ):
                st.session_state["active_source"] = chosen_source
                if summary.get("suggested_window"):
                    st.session_state[f"wb-window-{chosen_source}"] = summary[
                        "suggested_window"
                    ]
                st.session_state["nav_page"] = "AI Analyst"
                st.rerun()


def unified_custom_workbench(service, source: str):
    """Unified natural-language analytics, interactive BI dashboard, and strategy report."""
    store = service.studio()
    snapshot = store.snapshot(source)
    published = metrics(store, source)
    meta = load_source_context(store, source)
    summary_key = f"qs-summary-{source}"
    if summary_key not in st.session_state:
        st.session_state[summary_key] = inspect_published_source_summary(
            store, source, meta.get("primary_time") or None
        )
    summary = st.session_state[summary_key]

    st.markdown(
        f"""
        <div class="dp-hero">
            <h4>📊 {snapshot.definition.label} · 智能商业分析工作台</h4>
            <p>数据源 <code>{source}</code> · 快照 <code>{snapshot.id[:12]}...</code> (v{snapshot.revision}) ·
            已物化 <strong>{summary["total_rows"]:,}</strong> 行 ·
            观测时间范围 <strong>{summary.get("observed_min_date") or "未知"} 至 {summary.get("observed_max_date") or "未知"}</strong></p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if not published:
        st.warning(
            "该数据源尚未发布业务指标。请先在快速开始或 Metric Studio 确认并发布指标。"
        )
        if st.button("前往快速开始配置指标", type="primary"):
            st.session_state["qs_active_source"] = source
            st.session_state["nav_page"] = "Quick Start"
            st.rerun()
        return

    ordered_specs = sorted(
        published.values(),
        key=lambda pair: (pair[1].value.op == "avg", pair[1].id),
    )
    metric_labels = [spec.label for _, spec in ordered_specs]
    st.caption(
        "已发布可用指标："
        + "、".join(f"{spec.label} ({mid})" for mid, (_, spec) in published.items())
    )

    # Determine sensible default date window from observed source dates
    saved_win = st.session_state.get(f"wb-window-{source}") or summary.get(
        "suggested_window"
    )
    default_start = (
        date.fromisoformat(saved_win["start"])
        if saved_win and saved_win.get("start")
        else date(2025, 1, 1)
    )
    default_end = (
        date.fromisoformat(saved_win["end"])
        if saved_win and saved_win.get("end")
        else date(2025, 2, 1)
    )

    if len(metric_labels) >= 2:
        default_question = f"分析{metric_labels[0]}和{metric_labels[1]}的表现与时间趋势，并给出经营诊断建议"
    else:
        default_question = (
            f"分析{metric_labels[0]}的整体表现、趋势与分组结构，并给出经营诊断建议"
        )

    with st.form(f"unified-custom-form-{source}"):
        question = st.text_input(
            "提出业务问题（支持单指标、多指标、时间趋势、同环比对比、维度拆解与经营诊断）",
            value=default_question,
            key=f"wb-q-{source}",
        )
        c1, c2, c3, c4 = st.columns(4)
        win_start = c1.date_input(
            "分析开始日（含）", default_start, key=f"wb-start-{source}"
        )
        win_end = c2.date_input(
            "分析结束日（不含）", default_end, key=f"wb-end-{source}"
        )
        grain_choice = c3.selectbox(
            "趋势粒度",
            ["auto", "day", "week", "month"],
            format_func={
                "auto": "自动匹配窗口跨度",
                "day": "按日 (day)",
                "week": "按周 (week)",
                "month": "按月 (month)",
            }.__getitem__,
            key=f"wb-grain-{source}",
        )
        mode_choice = c4.selectbox(
            "分析执行模式",
            ["offline", "deepseek"],
            format_func={
                "offline": "本地确定性分析（零外发）",
                "deepseek": "AI 模型自主分析（需宿主许可）",
            }.__getitem__,
            key=f"wb-mode-{source}",
        )
        submitted = st.form_submit_button("🔍 开始智能商业分析", type="primary")

    bundle_key = f"wb-result-{source}"
    board_state_key = f"wb-board-{source}"

    if submitted:
        try:
            window_spec = WindowSpec(start=win_start, end=win_end)
            with st.spinner(
                "正在解析业务口径、执行受控 DuckDB 查询并生成看板与经营诊断..."
            ):
                bundle = run_unified_workbench_analysis(
                    service,
                    source,
                    question,
                    window_spec,
                    grain=None if grain_choice == "auto" else grain_choice,
                    mode=mode_choice,
                )
            st.session_state[bundle_key] = bundle
            st.session_state[board_state_key] = {
                "version": 0,
                "spec": bundle["dashboard_spec"],
                "run": bundle["dashboard_run"],
            }
        except (ValueError, OSError, ModelError) as exc:
            show_error(exc)

    bundle = st.session_state.get(bundle_key)
    if not bundle:
        st.info(
            "输入自然语言业务问题并点击「开始智能商业分析」，即可查看指标结果、交互式 BI 看板与经营策略报告。"
        )
        return

    tab_analysis, tab_board, tab_strategy, tab_export = st.tabs(
        [
            "📈 分析结果与经营图表",
            "📊 交互式 BI 看板（可调节与保存）",
            "💡 经营诊断与策略建议",
            "📥 保存与导出报告",
        ]
    )

    with tab_analysis:
        intent = bundle["intent"]
        st.subheader("系统理解的业务口径")
        st.caption(
            f"识别问题：{intent['question']} · 趋势粒度：`{intent['grain']}` · "
            f"拆解维度：{intent.get('dimension_label') or '未指定（总体分析）'}"
        )
        kpi_tasks = [
            t for t in bundle["tasks"] if t["request"]["kind"] in {"kpi", "compare"}
        ]
        if kpi_tasks:
            cols = st.columns(min(4, len(kpi_tasks)))
            for idx, ktask in enumerate(kpi_tasks[:4]):
                mid = ktask["request"]["metric"]
                unit = published[mid][1].unit if mid in published else "count"
                label = published[mid][1].label if mid in published else mid
                row0 = ktask["result"]["rows"][0] if ktask["result"]["rows"] else {}
                delta_str = None
                if (
                    ktask["request"]["kind"] == "compare"
                    and row0.get("change_percent") is not None
                ):
                    delta_str = format_display_value(row0["change_percent"], "%")
                cols[idx % len(cols)].metric(
                    label,
                    format_display_value(row0.get("value"), unit),
                    delta=delta_str,
                )

        with st.expander("查看完整指标口径定义与数据覆盖状态", expanded=False):
            st.dataframe(
                [
                    {
                        "指标 ID": sc["metric_id"],
                        "指标名称": sc["label"],
                        "版本": f"v{sc['version']}",
                        "事实表": sc["fact"],
                        "时间字段": sc["time_field"],
                        "单位": sc["unit"],
                        "目标区间": f"[{sc['target_window']['start']}, {sc['target_window']['end']})",
                        "覆盖声明": (
                            f"[{sc['declared_coverage']['start']}, {sc['declared_coverage']['end']})"
                            if sc["declared_coverage"]
                            else "未显式声明（按已观测记录统计）"
                        ),
                    }
                    for sc in bundle["scope_cards"]
                ],
                hide_index=True,
            )

        # Render trend and breakdown charts from executed tasks
        for task in bundle["tasks"]:
            req = task["request"]
            res = task["result"]
            kind = req["kind"]
            if kind in {"kpi", "compare"} or not res.get("rows"):
                continue
            mid = req["metric"]
            mspec = published[mid][1]
            rows = res["rows"]
            keys = [" / ".join(str(x) for x in r["key"]) for r in rows]
            vals = [
                float(Fraction(str(r["value"]))) if r.get("value") is not None else None
                for r in rows
            ]
            st.subheader(
                f"{mspec.label} · {'时间趋势' if kind == 'trend' else '维度拆解 / 排名'}"
            )
            if kind == "trend":
                fig = go.Figure(
                    go.Scatter(
                        x=keys,
                        y=vals,
                        mode="lines+markers",
                        line={"color": _CHART_PRIMARY, "width": 2.5},
                    )
                )
            elif kind == "dimension_compare":
                fig = go.Figure()
                base_vals = [
                    float(Fraction(str(r["baseline"])))
                    if r.get("baseline") is not None
                    else None
                    for r in rows
                ]
                fig.add_bar(x=keys, y=base_vals, name="基期", marker_color="#94a3b8")
                fig.add_bar(x=keys, y=vals, name="本期", marker_color=_CHART_PRIMARY)
                fig.update_layout(barmode="group")
            else:
                fig = go.Figure(go.Bar(x=keys, y=vals, marker_color=_CHART_PRIMARY))
            fig.update_layout(height=320, margin={"l": 16, "r": 16, "t": 20, "b": 24})
            st.plotly_chart(fig, width="stretch")
            with st.expander(f"查看数据明细表（{task['id']} · {kind}）"):
                st.dataframe(rows, hide_index=True)

        with st.expander(
            "🔍 分析过程与受控查询证据链（Query ID / Snapshot / SQL SHA-256）"
        ):
            for task in bundle["tasks"]:
                res = task["result"]
                st.markdown(
                    f"**{task['id']}** · 算子 `{task['request']['kind']}` · 指标 `{task['request']['metric']}` · 状态 `{res['status']}`"
                )
                st.dataframe(res["evidence"], hide_index=True)

    with tab_board:
        board_ctx = st.session_state.get(
            board_state_key,
            {
                "version": 0,
                "spec": bundle["dashboard_spec"],
                "run": bundle["dashboard_run"],
            },
        )
        spec_dict = board_ctx["spec"]
        saved_ver = board_ctx["version"]

        st.subheader("交互式 BI 看板调节与联动重算")
        b_col1, b_col2, b_col3, b_col4 = st.columns(4)
        new_board_title = b_col1.text_input(
            "看板标题",
            value=spec_dict["title"],
            key=f"wb-btitle-{source}",
        )
        b_start = b_col2.date_input(
            "全局开始日",
            date.fromisoformat(spec_dict["window"]["start"]),
            key=f"wb-bstart-{source}",
        )
        b_end = b_col3.date_input(
            "全局结束日（不含）",
            date.fromisoformat(spec_dict["window"]["end"]),
            key=f"wb-bend-{source}",
        )
        b_grain = b_col4.selectbox(
            "统一趋势时间粒度",
            ["day", "week", "month"],
            index=["day", "week", "month"].index(
                next(
                    (
                        c["query"].get("grain", "day")
                        for c in spec_dict["components"]
                        if c["query"]["kind"] == "trend"
                    ),
                    "day",
                )
            ),
            key=f"wb-bgrain-{source}",
        )
        b_filter_text = st.text_input(
            "可选：全局维度筛选（格式：表名.字段名=值，留空表示全量）",
            value="",
            key=f"wb-bfilter-{source}",
        )

        act1, act2, act3 = st.columns(3)
        if act1.button(
            "🔄 应用条件并重新计算看板", type="primary", key=f"wb-brecalc-{source}"
        ):
            try:
                updated_spec = json.loads(json.dumps(spec_dict))
                updated_spec["title"] = new_board_title.strip() or spec_dict["title"]
                updated_spec["window"] = {
                    "start": b_start.isoformat(),
                    "end": b_end.isoformat(),
                }
                for comp in updated_spec["components"]:
                    comp["query"]["window"] = updated_spec["window"]
                    if comp["query"]["kind"] == "trend":
                        comp["query"]["grain"] = b_grain
                validated_spec = DashboardSpec.model_validate(updated_spec)
                filters_tuple = ()
                if b_filter_text.strip():
                    if "=" not in b_filter_text:
                        raise ValueError("维度筛选格式应为 表名.字段名=值")
                    f_field, f_val = b_filter_text.split("=", 1)
                    filters_tuple = (
                        Filter(field=f_field.strip(), value=f_val.strip()),
                    )
                new_run = service.dashboard(
                    validated_spec,
                    window=WindowSpec(start=b_start, end=b_end),
                    filters=filters_tuple,
                )
                board_ctx["spec"] = validated_spec.model_dump(mode="json")
                board_ctx["run"] = new_run
                st.session_state[board_state_key] = board_ctx
                st.success("看板已基于最新窗口与粒度重新执行受控 SQL 计算！")
            except (ValueError, OSError) as exc:
                show_error(exc)

        if act2.button("💾 保存看板到工作区", key=f"wb-bsave-{source}"):
            try:
                updated_spec = json.loads(json.dumps(board_ctx["spec"]))
                updated_spec["title"] = new_board_title.strip() or updated_spec["title"]
                validated_spec = DashboardSpec.model_validate(updated_spec)
                existing_boards = dashboard_versions(store)
                expected_v = existing_boards.get(validated_spec.id, 0)
                new_v = save_dashboard(store, validated_spec, expected_v)
                board_ctx["version"] = new_v
                board_ctx["spec"] = validated_spec.model_dump(mode="json")
                st.session_state[board_state_key] = board_ctx
                st.success(
                    f"看板 `{validated_spec.id}` v{new_v} 已持久化保存！重启后仍可在看板工作台恢复。"
                )
            except (ValueError, OSError) as exc:
                show_error(exc)

        act3.caption(
            f"看板 ID：`{board_ctx['spec']['id']}` · 已保存版本：{('v' + str(saved_ver)) if saved_ver else '未保存草稿'}"
        )
        st.divider()
        show_board(board_ctx["run"])

    with tab_strategy:
        ai_rep = bundle.get("ai_strategy_report")
        diag = bundle["diagnosis"]
        if ai_rep and ai_rep.get("strategy", {}).get("markdown"):
            st.markdown(
                '<span class="dp-badge dp-badge-amber">AI 模型自主策略报告 (autonomous_model)</span>',
                unsafe_allow_html=True,
            )
            st.markdown(ai_rep["strategy"]["markdown"])
        else:
            if ai_rep and ai_rep.get("status") != "completed":
                st.warning(
                    f"外部模型运行状态：{ai_rep.get('status')}（停止原因：{ai_rep.get('stop_reason')}）。以下展示本地确定性证据诊断报告："
                )
            st.markdown(
                '<span class="dp-badge dp-badge-teal">本地确定性经营诊断与策略报告 (local_deterministic · 数据零外发)</span>',
                unsafe_allow_html=True,
            )
            st.markdown(diag["markdown"])

    with tab_export:
        st.subheader("保存与导出分析报告")
        active_md = (
            bundle["ai_strategy_report"]["strategy"]["markdown"]
            if bundle.get("ai_strategy_report")
            and bundle["ai_strategy_report"].get("strategy", {}).get("markdown")
            else bundle["diagnosis"]["markdown"]
        )
        dl1, dl2, dl3 = st.columns(3)
        dl1.download_button(
            "📄 下载商业分析与策略报告 (.md)",
            active_md,
            f"{source}-analysis-report.md",
            "text/markdown",
            key=f"wb-dl-md-{source}",
        )
        dl2.download_button(
            "📊 下载当前看板结果与证据 (.json)",
            json.dumps(
                st.session_state.get(board_state_key, {"run": bundle["dashboard_run"]})[
                    "run"
                ],
                ensure_ascii=False,
                indent=2,
            ),
            f"{source}-dashboard.json",
            "application/json",
            key=f"wb-dl-board-{source}",
        )
        dl3.download_button(
            "🗂️ 下载完整审计证据包 (.json)",
            json.dumps(bundle, ensure_ascii=False, indent=2),
            f"{source}-audit-bundle.json",
            "application/json",
            key=f"wb-dl-bundle-{source}",
        )

        if st.button(
            "💾 同时将报告导出保存到本地工作区目录（exports/）",
            key=f"wb-save-disk-{source}",
        ):
            saved_paths = export_report_to_workspace(
                store, f"{source}_business_report", active_md, bundle
            )
            st.session_state[f"wb-exported-{source}"] = saved_paths
            st.success(f"报告已写入本地磁盘：`{saved_paths['markdown_path']}`")

        if exported := st.session_state.get(f"wb-exported-{source}"):
            st.caption(
                f"已导出本地文件：Markdown `{exported['markdown_path']}` ｜ JSON `{exported['json_path']}`"
            )
            if Path(exported["markdown_path"]).is_file():
                with st.expander("直接查看已落盘的本地报告文件内容"):
                    st.code(
                        Path(exported["markdown_path"]).read_text(encoding="utf-8"),
                        language="markdown",
                    )


def data_studio(store):
    st.header("🗄️ Data Studio（高级数据源与多表配置）")
    st.caption(
        "支持单表与多表主外键关系声明、自定义 JSON Schema 与历史不可变快照恢复。首次单表快速接入推荐使用「快速开始」。"
    )
    upload = st.file_uploader(
        "选择数据表", type=["csv", "xlsx", "parquet"], max_upload_size=32
    )
    sheet = st.text_input("工作表名称（多工作表 XLSX 必填）")
    drafts = st.session_state.setdefault("studio_drafts", [])
    if st.button("检查文件", disabled=upload is None or len(drafts) >= 8):
        try:
            upload.seek(0)
            file_id = store.add(upload, upload.name.rsplit(".", 1)[-1].lower())
            info = store.inspect(file_id, sheet or None)
            drafts.append((file_id, sheet or None, info))
        except (ValueError, OSError) as exc:
            show_error(exc)
    for file_id, _, info in drafts:
        with st.expander(f"表 {file_id[:8]} · {info['rows_previewed']} 行预览"):
            st.dataframe(
                [
                    dict(
                        zip([col["label"] for col in info["columns"]], row, strict=True)
                    )
                    for row in info["preview"]
                ]
            )
            st.dataframe(info["columns"])
            if st.button("移除此草稿", key=f"remove-{file_id}"):
                store.discard(file_id)
                drafts[:] = [item for item in drafts if item[0] != file_id]
                st.rerun()
    if drafts:
        seed = {
            "source_id": "custom_business",
            "label": "业务数据",
            "timezone": "UTC",
            "relations": [],
            "tables": [
                {
                    "name": f"table_{index + 1}",
                    "grain": "每行一条业务记录",
                    "file_id": file_id,
                    "sheet": sheet,
                    "columns": [
                        {key: col[key] for key in ("name", "label", "type")}
                        | {"allowed": not is_sensitive}
                        for col in info["columns"]
                        for is_sensitive in (
                            any(
                                m in str(col["label"]).casefold()
                                for m in ("password", "secret", "token", "密码", "密钥")
                            ),
                        )
                    ],
                    "primary_key": [],
                }
                for index, (file_id, sheet, info) in enumerate(drafts)
            ],
        }
        st.caption(
            "确认类型后，为允许分析的字段设置 allowed=true。主键由 primary_key 指定，多表关系由 relations 声明。"
        )
        raw = json_editor(
            "数据源配置", seed, f"source-config-{','.join(item[0] for item in drafts)}"
        )
        version = st.number_input("预期当前来源版本（新来源为 0）", min_value=0)
        if st.button("发布新快照", type="primary"):
            try:
                snapshot = store.publish(
                    SourceSpec.model_validate_json(raw), int(version)
                )
                drafts.clear()
                st.success(f"快照 {snapshot.id} 已发布。")
                st.json(snapshot.profile)
            except (ValueError, OSError) as exc:
                show_error(exc)
    sources = store.sources()
    if sources:
        source = st.selectbox(
            "已注册数据源", list(sources), format_func=sources.__getitem__
        )
        snapshot = store.snapshot(source)
        st.caption(f"当前快照 {snapshot.id} · 来源版本 {snapshot.revision}")
        st.json(snapshot.profile)
        st.json(snapshot.definition.model_dump(mode="json"), expanded=False)
        versions = store.versions(source)
        previous = st.selectbox("可恢复快照", versions)
        if st.button("恢复快照", disabled=previous == snapshot.id):
            try:
                store.restore(source, previous, snapshot.revision)
                st.rerun()
            except ValueError as exc:
                show_error(exc)


def metric_studio(store):
    st.header("📐 Metric Studio（语义层与指标中心）")
    sources = store.sources()
    if not sources:
        st.info(
            "尚未发布自定义数据源。请先在「快速开始」或「Data Studio」上传并发布数据。"
        )
        return
    source = st.selectbox("指标数据源", list(sources), format_func=sources.__getitem__)
    snapshot = store.snapshot(source)

    tab_rec, tab_adv = st.tabs(["✨ 智能指标推荐与批量发布", "🛠️ 高级指标 JSON 定义"])
    with tab_rec:
        _render_metric_recommendations_panel(store, source, key_prefix="ms")

    with tab_adv:
        published = metrics(store, source)
        with st.expander("受控外部模型模板推荐（仅限已签发出站策略的合成源）"):
            from datapilot.studio.analyst_service import metric_draft

            request = st.text_input("指标业务问题（仅获准内容出站）", max_chars=120)
            if st.button("生成受控模板草稿"):
                try:
                    st.json(metric_draft(store, source, request))
                    st.caption("这是草稿，由用户确认后发布。")
                except (ValueError, ModelError, OSError) as exc:
                    show_error(exc)
        chosen = st.selectbox("编辑已发布指标", ["新指标", *published])
        fact = next(
            (
                table
                for table in snapshot.definition.tables
                if any(c.allowed for c in table.columns)
            ),
            None,
        )
        if fact is None:
            st.info("此快照尚无可分析字段。")
            return
        dates = [
            col
            for col in fact.columns
            if col.allowed and col.type in {"date", "timestamp"}
        ]
        seed = {
            "id": "business_count",
            "label": "业务记录量",
            "description": "有效记录数",
            "fact": fact.name,
            "time": f"{fact.name}.{dates[0].name if dates else 'date_field'}",
            "value": {"op": "count_rows"},
            "unit": "count",
            "dimensions": [],
            "disclose": False,
        }
        version, value = published.get(chosen, (0, None))
        st.caption(
            "支持 sum、avg、count_rows、count、count_distinct。使用 combine=ratio 及 other 声明比率。"
        )
        st.json(
            {
                table.name: {
                    col.name: col.label for col in table.columns if col.allowed
                }
                for table in snapshot.definition.tables
            },
            expanded=False,
        )
        raw = json_editor(
            "指标定义",
            value.model_dump(mode="json") if value else seed,
            f"metric-config-{source}-{chosen}-{version}",
        )
        if st.button("确认并发布指标", type="primary"):
            try:
                result = save_metric(
                    store, source, MetricSpec.model_validate_json(raw), version
                )
                st.success(f"指标版本 v{result} 已发布。")
            except (ValueError, OSError) as exc:
                show_error(exc)


def operator_studio(service):
    from datapilot.studio.operators import OperatorRequest

    store = service.studio()
    sources = store.sources()
    if not sources:
        st.info("在 Data Studio 中先发布一个数据源。")
        return
    source = st.selectbox("分析数据源", list(sources), format_func=sources.__getitem__)
    published = metrics(store, source)
    chosen = st.selectbox("已发布指标", list(published) or [None])
    kind = st.selectbox(
        "算子",
        (
            "kpi",
            "trend",
            "breakdown",
            "compare",
            "dimension_compare",
            "contribution",
            "top",
            "bottom",
            "rank",
            "pareto",
            "profile",
            "funnel",
            "retention",
            "anomaly",
        ),
    )
    today = date.today()
    seed = {
        "kind": kind,
        "source": source,
        "window": {
            "start": str(today.replace(day=1)),
            "end": str(today + timedelta(days=1)),
        },
    }
    if chosen:
        seed["metric"] = chosen
        seed["metric_version"] = published[chosen][0]
    raw = json_editor("分析参数", seed, f"operator-{source}-{chosen}-{kind}")
    if st.button("分析自定义数据"):
        try:
            request = OperatorRequest.model_validate_json(raw)
            result = service.operator(request)
            st.write(f"状态 {result['status']} · 快照 {result['snapshot']}")
            with st.expander("分析口径与数据覆盖"):
                st.json(result.get("scope", {}))
            st.dataframe(result["rows"])
            with st.expander("查询证据"):
                st.json(result["evidence"])
        except (ValueError, OSError) as exc:
            show_error(exc)


def show_board(run):
    columns = None
    used = 12
    for component in run["components"]:
        width = component["width"]
        if width == 12 or used + width > 12:
            columns = st.columns([width, 12 - width]) if width < 12 else None
            used = 0
        area = st.container() if columns is None else columns[int(used > 0)]
        used += width
        with area:
            data = component["data"]
            rows, kind = data["rows"], component["chart"]
            unit = (
                data.get("unit")
                or data.get("scope", {}).get("definition", {}).get("unit")
                or "count"
            )
            if kind == "kpi":
                val_raw = rows[0].get("value") if rows else None
                st.metric(
                    component["title"],
                    format_display_value(val_raw, unit)
                    if val_raw is not None
                    else "不可计算",
                )
            else:
                st.subheader(component["title"])
                if data["status"] != "ok":
                    st.warning(f"数据状态 {data['status']}，请检查时间覆盖和空值说明。")
                if not rows:
                    st.info(f"当前筛选条件下无记录（状态：{data['status']}）")
                    continue
                numbers = [
                    float(Fraction(row["value"]))
                    if row.get("value") is not None
                    else None
                    for row in rows
                ]
                keys = [" / ".join(str(item) for item in row["key"]) for row in rows]
                if kind == "line":
                    fig = go.Figure(
                        go.Scatter(
                            x=keys,
                            y=numbers,
                            mode="lines+markers",
                            line={"color": _CHART_PRIMARY, "width": 2.5},
                        )
                    )
                    fig.update_layout(
                        height=300, margin={"l": 12, "r": 12, "t": 16, "b": 20}
                    )
                    st.plotly_chart(fig, width="stretch")
                elif kind == "funnel":
                    st.plotly_chart(
                        go.Figure(go.Funnel(y=keys, x=[row["count"] for row in rows])),
                        width="stretch",
                    )
                elif kind == "retention":
                    st.plotly_chart(
                        go.Figure(
                            go.Heatmap(x=["留存率 %"], y=keys, z=[[n] for n in numbers])
                        ),
                        width="stretch",
                    )
                    st.dataframe(rows, hide_index=True)
                elif kind in {"bar", "stack", "rank", "contribution"}:
                    if kind == "stack" and all(len(row["key"]) == 2 for row in rows):
                        figure = go.Figure()
                        for layer in sorted({str(row["key"][1]) for row in rows}):
                            pairs = [
                                (row["key"][0], n)
                                for row, n in zip(rows, numbers, strict=True)
                                if str(row["key"][1]) == layer
                            ]
                            figure.add_bar(
                                x=[p[0] for p in pairs],
                                y=[p[1] for p in pairs],
                                name=layer,
                            )
                        figure.update_layout(barmode="stack")
                    else:
                        colors = [
                            _CHART_NEGATIVE
                            if n is not None and n < 0
                            else _CHART_PRIMARY
                            for n in numbers
                        ]
                        figure = go.Figure(
                            go.Bar(x=keys, y=numbers, marker_color=colors)
                        )
                    figure.update_layout(
                        height=300, margin={"l": 12, "r": 12, "t": 16, "b": 20}
                    )
                    st.plotly_chart(figure, width="stretch")
                else:
                    st.dataframe(rows, hide_index=True)
            with st.expander(f"口径与查询证据 · {component['id']}"):
                st.caption(f"查询窗口：{data.get('window')}")
                if data.get("evidence"):
                    st.dataframe(data["evidence"], hide_index=True)
                if data.get("scope"):
                    st.json(data["scope"], expanded=False)
    st.download_button(
        "下载看板分析报告 (.json)",
        json.dumps(run, ensure_ascii=False, indent=2),
        "dashboard-report.json",
        "application/json",
        key=f"dl-board-{run.get('dashboard', 'current')}-{uuid4().hex[:6]}",
    )


def dashboard_studio(service):
    from datapilot.studio.analyst_service import draft_board

    st.header("📊 Dashboard Studio（专业看板设计器）")
    store = service.studio()
    sources = store.sources()
    if not sources:
        st.info("尚未发布自定义数据。请先从「快速开始」上传数据并发布指标。")
        return
    source = st.selectbox("看板来源", list(sources), format_func=sources.__getitem__)
    snapshot = store.snapshot(source)
    available = metrics(store, source)
    meta = load_source_context(store, source)
    default_w_start = meta.get("observed_start") or "2025-02-01"
    default_w_end = (
        (date.fromisoformat(meta["observed_end"]) + timedelta(days=1)).isoformat()
        if meta.get("observed_end")
        else "2025-03-01"
    )
    versions = dashboard_versions(store)
    saved = st.selectbox("恢复已有看板", ["新看板", *versions])
    mode = f"board-{source}-{saved}"
    state = st.session_state
    col_load, col_auto = st.columns(2)
    if col_load.button("📂 加载选中看板", disabled=saved == "新看板"):
        try:
            version, spec = load_dashboard(store, saved)
            if spec.source != source:
                raise ValueError("该看板绑定在其他数据源上，请先切换看板来源。")
            state[mode] = (version, spec.model_dump(mode="json"))
        except (ValueError, OSError) as exc:
            show_error(exc)
    if col_auto.button("✨ 按已发布指标一键生成默认看板草稿", disabled=not available):
        try:
            auto_spec = build_workbench_dashboard_spec(
                store,
                source,
                WindowSpec(
                    start=date.fromisoformat(default_w_start),
                    end=date.fromisoformat(default_w_end),
                ),
            )
            state[mode] = (0, auto_spec.model_dump(mode="json"))
            st.rerun()
        except (ValueError, OSError) as exc:
            show_error(exc)
    if mode not in state:
        state[mode] = (
            0,
            {
                "id": "board_" + uuid4().hex[:8],
                "title": f"{snapshot.definition.label}看板",
                "source": source,
                "snapshot": snapshot.id,
                "components": [],
                "window": {"start": default_w_start, "end": default_w_end},
            },
        )
    version, draft = state[mode]
    with st.expander("受控外部 AI 生成看板草稿（仅限已签发出站策略的来源）"):
        objective = st.text_input("看板需求（仅获准内容出站）", max_chars=120)
        if st.button("请求 AI 看板草稿"):
            try:
                proposed = draft_board(
                    store,
                    source,
                    WindowSpec.model_validate(draft["window"]),
                    objective,
                )
                state[mode] = (0, proposed.model_dump(mode="json"))
                st.rerun()
            except (ValueError, OSError, ModelError) as exc:
                show_error(exc)
    if draft["snapshot"] != snapshot.id:
        st.warning("此看板固定到其他快照。恢复来源版本或创建新看板。")
    st.caption(f"快照 {draft['snapshot']} · 保存版本 {version}")

    add_c1, add_c2, add_c3, add_c4 = st.columns(4)
    selected = add_c1.selectbox("添加组件的指标", list(available) or [None])
    kind = add_c2.selectbox(
        "组件分析算子",
        ["kpi", "trend", "breakdown", "rank", "contribution", "funnel", "retention"],
    )
    default_charts = {
        "kpi": "kpi",
        "trend": "line",
        "breakdown": "bar",
        "rank": "rank",
        "contribution": "contribution",
        "funnel": "funnel",
        "retention": "retention",
    }
    chart = add_c3.selectbox(
        "图表形式",
        [default_charts[kind], "table"]
        if kind not in {"trend", "breakdown"}
        else [default_charts[kind], "table", "stack"],
    )
    width = add_c4.selectbox("列宽（12 栅格）", [12, 6, 4, 8])
    dim_c1, dim_c2 = st.columns(2)
    dims = dim_c1.multiselect(
        "业务维度",
        available[selected][1].dimensions if selected else (),
        max_selections=2,
    )
    grain = dim_c2.selectbox("时间粒度", ["month", "week", "day"])
    if st.button(
        "➕ 添加组件到看板", disabled=not selected or len(draft["components"]) >= 8
    ):
        draft["components"].append(
            {
                "id": "view_" + uuid4().hex[:8],
                "title": f"{available[selected][1].label} ({kind})",
                "chart": chart,
                "width": width,
                "query": {
                    "kind": kind,
                    "source": source,
                    "snapshot": draft["snapshot"],
                    "metric": selected,
                    "metric_version": available[selected][0],
                    "window": draft["window"],
                    "dimensions": dims,
                    "grain": grain,
                },
            }
        )
    if draft["components"]:
        component = st.selectbox(
            "调整已有组件顺序", [item["id"] for item in draft["components"]]
        )
        position = next(
            i for i, item in enumerate(draft["components"]) if item["id"] == component
        )
        actions = st.columns(2)
        if actions[0].button("⬆️ 上移组件", disabled=position == 0):
            draft["components"][position - 1], draft["components"][position] = (
                draft["components"][position],
                draft["components"][position - 1],
            )
        if actions[1].button("🗑️ 删除组件"):
            draft["components"].pop(position)

    fingerprint = json.dumps(draft, ensure_ascii=False, sort_keys=True)
    with st.expander("高级：编辑声明式 DashboardSpec JSON"):
        raw = json_editor(
            "DashboardSpec（可编辑图表、事件映射和联动规则）",
            draft,
            mode + sha256(fingerprint.encode()).hexdigest()[:10],
        )

    f1, f2, f3 = st.columns(3)
    start = f1.date_input("全局开始日", date.fromisoformat(draft["window"]["start"]))
    end = f2.date_input(
        "全局结束日（不含）", date.fromisoformat(draft["window"]["end"])
    )
    global_filter = f3.text_input("全局维度过滤（可选，字段=值）")
    l1, l2 = st.columns(2)
    linked_origin = l1.text_input("联动来源组件 ID（可选）")
    linked_filter = l2.text_input("选择值／下钻（可选，字段=值）")

    btn1, btn2 = st.columns(2)
    if btn1.button("💾 保存看板", type="primary"):
        try:
            spec = DashboardSpec.model_validate_json(raw)
            expected_v = dashboard_versions(store).get(spec.id, 0)
            version = save_dashboard(store, spec, expected_v)
            state[mode] = (version, spec.model_dump(mode="json"))
            st.success(f"已保存 {spec.id} v{version}")
        except (ValueError, OSError) as exc:
            show_error(exc)
    if btn2.button("🔄 重新计算看板"):
        state.pop(mode + "-run", None)
        try:
            spec = DashboardSpec.model_validate_json(raw)

            def condition(text):
                field, value = text.split("=", 1)
                return Filter(field=field.strip(), value=value.strip())

            result = service.dashboard(
                spec,
                window=WindowSpec(start=start, end=end),
                filters=(condition(global_filter),) if global_filter else (),
                selection=(linked_origin, condition(linked_filter))
                if linked_origin and linked_filter
                else None,
            )
            state[mode + "-run"] = (
                raw,
                start,
                end,
                global_filter,
                linked_origin,
                linked_filter,
                result,
            )
        except (ValueError, OSError) as exc:
            show_error(exc)
    recent = state.get(mode + "-run")
    if recent and recent[:-1] == (
        raw,
        start,
        end,
        global_filter,
        linked_origin,
        linked_filter,
    ):
        show_board(recent[-1])


def strategy_studio(service):
    from datapilot.studio.workflow import AnalysisInput

    store = service.studio()
    available = store.sources()
    st.header("💡 Strategy Advisor（多步诊断与策略顾问）")
    if not available:
        st.info("请先在「快速开始」或「Data Studio」发布数据并确认业务指标。")
        return
    source = st.selectbox(
        "经营分析数据源", list(available), format_func=available.__getitem__
    )
    snapshot = store.snapshot(source)
    published = metrics(store, source)
    meta = load_source_context(store, source)
    def_start = (
        date.fromisoformat(meta["observed_start"])
        if meta.get("observed_start")
        else date(2025, 2, 1)
    )
    def_end = (
        date.fromisoformat(meta["observed_end"]) + timedelta(days=1)
        if meta.get("observed_end")
        else date(2025, 3, 1)
    )
    scope = f"advisor-{snapshot.id}"
    c1, c2, c3 = st.columns(3)
    start = c1.date_input("分析开始日", def_start, key=scope + "-from")
    end = c2.date_input("分析结束日（不含）", def_end, key=scope + "-to")
    mode = c3.selectbox(
        "分析模式",
        ["offline", "deepseek"],
        format_func={
            "offline": "本地确定性规则",
            "deepseek": "真实模型多步分析（需宿主许可）",
        }.__getitem__,
    )
    req_metrics = st.multiselect(
        "明确要求覆盖的业务指标（可选，确保计划不会遗漏指定指标）",
        list(published),
        format_func=lambda k: f"{published[k][1].label} ({k})",
        max_selections=4,
        key=scope + "-req-metrics",
    )
    question = st.text_input("业务目标与问题", max_chars=120)
    with st.expander("可选：事件漏斗／留存映射 JSON"):
        event = st.text_input("已确认的事件映射（JSON，可选）")
    if st.button("🚀 启动多步骤经营分析", type="primary"):
        st.session_state.pop(scope, None)
        try:
            from datapilot.studio.operators import EventSpec

            plan = AnalysisInput(
                source=source,
                snapshot=snapshot.id,
                question=question,
                event=EventSpec.model_validate_json(event) if event else None,
                window={"start": start, "end": end},
                required_metrics=tuple(req_metrics),
            )
            with st.spinner("正在执行受控分析工作流与证据校验..."):
                st.session_state[scope] = service.analyst(plan, mode=mode)
        except (ValueError, OSError, ModelError) as exc:
            show_error(exc)
    report = st.session_state.get(scope)
    if report:
        origin_label = (
            "AI 模型自主分析"
            if report.get("strategy_origin") == "autonomous_model"
            else "本地受控规则分析"
        )
        st.info(
            f"运行状态：`{report['status']}` · 模式：`{report['mode']}` · 来源标记：{origin_label} · SQL 查询次数：{report.get('query_calls', 0)}"
        )
        if report["stop_reason"]:
            stop_hints = {
                "clarification": "未能唯一识别业务指标或存在重名指标歧义，请在问题或上方指标选择框中明确指定已注册指标。",
                "egress_denied": "当前数据源或问题未开启外部模型出站许可，自有数据请使用本地分析模式。",
            }
            st.warning(
                f"停止原因：`{report['stop_reason']}`。{stop_hints.get(report['stop_reason'], '')}"
            )
        for task in report["tasks"]:
            with st.expander(
                f"{task['id']} · {task['request']['kind']} · {task['request'].get('metric') or 'event'}"
            ):
                st.write(f"分析动机：{task['reason']}")
                if task.get("basis"):
                    st.caption(f"依赖前置任务：{', '.join(task['basis'])}")
                st.dataframe(task["result"]["rows"], hide_index=True)
                st.dataframe(task["result"]["evidence"], hide_index=True)
                st.json(task["result"].get("scope", {}), expanded=False)
        if report.get("report_status"):
            labels = {
                "complete": "✅ 完整策略报告",
                "partial": "⚠️ 部分完成报告（未满足全部完成度门禁，不标为完整）",
                "failed": "❌ 报告未生成",
            }
            st.write(labels.get(report["report_status"], report["report_status"]))
            completion = report["completion"]
            if completion["missing"]:
                st.warning("仍缺少必要分析或证据")
                st.json(
                    {
                        "缺失项": completion["missing"],
                        "已声明分析": report["requirements"],
                    }
                )
        if report["strategy"]:
            st.subheader("人工审核的经营行动建议")
            if rendered := report["strategy"].get("markdown"):
                st.markdown(rendered)
                st.download_button(
                    "下载策略报告 (.md)",
                    rendered,
                    "strategy-report.md",
                    "text/markdown",
                )
            else:
                st.json(report["strategy"])
        st.download_button(
            "下载策略审计 JSON",
            json.dumps(report, ensure_ascii=False, indent=2),
            "strategy-report.json",
            "application/json",
        )


def report_studio(service):
    from datapilot.jobs import JobSpec, Scheduler

    st.header("📑 Automation & Reports（定时与看板报告）")
    st.caption(
        "基于已保存看板本地生成可复核周期报告，按周期幂等保留运行台账与查询证据。"
    )
    store = service.studio()
    boards = dashboard_versions(store)
    report_dir = Path(store.root) / "reports"
    scheduler = Scheduler(report_dir, service)
    if boards:
        choice = st.selectbox("已保存看板", list(boards))
        version, spec = load_dashboard(store, choice)
        reference = st.date_input("参考日", spec.window.end)
        names = tuple(
            dict.fromkeys(
                item.query.metric for item in spec.components if item.query.metric
            )
        )
        if st.button(
            "生成本地看板报告",
            type="primary",
            disabled=not names or len(names) > 6,
        ):
            try:
                job = JobSpec(
                    job_id=choice,
                    source_id=spec.source,
                    metrics=names,
                    board=choice,
                    board_version=version,
                )
                run = scheduler.run(job, reference)
                st.success(
                    f"报告运行完成：Run ID `{run['run_id']}`（状态：{run['status']}）"
                )
                if run["status"] == "completed":
                    md_file = scheduler.directory / run["run_id"] / "report.md"
                    content = md_file.read_text(encoding="utf-8")
                    st.markdown(content)
                    st.download_button(
                        "下载已生成报告 (.md)",
                        content,
                        f"{choice}-report.md",
                        "text/markdown",
                    )
            except (OSError, ValueError) as exc:
                show_error(exc)
    else:
        st.info("保存看板后即可在此处一键生成带证据链的周期 Markdown 报告。")
    with st.expander("查看命令行定时任务示例"):
        st.code(
            "uv run --no-sync python -m datapilot.jobs tick --job configs/retail_report_job.json",
            language="bash",
        )
