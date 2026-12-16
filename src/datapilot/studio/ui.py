"""Modern SaaS Streamlit pages sharing the DataPilot workspace service."""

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
    _build_local_deterministic_diagnosis,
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
from datapilot.studio.theme import (
    COLOR_BLUE,
    COLOR_GREEN,
    COLOR_NEGATIVE,
    COLOR_ORANGE,
    COLOR_PURPLE,
    apply_saas_chart_layout,
    inject_saas_theme,
    render_quickstart_stepper,
    render_topbar,
)

_SERIES_PALETTE = (COLOR_BLUE, COLOR_GREEN, COLOR_PURPLE, COLOR_ORANGE)


def inject_workbench_style() -> None:
    inject_saas_theme()


def json_editor(label, value, key, *, height=240):
    return st.text_area(
        label, json.dumps(value, ensure_ascii=False, indent=2), key=key, height=height
    )


def show_error(error):
    if hasattr(error, "code"):
        code = str(error.code)
        friendly = {
            "clarification": "需要进一步明确业务口径",
            "permission_denied": "字段或数据源访问超出授权范围",
            "egress_denied": "安全策略已拦截外部数据发送（自有数据请使用本地确定性模式）",
            "missing_metric": "尚未配置可用业务指标",
            "model_configuration": "模型连接参数未通过格式检查",
        }.get(code, code)
        st.error(f"**{friendly}**（`{code}`）：{error}")
    elif isinstance(error, ValueError) and str(error):
        st.error(f"校验未通过：{error}")
    else:
        st.error("配置未通过验证，请检查字段类型、取值范围及必填项。")


def _nav_bar_buttons(buttons: list[tuple[str, str, str, bool]]) -> None:
    """Render a row of navigation shortcut buttons: (label, target_page, key, is_primary)."""
    cols = st.columns(len(buttons))
    for col, (lbl, target, key, primary) in zip(cols, buttons, strict=True):
        if col.button(
            lbl,
            type="primary" if primary else "secondary",
            key=key,
            use_container_width=True,
        ):
            st.session_state["nav_page"] = target
            st.rerun()


def model_settings_studio(service, *, embedded: bool = False):
    store = service.studio()
    status = inspect_model_status(store)
    summary = status.public_summary()
    prefix = "embed-ms-" if embedded else "page-ms-"

    if not embedded:
        render_topbar(
            "API & 模型设置",
            "配置 AI 模型服务商与本地安全凭据 · 未配置外部 API 时自动启用本地确定性分析引擎",
            model_status=status,
            extra_pill=("dp-pill-purple", "0600 本地隔离存储"),
        )

    left_col, right_col = (
        st.columns([1.35, 1.0]) if not embedded else (st.container(), None)
    )

    with left_col:
        with st.container(border=True):
            st.markdown("#### 服务商与凭据配置")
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
                c_url, c_mod = st.columns(2)
                base_url = c_url.text_input(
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
                model_name = c_mod.selectbox(
                    "Model Name（已验证模型）",
                    ds_models,
                    index=default_ds_idx,
                    key=prefix + "deepseek-model",
                )
            else:
                c_url, c_mod = st.columns(2)
                default_url = (
                    status.base_url
                    if status.provider == "openai-compatible" and status.base_url
                    else "https://api.openai.com/v1"
                )
                base_url = c_url.text_input(
                    "API Base URL（HTTPS 或本机 127.0.0.1 / localhost）",
                    value=default_url,
                    key=prefix + "compat-url",
                )
                default_compat_model = (
                    status.model
                    if status.provider == "openai-compatible" and status.model
                    else "gpt-4o-mini"
                )
                model_name = c_mod.text_input(
                    "Model Name",
                    value=default_compat_model,
                    key=prefix + "compat-model",
                )

            if status.workspace_saved:
                st.markdown(
                    '<div style="background:#F0FDF8;border:1px solid #B6F0DA;border-radius:10px;'
                    'padding:0.5rem 0.8rem;margin:0.35rem 0 0.55rem 0;font-size:0.81rem;color:#0F766E;">'
                    "🔑 <strong>已保存本地密钥掩码：</strong><code>sk-••••••••••••••••</code>"
                    "（本地 <code>0600</code> 权限文件已安全保存，永不回显明文）</div>",
                    unsafe_allow_html=True,
                )

            key_placeholder = (
                "sk-••••••••••••••••（留空保存即沿用已保存密钥）"
                if status.workspace_saved
                else "请输入 API Key（掩码输入，本地 0600 权限存储）"
            )
            api_key = st.text_input(
                "API Key",
                value="",
                type="password",
                placeholder=key_placeholder,
                key=prefix + "api-key",
            )
            enabled = st.checkbox(
                "启用当前工作区模型配置（取消勾选将自动回退至环境变量或本地确定性模式）",
                value=status.workspace_enabled if status.workspace_saved else True,
                key=prefix + "enabled",
            )

            col_save, col_test, col_del = st.columns(3)
            if col_save.button(
                "💾 保存配置",
                type="primary",
                key=prefix + "save",
                use_container_width=True,
            ):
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

            if col_test.button(
                "🔌 测试连接",
                key=prefix + "test",
                use_container_width=True,
            ):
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
                            raise ValueError(
                                "请先填写或保存 API Key 后再执行连接测试。"
                            )
                        probe = resolved
                    with st.spinner("正在发送 1 次最小连通性请求（零业务数据）..."):
                        outcome = probe_model_connection(probe, store=store)
                    if outcome["ok"]:
                        st.success(
                            f"{outcome['message']}（耗时 {outcome['elapsed_ms']} ms）"
                        )
                    else:
                        st.error(
                            f"连接未通过：{outcome['message']}（耗时 {outcome['elapsed_ms']} ms）"
                        )
                    if outcome.get("usage"):
                        st.caption(f"本次测试用量：{outcome['usage']}")
                except (ValueError, OSError) as exc:
                    show_error(exc)

            if col_del.button(
                "🗑️ 删除配置",
                disabled=not status.workspace_saved,
                key=prefix + "delete",
                use_container_width=True,
            ):
                delete_model_config(store)
                st.info(
                    "已删除工作区保存的模型配置，已回退至宿主环境或本地确定性模式。"
                )

            st.caption(
                "费用提示：「测试连接」仅在点击时发送 1 条最小验证消息（上限 32 输出 Tokens），可能产生极少量 API 费用。"
            )

    if right_col is not None:
        with right_col:
            mode_txt = (
                f"{status.provider} / {status.model}"
                if status.configured
                else "本地确定性分析（免 API Key）"
            )
            pill_cls = "dp-pill-green" if status.configured else "dp-pill-blue"
            last_verdict = (
                "未执行"
                if status.last_test_ok is None
                else ("连接正常 ✓" if status.last_test_ok else "上次未通过")
            )
            st.markdown(
                f"""
                <div class="dp-bento-card" style="margin-bottom:1rem;">
                    <div class="dp-card-head">
                        <span class="dp-card-title">当前生效状态</span>
                        <span class="dp-pill {pill_cls}">{summary["active_source_label"]}</span>
                    </div>
                    <div style="font-size:1.05rem;font-weight:700;color:#1F2937;margin-bottom:0.5rem;">
                        {mode_txt}
                    </div>
                    <div class="dp-stat-rows">
                        <div class="dp-stat-row">
                            <span><i class="dp-stat-bar" style="background:#37C99A;"></i>网页端本地密钥</span>
                            <span class="dp-stat-val">{"已保存 (sk-••••••)" if status.workspace_saved else "未保存"}</span>
                        </div>
                        <div class="dp-stat-row">
                            <span><i class="dp-stat-bar" style="background:#4DA3FF;"></i>环境变量 / .env</span>
                            <span class="dp-stat-val">{"已检测到" if status.env_available else "未设置"}</span>
                        </div>
                        <div class="dp-stat-row">
                            <span><i class="dp-stat-bar" style="background:#8B7CFF;"></i>最近连通性测试</span>
                            <span class="dp-stat-val">{last_verdict}</span>
                        </div>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            with st.container(border=True):
                st.markdown("#### 配置优先级与隐私边界")
                for rule in PRIORITY_RULES:
                    st.caption(rule)
                st.info(
                    "数据零外发默认保护：配置 API Key 仅保存模型凭据，不代表自动外发业务数据。"
                    "上传的自有数据集默认在本地 DuckDB 完成确定性聚合。"
                )
                if st.button(
                    "下一步：前往 Quick Start 上传数据 →",
                    type="primary",
                    key="ms-goto-qs",
                    use_container_width=True,
                ):
                    st.session_state["nav_page"] = "Quick Start"
                    st.rerun()


def _render_metric_recommendations_panel(
    store, source: str, *, key_prefix: str = "qs"
) -> list[dict[str, object]]:
    """Shared interactive metric recommendation, customization, and batch publishing UI."""
    meta = load_source_context(store, source)
    state_key = f"{key_prefix}-rec-candidates-{source}"
    published = metrics(store, source)

    head_c1, head_c2 = st.columns([0.72, 0.28])
    head_c1.caption(
        "🔒 本地语义层指标推荐：严格基于已授权字段结构推导，不伪造不存在的收入、利润或转化事实，不向外部发送业务数据。"
    )
    refresh_clicked = head_c2.button(
        "✨ 重新生成推荐指标",
        key=f"{key_prefix}-refresh-{source}",
        use_container_width=True,
    )

    if state_key not in st.session_state or refresh_clicked:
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
        badge_html = (
            f'<span class="dp-pill dp-pill-green">已发布 v{already_ver}</span>'
            if already_ver
            else '<span class="dp-pill dp-pill-orange">待发布推荐</span>'
        )
        with st.container(border=True):
            st.markdown(
                f'<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.35rem;">'
                f'<span style="font-weight:650;font-size:0.92rem;color:#1F2937;">候选指标 #{idx + 1} · {item["label"]}</span>'
                f"{badge_html}</div>",
                unsafe_allow_html=True,
            )
            top_cols = st.columns([0.1, 0.34, 0.26, 0.15, 0.15])
            checked = top_cols[0].checkbox(
                "纳入",
                value=bool(item.get("selected", True)),
                key=f"{key_prefix}-chk-{source}-{idx}",
            )
            new_label = top_cols[1].text_input(
                "指标显示名称",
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
                "建议粒度",
                grain_opts,
                index=grain_opts.index(rec_g) if rec_g in grain_opts else 0,
                key=f"{key_prefix}-grain-{source}-{idx}",
            )
            d_col1, d_col2 = st.columns([0.58, 0.42])
            new_desc = d_col1.text_input(
                "业务含义说明",
                value=str(item["description"]),
                key=f"{key_prefix}-desc-{source}-{idx}",
            )
            default_dims = [d for d in spec.get("dimensions", []) if d in allowed_dims]
            chosen_dims = d_col2.multiselect(
                "可用拆解维度",
                allowed_dims,
                default=default_dims,
                max_selections=8,
                key=f"{key_prefix}-dims-{source}-{idx}",
            )
            st.caption(
                f"计算口径：`{item['formula_display']}` ｜ 关联字段：{', '.join(item['related_fields'])} ｜ "
                f"适用场景：{' · '.join(item['scenarios'])}"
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

    with st.expander("➕ 手动补充自定义业务指标（可选）"):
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
        fc1, fc2, fc3 = st.columns(3)
        custom_field = fc1.selectbox(
            "目标计算字段",
            [None] if custom_op == "count_rows" else (field_choices or [None]),
            key=f"{key_prefix}-cust-fld-{source}",
        )
        custom_unit = fc2.text_input(
            "单位", value="count", key=f"{key_prefix}-cust-unit-{source}"
        )
        custom_desc = fc3.text_input(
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
        use_container_width=True,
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
        pills = "".join(
            f'<span class="dp-pill dp-pill-purple" style="margin:0.15rem 0.35rem 0.15rem 0;">'
            f"{mspec.label} ({mid} v{ver})</span>"
            for mid, (ver, mspec) in current_published.items()
        )
        st.markdown(
            f'<div style="margin-top:0.55rem;"><span style="font-size:0.8rem;color:#6B7280;">已生效指标：</span>{pills}</div>',
            unsafe_allow_html=True,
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

    stage = 5 if has_metrics else (4 if active_source else (3 if has_draft else 2))
    render_topbar(
        "Quick Start · 新用户快速接入",
        "无需编写 SQL 或配置文件：配置 API → 上传 CSV → 字段与质量检查 → 推荐并发布指标 → 进入 AI 分析",
        model_status=model_status,
        active_source_label=existing_sources.get(active_source)
        if active_source
        else None,
    )
    render_quickstart_stepper(stage)

    # Step 1: Model Settings (Collapsible inline card)
    step1_mode = (
        f"已启用 {model_status.provider} / {model_status.model}"
        if model_status.configured
        else "当前使用本地确定性分析（免 API Key 即可完整体验）"
    )
    with st.expander(f"步骤 1 · 配置 API 模型（{step1_mode}）", expanded=False):
        model_settings_studio(service, embedded=True)

    # Step 2: Upload & Inspect File
    with st.container(border=True):
        st.markdown("#### 步骤 2 · 上传数据文件（CSV / XLSX / Parquet）")
        up_col1, up_col2 = st.columns([0.72, 0.28])
        upload = up_col1.file_uploader(
            "拖拽或选择本地业务数据表（单文件上限 32 MiB，XLSX 16 MiB）",
            type=["csv", "xlsx", "parquet"],
            max_upload_size=32,
            key="qs-uploader",
        )
        sheet = up_col2.text_input(
            "XLSX 工作表名（单表可留空）", value="", key="qs-sheet"
        )
        if st.button(
            "🔍 上传并自动识别字段与数据质量",
            type="primary" if not (has_draft or active_source) else "secondary",
            disabled=upload is None,
            key="qs-inspect-btn",
        ):
            try:
                upload.seek(0)
                ext = upload.name.rsplit(".", 1)[-1].lower()
                with st.spinner(
                    "正在隔离工作进程中读取表头、推断字段类型并检查数据质量..."
                ):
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
                st.success(f"已成功读取「{upload.name}」并完成字段类型与样本质量识别。")
                st.rerun()
            except (ValueError, OSError) as exc:
                show_error(exc)

    # Step 3-6: Field Type Confirmation, Quality Summary, Business Context & Time Coverage
    draft = st.session_state.get("qs_staged_draft")
    if draft is not None:
        with st.container(border=True):
            st.markdown("#### 步骤 3 · 核对字段识别、数据质量与时间范围")
            info = draft["info"]
            col_drafts = draft["columns"]
            quality = draft["quality"]

            q1, q2, q3, q4 = st.columns(4)
            q1.metric("样本预览行数", f"{quality['rows_previewed']} 行")
            q2.metric("识别总字段数", f"{quality['column_count']} 列")
            q3.metric("日期 / 时间字段", f"{len(quality['time_columns'])} 列")
            q4.metric(
                "数值 / 维度字段",
                f"{len(quality['numeric_columns'])} / {len(quality['dimension_columns'])}",
            )

            if quality["sensitive_columns_flagged"]:
                st.warning(
                    "🔒 隐私保护：检测到疑似敏感字段，已默认关闭分析授权："
                    + ", ".join(quality["sensitive_columns_flagged"])
                )

            tab_fields, tab_preview = st.tabs(
                ["🧬 字段类型与质量摘要", "📋 样本数据预览（前 10 行）"]
            )
            with tab_fields:
                st.dataframe(
                    [
                        {
                            "字段标识": c["name"],
                            "原始列名": c["label"],
                            "自动识别类型": c["type"],
                            "样本值示例": c["sample_example"],
                            "样本缺失数": c["sample_missing"],
                            "默认分析授权": "已授权"
                            if c["allowed"]
                            else "默认隔离保护",
                        }
                        for c in col_drafts
                    ],
                    hide_index=True,
                    use_container_width=True,
                )
            with tab_preview:
                headers = [c["label"] for c in info["columns"]]
                st.dataframe(
                    [
                        dict(zip(headers, row, strict=True))
                        for row in info["preview"][:10]
                    ],
                    hide_index=True,
                    use_container_width=True,
                )

            all_col_names = [str(c["name"]) for c in col_drafts]
            default_allowed = [str(c["name"]) for c in col_drafts if c["allowed"]]
            allowed_selected = st.multiselect(
                "允许参与分析查询的字段（未勾选字段由引擎严格隔离）",
                all_col_names,
                default=default_allowed,
                format_func=lambda n: (
                    f"{n}（{next(c['label'] for c in col_drafts if c['name'] == n)} · {next(c['type'] for c in col_drafts if c['name'] == n)}）"
                ),
                key=f"qs-allowed-{draft['file_id']}",
            )

            type_overrides: dict[str, str] = {}
            with st.expander("高级选项：修正个别字段数据类型或声明唯一主键"):
                valid_types = [
                    "text",
                    "integer",
                    "decimal",
                    "date",
                    "timestamp",
                    "boolean",
                ]
                t_cols = st.columns(min(3, max(1, len(col_drafts))))
                for idx, c in enumerate(col_drafts):
                    cname = str(c["name"])
                    type_overrides[cname] = t_cols[idx % len(t_cols)].selectbox(
                        f"{c['label']} ({cname})",
                        valid_types,
                        index=valid_types.index(str(c["type"])),
                        key=f"qs-type-{draft['file_id']}-{cname}",
                    )
                pk_selected = st.multiselect(
                    "唯一主键字段（可选；留空时系统自动生成内部安全行键）",
                    all_col_names,
                    default=[],
                    key=f"qs-pk-{draft['file_id']}",
                )
            if not type_overrides:
                type_overrides = {str(c["name"]): str(c["type"]) for c in col_drafts}
                pk_selected = []

            meta_c1, meta_c2, meta_c3, meta_c4 = st.columns(4)
            src_label = meta_c1.text_input(
                "数据集名称",
                value=draft["filename"].rsplit(".", 1)[0][:40] or "自有业务数据集",
                key=f"qs-src-label-{draft['file_id']}",
            )
            src_id = meta_c2.text_input(
                "数据源 ID（custom_ 开头）",
                value=draft["suggested_source_id"],
                key=f"qs-src-id-{draft['file_id']}",
            )
            table_name = meta_c3.text_input(
                "事实表英文名",
                value=draft["suggested_table"],
                key=f"qs-tbl-name-{draft['file_id']}",
            )
            grain_desc = meta_c4.text_input(
                "单行记录业务粒度",
                value="每行一条业务交易或事件记录",
                key=f"qs-grain-{draft['file_id']}",
            )
            business_ctx = st.text_area(
                "可选：业务背景说明（仅本地存储不外发，用于增强指标推荐描述与经营报告语境）",
                placeholder="例如：城市出租车 2025 年 1 月行程记录，重点监测每日行程单量、计价器车费与总记录收费变化。",
                height=68,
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
                        f"样本观测日期：{bounds['sample_min']} 至 {bounds['sample_max']}（发布后将由引擎核验全表精确日期区间）。"
                    )
                declare_cov = st.checkbox(
                    "显式声明完整数据覆盖区间（仅在确认该时段无漏采时勾选；默认不勾选以保守处理空桶）",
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
                st.warning(
                    "当前未包含已授权的 date / timestamp 时间字段，请核对字段类型。"
                )

            pub_col, discard_col = st.columns([0.76, 0.24])
            if pub_col.button(
                "📦 确认字段与质量并发布数据快照",
                type="primary",
                key=f"qs-publish-source-{draft['file_id']}",
                use_container_width=True,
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
                    with st.spinner(
                        "正在物化只读 DuckDB 数据快照并执行全表质量核验..."
                    ):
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
                        f"数据快照 {snapshot.id[:12]}...（版本 v{snapshot.revision}）已发布！"
                    )
                    st.rerun()
                except (ValueError, OSError) as exc:
                    show_error(exc)

            if discard_col.button(
                "放弃上传草稿",
                key=f"qs-discard-{draft['file_id']}",
                use_container_width=True,
            ):
                store.discard(draft["file_id"])
                st.session_state.pop("qs_staged_draft", None)
                st.rerun()

    # Step 4 & 5: Post-publish Quality Summary, AI Metric Recommendation & Jump to Workbench
    existing_sources = store.sources()
    if existing_sources:
        with st.container(border=True):
            st.markdown("#### 步骤 4 · 全表质量核验与业务指标推荐发布")
            src_keys = list(existing_sources)
            default_idx = (
                src_keys.index(active_source) if active_source in src_keys else 0
            )
            chosen_source = st.selectbox(
                "当前操作的数据源",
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
            s3.metric("观测时间覆盖", obs_span)
            s4.metric(
                "覆盖声明",
                "已声明完整覆盖"
                if summary.get("declared_coverage")
                else "按已观测记录统计",
            )
            if summary.get("time_profile_evidence"):
                ev = summary["time_profile_evidence"]
                st.caption(
                    f"受控质量核验：Query ID `{ev['query_id']}` · 快照 `{ev['snapshot_id'][:12]}...` · 主时间列 `{summary['primary_time_field']}`"
                )

            published_ids = _render_metric_recommendations_panel(
                store, chosen_source, key_prefix="qs"
            )

        if published_ids:
            with st.container(border=True):
                st.markdown("#### 步骤 5 · 开始自然语言商业分析、看板与策略生成")
                st.write(
                    f"数据源 **{existing_sources[chosen_source]}** 已完成配置（共发布 **{len(published_ids)}** 项受控业务指标）。"
                    "点击下方按钮进入统一工作台，一站式完成提问分析、交互式看板与策略报告导出。"
                )
                go_c1, go_c2, go_c3 = st.columns([0.5, 0.25, 0.25])
                if go_c1.button(
                    "🚀 直接进入 AI Analyst 商业分析工作台 →",
                    type="primary",
                    key=f"qs-goto-workbench-{chosen_source}",
                    use_container_width=True,
                ):
                    st.session_state["active_source"] = chosen_source
                    if summary.get("suggested_window"):
                        st.session_state[f"wb-window-{chosen_source}"] = summary[
                            "suggested_window"
                        ]
                    st.session_state["nav_page"] = "AI Analyst"
                    st.rerun()
                if go_c2.button(
                    "📊 前往 Dashboard Studio",
                    key=f"qs-goto-board-{chosen_source}",
                    use_container_width=True,
                ):
                    st.session_state["nav_page"] = "Dashboard Studio"
                    st.rerun()
                if go_c3.button(
                    "💡 前往 Strategy Advisor",
                    key=f"qs-goto-strat-{chosen_source}",
                    use_container_width=True,
                ):
                    st.session_state["nav_page"] = "Strategy Advisor"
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
            <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:0.5rem;">
                <div>
                    <h4>📊 {snapshot.definition.label} · 智能商业分析工作台</h4>
                    <p>数据源 <code>{source}</code> · 快照 <code>{snapshot.id[:12]}...</code> (v{snapshot.revision}) ·
                    总行数 <strong>{summary["total_rows"]:,}</strong> ·
                    日期范围 <strong>{summary.get("observed_min_date") or "未知"} ~ {summary.get("observed_max_date") or "未知"}</strong></p>
                </div>
                <div>
                    <span class="dp-pill dp-pill-green">已发布指标 {len(published)} 项</span>
                    <span class="dp-pill dp-pill-blue">DuckDB 受控只读</span>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if not published:
        with st.container(border=True):
            st.warning(
                "该数据源尚未发布业务指标。请先在 Quick Start 推荐并发布指标后再提问分析。"
            )
            if st.button("🚀 前往 Quick Start 发布业务指标", type="primary"):
                st.session_state["qs_active_source"] = source
                st.session_state["nav_page"] = "Quick Start"
                st.rerun()
        return

    ordered_specs = sorted(
        published.values(),
        key=lambda pair: (pair[1].value.op == "avg", pair[1].id),
    )
    metric_labels = [spec.label for _, spec in ordered_specs]
    metric_pills = "".join(
        f'<span class="dp-pill dp-pill-purple" style="margin:0.12rem 0.35rem 0.12rem 0;">'
        f"{spec.label} ({mid})</span>"
        for mid, (_, spec) in published.items()
    )
    st.markdown(
        f'<div style="margin-bottom:0.75rem;"><span style="font-size:0.8rem;color:#6B7280;">可直接提问的已发布指标：</span>{metric_pills}</div>',
        unsafe_allow_html=True,
    )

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
            "自然语言业务问题（支持单指标、多指标并行分析、时间趋势、同环比对比、维度拆解与策略诊断）",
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
            "趋势时间粒度",
            ["auto", "day", "week", "month"],
            format_func={
                "auto": "自动匹配跨度",
                "day": "按日 (Day)",
                "week": "按周 (Week)",
                "month": "按月 (Month)",
            }.__getitem__,
            key=f"wb-grain-{source}",
        )
        mode_choice = c4.selectbox(
            "执行引擎模式",
            ["offline", "deepseek"],
            format_func={
                "offline": "本地确定性分析（零外发）",
                "deepseek": "AI 模型自主分析（需出站许可）",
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
                "正在解析业务语义口径、执行受控 DuckDB 查询并构建 BI 看板与策略报告..."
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
            "💡 输入自然语言业务问题并点击「开始智能商业分析」，系统将自动完成多指标查询、动态 BI 看板生成与经营策略诊断。"
        )
        return

    tab_analysis, tab_board, tab_strategy, tab_export = st.tabs(
        [
            "📈 分析结果与经营图表",
            "📊 动态 BI 看板（筛选重算与保存）",
            "💡 经营策略报告",
            "📥 保存与导出结果",
        ]
    )

    with tab_analysis:
        intent = bundle["intent"]
        st.markdown(
            f'<div class="dp-card" style="padding:0.8rem 1.05rem;margin-bottom:0.85rem;">'
            f'<span class="dp-pill dp-pill-green">已识别口径</span> '
            f'<span style="font-size:0.86rem;color:#374151;margin-left:0.35rem;">'
            f"目标指标 <strong>{len(intent['metrics'])}</strong> 项 · "
            f"时间窗口 <code>[{intent['window']['start']}, {intent['window']['end']})</code> · "
            f"趋势粒度 <code>{intent['grain']}</code> · "
            f"拆解维度 <code>{intent.get('dimension_label') or '总体汇总'}</code></span></div>",
            unsafe_allow_html=True,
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

        chart_tasks = [
            t
            for t in bundle["tasks"]
            if t["request"]["kind"] not in {"kpi", "compare"}
            and t["result"].get("rows")
        ]
        for c_idx, task in enumerate(chart_tasks):
            req = task["request"]
            res = task["result"]
            kind = req["kind"]
            mid = req["metric"]
            mspec = published[mid][1]
            rows = res["rows"]
            keys = [" / ".join(str(x) for x in r["key"]) for r in rows]
            vals = [
                float(Fraction(str(r["value"]))) if r.get("value") is not None else None
                for r in rows
            ]
            accent = _SERIES_PALETTE[c_idx % len(_SERIES_PALETTE)]
            st.markdown(
                f"##### {mspec.label} · {'时间趋势走势' if kind == 'trend' else '维度结构与排行'}"
            )
            if kind == "trend":
                fill_rgba = (
                    "rgba(77, 163, 255, 0.12)"
                    if accent == COLOR_BLUE
                    else "rgba(55, 201, 154, 0.12)"
                )
                fig = go.Figure(
                    go.Scatter(
                        x=keys,
                        y=vals,
                        mode="lines+markers",
                        line={"color": accent, "width": 2.6, "shape": "spline"},
                        marker={"size": 6, "color": accent},
                        fill="tozeroy",
                        fillcolor=fill_rgba,
                    )
                )
                apply_saas_chart_layout(fig, height=315, show_legend=False)
            elif kind == "dimension_compare":
                fig = go.Figure()
                base_vals = [
                    float(Fraction(str(r["baseline"])))
                    if r.get("baseline") is not None
                    else None
                    for r in rows
                ]
                fig.add_bar(x=keys, y=base_vals, name="基期", marker_color="#CBD5E1")
                fig.add_bar(x=keys, y=vals, name="本期", marker_color=COLOR_BLUE)
                fig.update_layout(barmode="group")
                apply_saas_chart_layout(fig, height=315, show_legend=True)
            else:
                fig = go.Figure(go.Bar(x=keys, y=vals, marker_color=COLOR_PURPLE))
                apply_saas_chart_layout(fig, height=315, show_legend=False)
            st.plotly_chart(fig, width="stretch")
            with st.expander(f"查看数据明细表（{task['id']} · {kind}）"):
                st.dataframe(rows, hide_index=True, use_container_width=True)

        with st.expander("查看完整指标口径定义与数据覆盖状态"):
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
                use_container_width=True,
            )

        with st.expander(
            "🔍 查看分析过程与受控查询证据链（Query ID / Snapshot / SQL SHA-256）"
        ):
            for task in bundle["tasks"]:
                res = task["result"]
                st.markdown(
                    f"**{task['id']}** · 算子 `{task['request']['kind']}` · 指标 `{task['request']['metric']}` · 状态 `{res['status']}`"
                )
                st.dataframe(res["evidence"], hide_index=True, use_container_width=True)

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

        all_board_dims = sorted(
            {d for _, (_, mspec) in published.items() for d in mspec.dimensions}
        )
        dim_hint = (
            f"可用过滤字段示例：{', '.join(all_board_dims[:3])}"
            if all_board_dims
            else "当前指标未声明分组过滤维度"
        )

        with st.container(border=True):
            st.markdown("#### 交互式 BI 看板控制栏")
            b_col1, b_col2, b_col3, b_col4 = st.columns(4)
            new_board_title = b_col1.text_input(
                "看板标题",
                value=spec_dict["title"],
                key=f"wb-btitle-{source}",
            )
            b_start = b_col2.date_input(
                "全局开始日（含）",
                date.fromisoformat(spec_dict["window"]["start"]),
                key=f"wb-bstart-{source}",
            )
            b_end = b_col3.date_input(
                "全局结束日（不含）",
                date.fromisoformat(spec_dict["window"]["end"]),
                key=f"wb-bend-{source}",
            )
            b_grain = b_col4.selectbox(
                "趋势时间粒度",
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
                f"可选：全局维度筛选（格式：表名.字段名=值 ｜ {dim_hint}）",
                value="",
                key=f"wb-bfilter-{source}",
            )

            act1, act2, act3 = st.columns([0.36, 0.32, 0.32])
            if act1.button(
                "🔄 应用筛选并重新计算看板",
                type="primary",
                key=f"wb-brecalc-{source}",
                use_container_width=True,
            ):
                try:
                    updated_spec = json.loads(json.dumps(spec_dict))
                    updated_spec["title"] = (
                        new_board_title.strip() or spec_dict["title"]
                    )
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
                    with st.spinner("正在按新条件重新执行受控 SQL 计算..."):
                        new_run = service.dashboard(
                            validated_spec,
                            window=WindowSpec(start=b_start, end=b_end),
                            filters=filters_tuple,
                        )
                    board_ctx["spec"] = validated_spec.model_dump(mode="json")
                    board_ctx["run"] = new_run
                    st.session_state[board_state_key] = board_ctx
                    st.success("看板已按最新日期与维度筛选条件重新计算！")
                except (ValueError, OSError) as exc:
                    show_error(exc)

            if act2.button(
                "💾 保存看板到工作区",
                key=f"wb-bsave-{source}",
                use_container_width=True,
            ):
                try:
                    updated_spec = json.loads(json.dumps(board_ctx["spec"]))
                    updated_spec["title"] = (
                        new_board_title.strip() or updated_spec["title"]
                    )
                    validated_spec = DashboardSpec.model_validate(updated_spec)
                    existing_boards = dashboard_versions(store)
                    expected_v = existing_boards.get(validated_spec.id, 0)
                    new_v = save_dashboard(store, validated_spec, expected_v)
                    board_ctx["version"] = new_v
                    board_ctx["spec"] = validated_spec.model_dump(mode="json")
                    st.session_state[board_state_key] = board_ctx
                    st.success(
                        f"看板 `{validated_spec.id}` v{new_v} 已持久化保存！可在 Dashboard Studio 随时恢复。"
                    )
                except (ValueError, OSError) as exc:
                    show_error(exc)

            if act3.button(
                "📊 在 Dashboard Studio 中高级编排 →",
                key=f"wb-open-ds-{source}",
                use_container_width=True,
            ):
                st.session_state["nav_page"] = "Dashboard Studio"
                st.rerun()

            st.caption(
                f"当前看板 ID：`{board_ctx['spec']['id']}` · 保存版本：{('v' + str(saved_ver)) if saved_ver else '未保存草稿'}"
            )

        show_board(board_ctx["run"])

    with tab_strategy:
        ai_rep = bundle.get("ai_strategy_report")
        diag = bundle["diagnosis"]
        with st.container(border=True):
            if ai_rep and ai_rep.get("strategy", {}).get("markdown"):
                st.markdown(
                    '<span class="dp-pill dp-pill-orange">AI 模型自主策略报告 (autonomous_model)</span>',
                    unsafe_allow_html=True,
                )
                st.markdown(ai_rep["strategy"]["markdown"])
            else:
                if ai_rep and ai_rep.get("status") != "completed":
                    st.warning(
                        f"外部模型运行状态：{ai_rep.get('status')}（停止原因：{ai_rep.get('stop_reason')}）。已自动展示本地确定性证据诊断报告："
                    )
                st.markdown(
                    '<span class="dp-pill dp-pill-green">本地确定性经营诊断与策略报告 (local_deterministic · 数据零外发)</span>',
                    unsafe_allow_html=True,
                )
                st.markdown(diag["markdown"])

    with tab_export:
        with st.container(border=True):
            st.markdown("#### 保存与导出分析成果")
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
                use_container_width=True,
            )
            dl2.download_button(
                "📊 下载当前看板结果与证据 (.json)",
                json.dumps(
                    st.session_state.get(
                        board_state_key, {"run": bundle["dashboard_run"]}
                    )["run"],
                    ensure_ascii=False,
                    indent=2,
                ),
                f"{source}-dashboard.json",
                "application/json",
                key=f"wb-dl-board-{source}",
                use_container_width=True,
            )
            dl3.download_button(
                "🗂️ 下载完整审计证据包 (.json)",
                json.dumps(bundle, ensure_ascii=False, indent=2),
                f"{source}-audit-bundle.json",
                "application/json",
                key=f"wb-dl-bundle-{source}",
                use_container_width=True,
            )

            if st.button(
                "💾 一键将报告导出落盘到本地工作区目录（exports/）",
                type="primary",
                key=f"wb-save-disk-{source}",
                use_container_width=True,
            ):
                saved_paths = export_report_to_workspace(
                    store, f"{source}_business_report", active_md, bundle
                )
                st.session_state[f"wb-exported-{source}"] = saved_paths
                st.success(f"报告已写入本地磁盘：`{saved_paths['markdown_path']}`")

            if exported := st.session_state.get(f"wb-exported-{source}"):
                st.caption(
                    f"已落盘本地文件：Markdown `{exported['markdown_path']}` ｜ JSON `{exported['json_path']}`"
                )
                if Path(exported["markdown_path"]).is_file():
                    with st.expander("直接预览已落盘的本地 Markdown 报告"):
                        st.code(
                            Path(exported["markdown_path"]).read_text(encoding="utf-8"),
                            language="markdown",
                        )


def data_studio(store):
    render_topbar(
        "Data Studio · 多表建模与快照管理",
        "支持多表主外键关联建模、字段级精确授权与历史不可变快照恢复（单表快速接入推荐使用 Quick Start）",
        extra_pill=("dp-pill-blue", f"已注册数据源 {len(store.sources())} 个"),
    )
    with st.container(border=True):
        st.markdown("#### 上传与检查数据表")
        u1, u2 = st.columns([0.7, 0.3])
        upload = u1.file_uploader(
            "选择数据表（CSV / XLSX / Parquet）",
            type=["csv", "xlsx", "parquet"],
            max_upload_size=32,
        )
        sheet = u2.text_input("工作表名称（多工作表 XLSX 必填）")
        drafts = st.session_state.setdefault("studio_drafts", [])
        b1, b2 = st.columns([0.65, 0.35])
        if b1.button(
            "🔍 检查文件并加入草稿",
            type="primary",
            disabled=upload is None or len(drafts) >= 8,
        ):
            try:
                upload.seek(0)
                file_id = store.add(upload, upload.name.rsplit(".", 1)[-1].lower())
                info = store.inspect(file_id, sheet or None)
                drafts.append((file_id, sheet or None, info))
            except (ValueError, OSError) as exc:
                show_error(exc)
        if b2.button("🚀 切换到 Quick Start 单表向导"):
            st.session_state["nav_page"] = "Quick Start"
            st.rerun()

    for file_id, _, info in drafts:
        with st.expander(
            f"表草稿 {file_id[:8]} · {info['rows_previewed']} 行预览", expanded=True
        ):
            st.dataframe(
                [
                    dict(
                        zip([col["label"] for col in info["columns"]], row, strict=True)
                    )
                    for row in info["preview"]
                ],
                hide_index=True,
                use_container_width=True,
            )
            st.dataframe(info["columns"], hide_index=True, use_container_width=True)
            if st.button("移除此草稿", key=f"remove-{file_id}"):
                store.discard(file_id)
                drafts[:] = [item for item in drafts if item[0] != file_id]
                st.rerun()
    if drafts:
        with st.container(border=True):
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
                                    for m in (
                                        "password",
                                        "secret",
                                        "token",
                                        "密码",
                                        "密钥",
                                    )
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
                "数据源配置（SourceSpec JSON）",
                seed,
                f"source-config-{','.join(item[0] for item in drafts)}",
            )
            version = st.number_input("预期当前来源版本（新来源为 0）", min_value=0)
            if st.button("📦 发布新快照", type="primary"):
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
        with st.container(border=True):
            st.markdown("#### 已注册数据源与快照版本治理")
            source = st.selectbox(
                "已注册数据源", list(sources), format_func=sources.__getitem__
            )
            snapshot = store.snapshot(source)
            st.caption(
                f"当前激活快照 `{snapshot.id}` · 来源修订版本 v{snapshot.revision}"
            )
            with st.expander("查看全表行数与缺失值质量概况", expanded=True):
                st.json(snapshot.profile)
            with st.expander("查看完整 SourceSpec Schema"):
                st.json(snapshot.definition.model_dump(mode="json"))
            versions = store.versions(source)
            previous = st.selectbox("可恢复历史快照", versions)
            if st.button("⏪ 恢复选中快照", disabled=previous == snapshot.id):
                try:
                    store.restore(source, previous, snapshot.revision)
                    st.rerun()
                except ValueError as exc:
                    show_error(exc)


def metric_studio(store):
    sources = store.sources()
    render_topbar(
        "Metric Studio · 语义层与业务指标中心",
        "统一管理业务指标口径、版本演化与维度授权，所有指标经语义编译器校验后生效",
        extra_pill=("dp-pill-purple", f"可用数据源 {len(sources)} 个"),
    )
    if not sources:
        with st.container(border=True):
            st.info(
                "当前工作区尚未发布自定义数据源。请先通过 Quick Start 上传 CSV 并发布快照。"
            )
            if st.button("🚀 前往 Quick Start 上传数据", type="primary"):
                st.session_state["nav_page"] = "Quick Start"
                st.rerun()
        return

    source = st.selectbox(
        "选择指标所属数据源", list(sources), format_func=sources.__getitem__
    )
    snapshot = store.snapshot(source)

    tab_rec, tab_adv = st.tabs(
        ["✨ 智能指标推荐与批量发布", "🛠️ 高级 MetricSpec JSON 定义"]
    )
    with tab_rec:
        _render_metric_recommendations_panel(store, source, key_prefix="ms")

    with tab_adv:
        with st.container(border=True):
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
                "支持 sum、avg、count_rows、count、count_distinct；使用 combine=ratio 及 other 声明比率指标。"
            )
            with st.expander("查看当前已授权表与字段目录"):
                st.json(
                    {
                        table.name: {
                            col.name: col.label for col in table.columns if col.allowed
                        }
                        for table in snapshot.definition.tables
                    }
                )
            raw = json_editor(
                "指标定义（MetricSpec JSON）",
                value.model_dump(mode="json") if value else seed,
                f"metric-config-{source}-{chosen}-{version}",
            )
            if st.button("✅ 校验并发布指标", type="primary"):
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
    if st.button("分析自定义数据", type="primary"):
        try:
            request = OperatorRequest.model_validate_json(raw)
            result = service.operator(request)
            st.write(f"状态 {result['status']} · 快照 {result['snapshot']}")
            with st.expander("分析口径与数据覆盖"):
                st.json(result.get("scope", {}))
            st.dataframe(result["rows"], hide_index=True, use_container_width=True)
            with st.expander("查询证据"):
                st.json(result["evidence"])
        except (ValueError, OSError) as exc:
            show_error(exc)


def show_board(run):
    """Render a declarative BI dashboard with SaaS cards and rounded Plotly charts."""
    kpi_comps = [c for c in run["components"] if c["chart"] == "kpi"]
    chart_comps = [c for c in run["components"] if c["chart"] != "kpi"]

    if kpi_comps:
        k_cols = st.columns(min(4, len(kpi_comps)))
        for idx, comp in enumerate(kpi_comps):
            data = comp["data"]
            rows = data["rows"]
            unit = (
                data.get("unit")
                or data.get("scope", {}).get("definition", {}).get("unit")
                or "count"
            )
            val_raw = rows[0].get("value") if rows else None
            with k_cols[idx % len(k_cols)]:
                st.metric(
                    comp["title"],
                    format_display_value(val_raw, unit)
                    if val_raw is not None
                    else "不可计算",
                )
                if data.get("evidence"):
                    qid = data["evidence"][0]["query_id"][:10]
                    st.caption(f"Query `{qid}...`")

    columns = None
    used = 12
    for c_idx, component in enumerate(chart_comps):
        width = component["width"]
        if width == 12 or used + width > 12:
            columns = st.columns([width, 12 - width]) if width < 12 else None
            used = 0
        area = st.container() if columns is None else columns[int(used > 0)]
        used += width
        accent = _SERIES_PALETTE[c_idx % len(_SERIES_PALETTE)]
        with area:
            data = component["data"]
            rows, kind = data["rows"], component["chart"]
            st.markdown(f"##### {component['title']}")
            if data["status"] != "ok":
                st.warning(f"数据状态 `{data['status']}`，请检查时间覆盖与空值说明。")
            if not rows:
                st.info(f"当前筛选条件下无记录（状态：`{data['status']}`）")
                continue
            numbers = [
                float(Fraction(row["value"])) if row.get("value") is not None else None
                for row in rows
            ]
            keys = [" / ".join(str(item) for item in row["key"]) for row in rows]
            if kind == "line":
                fill_rgba = (
                    "rgba(55, 201, 154, 0.12)"
                    if accent == COLOR_GREEN
                    else "rgba(77, 163, 255, 0.12)"
                )
                fig = go.Figure(
                    go.Scatter(
                        x=keys,
                        y=numbers,
                        mode="lines+markers",
                        line={"color": accent, "width": 2.6, "shape": "spline"},
                        marker={"size": 6, "color": accent},
                        fill="tozeroy",
                        fillcolor=fill_rgba,
                    )
                )
                apply_saas_chart_layout(fig, height=300, show_legend=False)
                st.plotly_chart(fig, width="stretch")
            elif kind == "funnel":
                fig = go.Figure(
                    go.Funnel(
                        y=keys,
                        x=[row["count"] for row in rows],
                        marker={"color": COLOR_PURPLE},
                    )
                )
                apply_saas_chart_layout(fig, height=300)
                st.plotly_chart(fig, width="stretch")
            elif kind == "retention":
                fig = go.Figure(
                    go.Heatmap(
                        x=["留存率 %"],
                        y=keys,
                        z=[[n] for n in numbers],
                        colorscale=[[0, "#EBF5FF"], [1, COLOR_BLUE]],
                    )
                )
                apply_saas_chart_layout(fig, height=300)
                st.plotly_chart(fig, width="stretch")
                st.dataframe(rows, hide_index=True, use_container_width=True)
            elif kind in {"bar", "stack", "rank", "contribution"}:
                if kind == "stack" and all(len(row["key"]) == 2 for row in rows):
                    figure = go.Figure()
                    for l_idx, layer in enumerate(
                        sorted({str(row["key"][1]) for row in rows})
                    ):
                        pairs = [
                            (row["key"][0], n)
                            for row, n in zip(rows, numbers, strict=True)
                            if str(row["key"][1]) == layer
                        ]
                        figure.add_bar(
                            x=[p[0] for p in pairs],
                            y=[p[1] for p in pairs],
                            name=layer,
                            marker_color=_SERIES_PALETTE[l_idx % len(_SERIES_PALETTE)],
                        )
                    figure.update_layout(barmode="stack")
                    apply_saas_chart_layout(figure, height=300, show_legend=True)
                else:
                    colors = [
                        COLOR_NEGATIVE if n is not None and n < 0 else accent
                        for n in numbers
                    ]
                    figure = go.Figure(go.Bar(x=keys, y=numbers, marker_color=colors))
                    apply_saas_chart_layout(figure, height=300, show_legend=False)
                st.plotly_chart(figure, width="stretch")
            else:
                st.dataframe(rows, hide_index=True, use_container_width=True)
            with st.expander(f"查看口径与查询证据 · {component['id']}"):
                st.caption(f"查询窗口：{data.get('window')}")
                if data.get("evidence"):
                    st.dataframe(
                        data["evidence"], hide_index=True, use_container_width=True
                    )
                if data.get("scope"):
                    st.json(data["scope"], expanded=False)

    st.download_button(
        "📥 下载当前看板数据与证据 (.json)",
        json.dumps(run, ensure_ascii=False, indent=2),
        "dashboard-report.json",
        "application/json",
        key=f"dl-board-{run.get('dashboard', 'current')}-{uuid4().hex[:6]}",
    )


def dashboard_studio(service):
    from datapilot.studio.analyst_service import draft_board

    store = service.studio()
    sources = store.sources()
    versions = dashboard_versions(store)
    render_topbar(
        "Dashboard Studio · 动态 BI 看板工作台",
        "支持一键生成看板、全局日期与维度联动重算、多版本持久化保存与跨会话恢复",
        extra_pill=("dp-pill-green", f"已保存看板 {len(versions)} 个"),
    )
    if not sources:
        with st.container(border=True):
            st.info("尚未发布自定义数据。请先在 Quick Start 上传数据并发布指标。")
            if st.button("🚀 前往 Quick Start 上传数据", type="primary"):
                st.session_state["nav_page"] = "Quick Start"
                st.rerun()
        return

    with st.container(border=True):
        top_c1, top_c2, top_c3, top_c4 = st.columns([0.28, 0.28, 0.22, 0.22])
        source = top_c1.selectbox(
            "看板数据源", list(sources), format_func=sources.__getitem__
        )
        snapshot = store.snapshot(source)
        available = metrics(store, source)
        meta = load_source_context(store, source)
        default_w_start = meta.get("observed_start") or "2025-02-01"
        default_w_end = (
            (date.fromisoformat(meta["observed_end"]) + timedelta(days=1)).isoformat()
            if meta.get("observed_end")
            else "2025-03-01"
        )
        saved = top_c2.selectbox("已保存看板列表", ["新看板", *versions])
        mode = f"board-{source}-{saved}"
        state = st.session_state

        load_clicked = top_c3.button(
            "📂 加载选中看板",
            disabled=saved == "新看板",
            use_container_width=True,
        )
        auto_clicked = top_c4.button(
            "✨ 一键生成默认看板",
            disabled=not available,
            use_container_width=True,
        )

        if load_clicked:
            try:
                ver_loaded, spec_loaded = load_dashboard(store, saved)
                if spec_loaded.source != source:
                    raise ValueError(
                        f"看板 `{saved}` 绑定在数据源 `{spec_loaded.source}`，请先切换看板数据源。"
                    )
                dumped = spec_loaded.model_dump(mode="json")
                state[mode] = (ver_loaded, dumped)
                auto_run = service.dashboard(spec_loaded, window=spec_loaded.window)
                state[mode + "-active-run"] = auto_run
                st.success(f"已加载看板 `{saved}` v{ver_loaded} 并完成实时数据渲染。")
            except (ValueError, OSError) as exc:
                show_error(exc)

        if auto_clicked:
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
                state[mode + "-active-run"] = service.dashboard(
                    auto_spec, window=auto_spec.window
                )
                st.rerun()
            except (ValueError, OSError) as exc:
                show_error(exc)

        if mode not in state:
            if saved != "新看板":
                try:
                    ver_loaded, spec_loaded = load_dashboard(store, saved)
                    if spec_loaded.source == source:
                        state[mode] = (ver_loaded, spec_loaded.model_dump(mode="json"))
                except (ValueError, OSError):
                    pass
            if mode not in state:
                state[mode] = (
                    0,
                    {
                        "id": "board_" + uuid4().hex[:8],
                        "title": f"{snapshot.definition.label}经营看板",
                        "source": source,
                        "snapshot": snapshot.id,
                        "components": [],
                        "window": {"start": default_w_start, "end": default_w_end},
                    },
                )

        version, draft = state[mode]
        if draft["snapshot"] != snapshot.id:
            st.warning("此看板固定在历史快照上，请恢复对应数据源快照或生成新看板。")

        all_dims = sorted(
            {d for _, (_, mspec) in available.items() for d in mspec.dimensions}
        )
        dim_tip = f"例如 {all_dims[0]}=值" if all_dims else "表名.字段名=值"
        f1, f2, f3, f4, f5 = st.columns([0.22, 0.22, 0.24, 0.16, 0.16])
        start = f1.date_input(
            "全局开始日",
            date.fromisoformat(draft["window"]["start"]),
            key=f"{mode}-start",
        )
        end = f2.date_input(
            "全局结束日（不含）",
            date.fromisoformat(draft["window"]["end"]),
            key=f"{mode}-end",
        )
        global_filter = f3.text_input(
            f"全局维度过滤（可选，{dim_tip}）", key=f"{mode}-gfilter"
        )
        linked_origin = f4.text_input("联动源组件 ID", key=f"{mode}-lorigin")
        linked_filter = f5.text_input("下钻过滤（字段=值）", key=f"{mode}-lfilter")

    with st.expander(
        "➕ 组件编排与高级 DashboardSpec 配置", expanded=not draft["components"]
    ):
        add_c1, add_c2, add_c3, add_c4 = st.columns(4)
        selected = add_c1.selectbox("选择指标", list(available) or [None])
        kind = add_c2.selectbox(
            "分析算子",
            [
                "kpi",
                "trend",
                "breakdown",
                "rank",
                "contribution",
                "funnel",
                "retention",
            ],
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
        chart_type = add_c3.selectbox(
            "图表类型",
            [default_charts[kind], "table"]
            if kind not in {"trend", "breakdown"}
            else [default_charts[kind], "table", "stack"],
        )
        width = add_c4.selectbox("栅格列宽", [12, 6, 4, 8])
        dim_c1, dim_c2 = st.columns(2)
        dims = dim_c1.multiselect(
            "分组维度",
            available[selected][1].dimensions if selected else (),
            max_selections=2,
        )
        grain = dim_c2.selectbox("时间粒度", ["day", "week", "month"])
        if st.button(
            "➕ 添加组件到当前看板",
            disabled=not selected or len(draft["components"]) >= 8,
        ):
            draft["components"].append(
                {
                    "id": "view_" + uuid4().hex[:8],
                    "title": f"{available[selected][1].label} ({kind})",
                    "chart": chart_type,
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
                "管理已有组件", [item["id"] for item in draft["components"]]
            )
            position = next(
                i
                for i, item in enumerate(draft["components"])
                if item["id"] == component
            )
            actions = st.columns(2)
            if actions[0].button("⬆️ 上移组件", disabled=position == 0):
                draft["components"][position - 1], draft["components"][position] = (
                    draft["components"][position],
                    draft["components"][position - 1],
                )
            if actions[1].button("🗑️ 删除组件"):
                draft["components"].pop(position)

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

        fingerprint = json.dumps(draft, ensure_ascii=False, sort_keys=True)
        raw = json_editor(
            "DashboardSpec JSON（高级编辑）",
            draft,
            mode + sha256(fingerprint.encode()).hexdigest()[:10],
        )

    id_col, btn1, btn2, btn3 = st.columns([0.26, 0.27, 0.27, 0.20])
    board_id_input = id_col.text_input(
        "看板标识",
        value=str(draft.get("id", "board_main")),
        label_visibility="collapsed",
        placeholder="看板标识（如 retail_exec_board）",
        key=f"{mode}-board-id",
    )
    if btn1.button(
        "🔄 重新计算看板",
        type="primary",
        disabled=not draft["components"],
        use_container_width=True,
    ):
        try:
            spec = DashboardSpec.model_validate_json(raw)

            def condition(text):
                field, value = text.split("=", 1)
                return Filter(field=field.strip(), value=value.strip())

            with st.spinner("正在执行受控 SQL 重算所有看板组件..."):
                result = service.dashboard(
                    spec,
                    window=WindowSpec(start=start, end=end),
                    filters=(condition(global_filter),) if global_filter else (),
                    selection=(linked_origin, condition(linked_filter))
                    if linked_origin and linked_filter
                    else None,
                )
            state[mode + "-active-run"] = result
            st.success("看板组件已全部重算完成！")
        except (ValueError, OSError) as exc:
            show_error(exc)

    if btn2.button(
        "💾 保存看板版本",
        disabled=not draft["components"],
        use_container_width=True,
    ):
        try:
            parsed_draft = json.loads(raw)
            if board_id_input.strip():
                parsed_draft["id"] = board_id_input.strip()
            spec = DashboardSpec.model_validate(parsed_draft)
            expected_v = dashboard_versions(store).get(spec.id, 0)
            version = save_dashboard(store, spec, expected_v)
            state[mode] = (version, spec.model_dump(mode="json"))
            st.success(f"已保存看板 `{spec.id}` v{version}！")
        except (ValueError, OSError) as exc:
            show_error(exc)

    btn3.caption(
        f"快照 `{draft['snapshot'][:10]}...` · 版本 `v{version}` · 组件 `{len(draft['components'])}` 个"
    )

    active_run = state.get(mode + "-active-run")
    if active_run:
        st.divider()
        show_board(active_run)
    elif not draft["components"]:
        st.info(
            "点击上方「✨ 一键生成默认看板」或展开「组件编排」添加图表后即可预览与保存。"
        )


def strategy_studio(service):
    from datapilot.studio.workflow import AnalysisInput

    store = service.studio()
    available = store.sources()
    model_status = inspect_model_status(store)
    render_topbar(
        "Strategy Advisor · 经营问题诊断与策略顾问",
        "围绕已验证指标事实回答 What happened / Why did it happen / What should we do next，严格区分相关性与因果",
        model_status=model_status,
    )
    if not available:
        with st.container(border=True):
            st.info("尚未发布自定义数据。请先在 Quick Start 上传数据并确认业务指标。")
            if st.button("🚀 前往 Quick Start 上传数据", type="primary"):
                st.session_state["nav_page"] = "Quick Start"
                st.rerun()
        return

    with st.container(border=True):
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
        start = c1.date_input("分析开始日（含）", def_start, key=scope + "-from")
        end = c2.date_input("分析结束日（不含）", def_end, key=scope + "-to")
        mode = c3.selectbox(
            "分析执行模式",
            ["offline", "deepseek"],
            format_func={
                "offline": "本地确定性诊断（推荐 · 零外发）",
                "deepseek": "AI 模型多步自主分析（需宿主出站许可）",
            }.__getitem__,
        )

        pub_ids = list(published)
        default_reqs = pub_ids[:2] if len(pub_ids) >= 2 else pub_ids[:1]
        req_metrics = st.multiselect(
            "明确要求覆盖的业务指标（确定性保留，防止多指标分析遗漏）",
            pub_ids,
            default=default_reqs,
            format_func=lambda k: f"{published[k][1].label} ({k})",
            max_selections=4,
            key=scope + "-req-metrics",
        )

        ordered_labels = [
            published[m][1].label
            for m in (req_metrics or pub_ids[:2])
            if m in published
        ]
        suggested_q = (
            f"分析{'与'.join(ordered_labels)}的趋势与波动结构，并提出核查建议"
            if ordered_labels
            else "分析核心业务指标表现并定位需核查的经营环节"
        )
        question = st.text_input(
            "业务目标与问题",
            value=suggested_q,
            max_chars=120,
            key=scope + "-question",
        )
        with st.expander("可选：事件漏斗／留存映射 JSON"):
            event = st.text_input("已确认的事件映射（JSON，可选）")
        if st.button(
            "🚀 启动多步骤经营诊断与策略生成",
            type="primary",
            use_container_width=True,
        ):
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
                with st.spinner("正在执行受控分析工作流、事实注册与证据核验..."):
                    report_out = service.analyst(plan, mode=mode)
                    # In offline local deterministic mode, synthesize grounded What/Why/Next report from verified tasks
                    if (
                        mode == "offline"
                        and not report_out.get("strategy")
                        and report_out.get("tasks")
                    ):
                        diag = _build_local_deterministic_diagnosis(
                            run_id=report_out["run_id"],
                            intent={
                                "question": question,
                                "source": source,
                                "snapshot_id": snapshot.id,
                                "source_label": snapshot.definition.label,
                                "metrics": [
                                    t["request"]["metric"]
                                    for t in report_out["tasks"]
                                    if t["request"].get("metric") in published
                                ]
                                or list(published)[:1],
                                "window": WindowSpec(start=start, end=end),
                                "dimension_label": None,
                            },
                            published=published,
                            tasks=report_out["tasks"],
                            facts=report_out.get("facts", []),
                            business_context=meta.get("business_context") or "",
                        )
                        report_out = dict(report_out)
                        report_out["strategy"] = diag
                        report_out["strategy_origin"] = "local_deterministic"
                        report_out["report_status"] = diag["report_status"]
                    st.session_state[scope] = report_out
            except (ValueError, OSError, ModelError) as exc:
                show_error(exc)

    report = st.session_state.get(scope)
    if report:
        origin_is_ai = report.get("strategy_origin") == "autonomous_model"
        origin_label = (
            "AI 模型自主分析 (autonomous_model)"
            if origin_is_ai
            else "本地确定性诊断 (local_deterministic · 数据零外发)"
        )
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("运行状态", str(report["status"]).upper())
        m2.metric("已完成分析任务", f"{len(report.get('tasks', []))} 项")
        m3.metric("受控 SQL 查询数", f"{report.get('query_calls', 0)} 次")
        m4.metric("已核验数据事实", f"{len(report.get('facts', []))} 条")

        if report["stop_reason"]:
            stop_hints = {
                "clarification": "未能唯一识别业务指标或存在未定义指标概念，请明确指定上方已发布的业务指标。",
                "egress_denied": "当前数据源未开启外部模型出站许可，自有数据请切换为「本地确定性诊断」模式。",
            }
            st.warning(
                f"停止原因：`{report['stop_reason']}`。{stop_hints.get(report['stop_reason'], '')}"
            )

        if report.get("completion") and report["completion"].get("missing"):
            st.warning("部分必需分析或证据尚未完成（不会标为完整报告）")
            st.json(
                {
                    "缺失项": report["completion"]["missing"],
                    "已声明分析": report.get("requirements", []),
                }
            )

        if report.get("strategy"):
            with st.container(border=True):
                pill_cls = "dp-pill-orange" if origin_is_ai else "dp-pill-green"
                st.markdown(
                    f'<div style="margin-bottom:0.5rem;"><span class="dp-pill {pill_cls}">{origin_label}</span></div>',
                    unsafe_allow_html=True,
                )
                if rendered := report["strategy"].get("markdown"):
                    st.markdown(rendered)
                else:
                    st.json(report["strategy"])

        with st.expander("🔍 查看逐任务查询结果与证据链明细"):
            for task in report["tasks"]:
                st.markdown(
                    f"**{task['id']}** · `{task['request']['kind']}` · 指标 `{task['request'].get('metric') or 'event'}` · 动机：{task['reason']}"
                )
                st.dataframe(
                    task["result"]["rows"], hide_index=True, use_container_width=True
                )
                st.dataframe(
                    task["result"]["evidence"],
                    hide_index=True,
                    use_container_width=True,
                )

        ex1, ex2 = st.columns(2)
        if rendered := report.get("strategy", {}).get("markdown"):
            ex1.download_button(
                "📄 下载经营策略报告 (.md)",
                rendered,
                f"{source}-strategy-report.md",
                "text/markdown",
                use_container_width=True,
            )
        ex2.download_button(
            "🗂️ 下载策略运行审计包 (.json)",
            json.dumps(report, ensure_ascii=False, indent=2),
            f"{source}-strategy-audit.json",
            "application/json",
            use_container_width=True,
        )


def report_studio(service):
    from datapilot.jobs import JobSpec, Scheduler

    store = service.studio()
    boards = dashboard_versions(store)
    render_topbar(
        "Automation & Reports · 自动化周期报告",
        "基于已保存看板幂等生成周期报告，保留 SQLite 运行台账与完整查询证据",
        extra_pill=("dp-pill-blue", f"可调度看板 {len(boards)} 个"),
    )
    report_dir = Path(store.root) / "reports"
    scheduler = Scheduler(report_dir, service)
    if boards:
        with st.container(border=True):
            c1, c2 = st.columns(2)
            choice = c1.selectbox("选择已保存看板", list(boards))
            version, spec = load_dashboard(store, choice)
            reference = c2.date_input("报告参考日", spec.window.end)
            names = tuple(
                dict.fromkeys(
                    item.query.metric for item in spec.components if item.query.metric
                )
            )
            if st.button(
                "📑 立即生成本地看板报告",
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
                        f"报告生成成功：Run ID `{run['run_id']}`（状态：{run['status']}）"
                    )
                    if run["status"] == "completed":
                        md_file = scheduler.directory / run["run_id"] / "report.md"
                        content = md_file.read_text(encoding="utf-8")
                        st.markdown(content)
                        st.download_button(
                            "📄 下载已生成周期报告 (.md)",
                            content,
                            f"{choice}-report.md",
                            "text/markdown",
                        )
                except (OSError, ValueError) as exc:
                    show_error(exc)
    else:
        with st.container(border=True):
            st.info("保存看板后即可在此处一键生成带证据链的周期 Markdown 报告。")
            if st.button("📊 前往 Dashboard Studio 创建看板", type="primary"):
                st.session_state["nav_page"] = "Dashboard Studio"
                st.rerun()
    with st.expander("查看命令行定时任务调度示例"):
        st.code(
            "uv run --no-sync python -m datapilot.jobs tick --job configs/retail_report_job.json",
            language="bash",
        )
