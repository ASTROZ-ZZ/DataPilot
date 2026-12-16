"""Unified natural-language business analysis, interactive dashboard draft, and grounded diagnosis."""

import json
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path
from uuid import uuid4

from datapilot.semantic.analytics import shift_month
from datapilot.studio.dashboard import (
    DashboardComponent,
    DashboardSpec,
    validate_dashboard,
)
from datapilot.studio.facts import register_fact
from datapilot.studio.metrics import metrics
from datapilot.studio.onboarding import load_source_context
from datapilot.studio.operators import OperatorRequest
from datapilot.studio.specs import StudioError, WindowSpec
from datapilot.studio.workflow import AnalysisInput

_UNCONFIGURED_CONCEPTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("净利润", ("净利", "net_profit", "profit")),
    ("毛利润", ("毛利", "gross_profit", "margin")),
    ("利润率", ("利润率", "margin", "profit_rate")),
    ("利润", ("利润", "profit", "margin")),
    ("投资回报率", ("roi", "回报率", "return_on_investment")),
    ("ROI", ("roi", "回报率")),
    ("退款率", ("退款率", "refund_rate", "refund")),
    ("退款金额", ("退款", "refund")),
    ("平台净收入", ("平台净收入", "net_income", "platform_net")),
    ("复购率", ("复购", "repurchase", "repeat")),
)

_OVERVIEW_CUES = (
    "整体",
    "全面",
    "概况",
    "概览",
    "总览",
    "核心指标",
    "经营表现",
    "业务表现",
    "所有指标",
    "全部指标",
    "经营诊断",
    "经营情况",
)


def format_display_value(value: str | Fraction | None, unit: str) -> str:
    if value is None:
        return "不可计算"
    frac = value if isinstance(value, Fraction) else Fraction(str(value))
    if frac.denominator == 1:
        num_str = f"{frac.numerator:,}"
    else:
        with localcontext() as ctx:
            ctx.prec = 42
            dec = Decimal(frac.numerator) / Decimal(frac.denominator)
            num_str = f"{dec:,.2f}"
    if unit == "%":
        return f"{num_str}%"
    if unit == "cents":
        with localcontext() as ctx:
            ctx.prec = 42
            major = Decimal(frac.numerator) / (Decimal(frac.denominator) * Decimal(100))
        return f"{num_str} 分（{major:,.2f} 元/USD）"
    if unit and unit not in {"count", "number"}:
        return f"{num_str} {unit}"
    return num_str


def _is_single_complete_month(window: WindowSpec) -> bool:
    return window.start.day == 1 and window.end == shift_month(window.start, 1)


def _extract_window_from_question(question: str, fallback: WindowSpec) -> WindowSpec:
    # 1. Explicit ISO range: YYYY-MM-DD 至/到/~ YYYY-MM-DD (inclusive end converted to exclusive)
    iso_range = re.search(
        r"(\d{4}-\d{2}-\d{2})\s*(?:至|到|~|—|-|to)\s*(\d{4}-\d{2}-\d{2})",
        question,
        re.I,
    )
    if iso_range:
        start_d = date.fromisoformat(iso_range.group(1))
        end_raw = date.fromisoformat(iso_range.group(2))
        end_d = (
            end_raw
            if "不含" in question
            else (end_raw + timedelta(days=1) if end_raw >= start_d else end_raw)
        )
        if 0 < (end_d - start_d).days <= 732:
            return WindowSpec(start=start_d, end=end_d)

    # 2. Explicit year-month: YYYY年M月 or YYYY-MM
    ym_match = re.search(r"(20\d{2})\s*[年/-]\s*(1[0-2]|0?[1-9])(?:\s*月|\b)", question)
    if ym_match:
        year = int(ym_match.group(1))
        month = int(ym_match.group(2))
        start_d = date(year, month, 1)
        return WindowSpec(start=start_d, end=shift_month(start_d, 1))

    # 3. Relative Chinese month in same fallback year: e.g. 一月..十二月
    cn_months = {
        "一月": 1,
        "二月": 2,
        "三月": 3,
        "四月": 4,
        "五月": 5,
        "六月": 6,
        "七月": 7,
        "八月": 8,
        "九月": 9,
        "十月": 10,
        "十一月": 11,
        "十二月": 12,
    }
    for token in sorted(cn_months, key=len, reverse=True):
        if token in question:
            start_d = date(fallback.start.year, cn_months[token], 1)
            return WindowSpec(start=start_d, end=shift_month(start_d, 1))

    return fallback


def match_metrics_in_question(
    question: str, published: dict[str, tuple[int, object]]
) -> list[str]:
    """Match published metrics longest-first on non-overlapping spans, detecting label ambiguity."""
    by_label: dict[str, list[str]] = {}
    for metric_id, (_, spec) in published.items():
        by_label.setdefault(spec.label, []).append(metric_id)

    for label, ids in by_label.items():
        if (
            len(ids) > 1
            and label in question
            and not any(mid in question for mid in ids)
        ):
            raise StudioError(
                "clarification",
                f"指标名称「{label}」对应多个不同版本或口径定义（{', '.join(ids)}），请在问题中指明具体指标 ID。",
            )

    tokens: list[tuple[str, str]] = []
    for metric_id, (_, spec) in published.items():
        tokens.append((spec.label, metric_id))
        tokens.append((metric_id, metric_id))
    tokens.sort(key=lambda pair: (-len(pair[0]), pair[1]))

    occupied: list[tuple[int, int]] = []
    matched: list[tuple[int, str]] = []
    for phrase, metric_id in tokens:
        if not phrase:
            continue
        start_pos = 0
        while True:
            idx = question.find(phrase, start_pos)
            if idx == -1:
                break
            end_pos = idx + len(phrase)
            if not any(not (end_pos <= s or idx >= e) for s, e in occupied):
                occupied.append((idx, end_pos))
                matched.append((idx, metric_id))
                break
            start_pos = idx + 1

    matched.sort(key=lambda item: item[0])
    return list(dict.fromkeys(metric_id for _, metric_id in matched))


def check_unconfigured_metric_concepts(
    question: str, published: dict[str, tuple[int, object]]
) -> None:
    """Raise clarification if the question explicitly asks for a business concept absent from schema."""
    corpus = " ".join(
        f"{mid} {spec.label} {spec.description}".casefold()
        for mid, (_, spec) in published.items()
    )
    lower_q = question.casefold()
    for concept, synonyms in _UNCONFIGURED_CONCEPTS:
        if concept.casefold() in lower_q and not any(tok in corpus for tok in synonyms):
            available_labels = "、".join(spec.label for _, spec in published.values())
            raise StudioError(
                "clarification",
                f"当前数据源尚未定义与「{concept}」对应的业务指标（系统不会伪造数据中不存在的业务事实）。"
                f"当前可用指标为：{available_labels}。",
            )


def parse_custom_nl_intent(
    store,
    source: str,
    question: str,
    default_window: WindowSpec,
    *,
    default_grain: str | None = None,
    default_comparison: str = "mom",
) -> dict[str, object]:
    text = question.strip()
    if not 1 <= len(text) <= 160:
        raise StudioError("clarification", "请输入 1～160 字的明确业务问题。")
    snapshot = store.snapshot(source)
    published = metrics(store, source)
    if not published:
        raise StudioError(
            "missing_metric",
            "当前数据源尚未发布业务指标，请先在「快速开始」或「Metric Studio」确认并发布指标。",
        )

    check_unconfigured_metric_concepts(text, published)
    selected = match_metrics_in_question(text, published)
    if not selected:
        if any(cue in text for cue in _OVERVIEW_CUES):
            selected = list(published)[:3]
        else:
            available_labels = "、".join(
                f"{spec.label} ({mid})" for mid, (_, spec) in published.items()
            )
            raise StudioError(
                "clarification",
                f"未能从问题中可靠识别已发布的业务指标。请明确提及已发布指标（{available_labels}），或询问「整体核心指标经营概况」。",
            )

    window = _extract_window_from_question(text, default_window)
    days = (window.end - window.start).days
    if any(w in text for w in ("按日", "每日", "每天", "日趋势", "按天")):
        grain = "day"
    elif any(w in text for w in ("按周", "每周", "周趋势")):
        grain = "week"
    elif any(w in text for w in ("按月", "每月", "月度", "月趋势")):
        grain = "month"
    elif default_grain in {"day", "week", "month"}:
        grain = default_grain
    else:
        grain = "day" if days <= 45 else ("week" if days <= 180 else "month")

    if "同比" in text and "环比" in text:
        raise StudioError(
            "clarification", "请分别询问「环比」或「同比」变化，避免基期口径混淆。"
        )
    comparison = "yoy" if "同比" in text else default_comparison
    compare_cues = (
        "同比",
        "环比",
        "上月",
        "上个月",
        "上期",
        "对比",
        "相比",
        "变化",
        "变动",
        "增长",
        "下滑",
        "下降",
    )
    wants_compare = any(cue in text for cue in compare_cues)

    # Identify column labels for dimension matching
    col_labels = {
        f"{t.name}.{c.name}": c.label
        for t in snapshot.definition.tables
        for c in t.columns
        if c.allowed
    }
    primary_spec = published[selected[0]][1]
    matched_dim: str | None = None
    for dim_ref in primary_spec.dimensions:
        dim_label = col_labels.get(dim_ref, "")
        short_name = dim_ref.split(".", 1)[-1]
        if (dim_label and dim_label in text) or dim_ref in text or short_name in text:
            matched_dim = dim_ref
            break
    if matched_dim is None and primary_spec.dimensions:
        # Prefer categorical (non-time) dimension when user asks for breakdown/ranking or general diagnosis
        non_time_dims = [d for d in primary_spec.dimensions if d != primary_spec.time]
        if non_time_dims and any(
            cue in text
            for cue in (
                "拆解",
                "分组",
                "渠道",
                "类别",
                "分类",
                "地区",
                "结构",
                "贡献",
                "排名",
                "前十",
                "各",
                "诊断",
                "整体",
                "全面",
            )
        ):
            matched_dim = non_time_dims[0]
        elif any(cue in text for cue in ("排名", "前十", "峰值", "拆解")):
            matched_dim = primary_spec.dimensions[0]

    wants_rank = any(
        cue in text for cue in ("排名", "前十", "top", "最高", "最低", "排行")
    )

    return {
        "question": text,
        "source": source,
        "snapshot_id": snapshot.id,
        "source_label": snapshot.definition.label,
        "metrics": selected,
        "window": window,
        "grain": grain,
        "comparison": comparison,
        "wants_compare": wants_compare,
        "can_month_compare": _is_single_complete_month(window),
        "dimension": matched_dim,
        "dimension_label": col_labels.get(matched_dim, matched_dim)
        if matched_dim
        else None,
        "wants_rank": wants_rank,
        "column_labels": col_labels,
    }


def build_workbench_dashboard_spec(
    store,
    source: str,
    window: WindowSpec,
    *,
    metric_ids: list[str] | None = None,
    grain: str = "day",
    dimension: str | None = None,
    board_id: str | None = None,
    title: str | None = None,
) -> DashboardSpec:
    """Create a validated, interactive DashboardSpec from published source metrics."""
    snapshot = store.snapshot(source)
    published = metrics(store, source)
    if not published:
        raise StudioError("missing_metric", "请先发布至少一项业务指标。")
    chosen_ids = [m for m in (metric_ids or list(published)) if m in published][:4]
    if not chosen_ids:
        chosen_ids = list(published)[:3]

    components: list[DashboardComponent] = []
    # Row 1: KPI summary cards (up to 3 metrics)
    kpi_metrics = chosen_ids[:3]
    kpi_width = 4 if len(kpi_metrics) == 3 else (6 if len(kpi_metrics) == 2 else 12)
    for idx, mid in enumerate(kpi_metrics, 1):
        ver, mspec = published[mid]
        components.append(
            DashboardComponent(
                id=f"kpi_{idx}",
                title=f"{mspec.label}（汇总）",
                chart="kpi",
                width=kpi_width,
                query=OperatorRequest(
                    kind="kpi",
                    source=source,
                    snapshot=snapshot.id,
                    metric=mid,
                    metric_version=ver,
                    window=window,
                ),
            )
        )

    # Row 2: Primary metric time trend
    p_id = chosen_ids[0]
    p_ver, p_spec = published[p_id]
    grain_labels = {"day": "按日", "week": "按周", "month": "按月"}
    components.append(
        DashboardComponent(
            id="trend_primary",
            title=f"{p_spec.label} · {grain_labels.get(grain, grain)}趋势",
            chart="line",
            width=12
            if len(chosen_ids) == 1 and not (dimension or p_spec.dimensions)
            else 6,
            query=OperatorRequest(
                kind="trend",
                source=source,
                snapshot=snapshot.id,
                metric=p_id,
                metric_version=p_ver,
                window=window,
                grain=grain,
            ),
        )
    )

    # Row 2 right / Row 3: Secondary metric trend or primary dimension breakdown / top rank
    eff_dim = (
        dimension
        if dimension and dimension in p_spec.dimensions
        else (p_spec.dimensions[0] if p_spec.dimensions else None)
    )
    if eff_dim:
        components.append(
            DashboardComponent(
                id="breakdown_primary",
                title=f"{p_spec.label} · 维度拆解 / Top 10",
                chart="bar",
                width=6,
                query=OperatorRequest(
                    kind="top" if eff_dim == p_spec.time else "breakdown",
                    source=source,
                    snapshot=snapshot.id,
                    metric=p_id,
                    metric_version=p_ver,
                    window=window,
                    dimensions=(eff_dim,),
                    limit=10,
                ),
            )
        )
    elif len(chosen_ids) >= 2:
        s_id = chosen_ids[1]
        s_ver, s_spec = published[s_id]
        components.append(
            DashboardComponent(
                id="trend_secondary",
                title=f"{s_spec.label} · {grain_labels.get(grain, grain)}趋势",
                chart="line",
                width=6,
                query=OperatorRequest(
                    kind="trend",
                    source=source,
                    snapshot=snapshot.id,
                    metric=s_id,
                    metric_version=s_ver,
                    window=window,
                    grain=grain,
                ),
            )
        )

    if len(chosen_ids) >= 2 and eff_dim and len(components) < 6:
        s_id = chosen_ids[1]
        s_ver, s_spec = published[s_id]
        components.append(
            DashboardComponent(
                id="trend_secondary",
                title=f"{s_spec.label} · {grain_labels.get(grain, grain)}趋势",
                chart="line",
                width=12,
                query=OperatorRequest(
                    kind="trend",
                    source=source,
                    snapshot=snapshot.id,
                    metric=s_id,
                    metric_version=s_ver,
                    window=window,
                    grain=grain,
                ),
            )
        )

    spec = DashboardSpec(
        id=board_id or f"board_{source.removeprefix('custom_')[:24]}",
        title=title or f"{snapshot.definition.label} · 经营分析看板",
        source=source,
        snapshot=snapshot.id,
        window=window,
        components=tuple(components[:8]),
    )
    validate_dashboard(store, spec)
    return spec


def _build_local_deterministic_diagnosis(
    *,
    run_id: str,
    intent: dict[str, object],
    published: dict[str, tuple[int, object]],
    tasks: list[dict[str, object]],
    facts: list[dict[str, object]],
    business_context: str,
) -> dict[str, object]:
    """Generate an honest, non-causal, query-evidence-bound business diagnosis report."""
    window: WindowSpec = intent["window"]
    what_happened: list[str] = []
    why_lines: list[str] = []
    actions: list[dict[str, object]] = []
    all_query_ids: list[str] = []
    limitations: list[str] = []

    for task in tasks:
        res = task["result"]
        for ev in res.get("evidence", []):
            if ev["query_id"] not in all_query_ids:
                all_query_ids.append(ev["query_id"])
        for lim in res.get("limitations", []):
            if lim not in limitations:
                limitations.append(lim)

    # Summarize KPI & Compare tasks (What happened)
    for task in tasks:
        req = task["request"]
        res = task["result"]
        kind = req["kind"]
        mid = req["metric"]
        if mid not in published:
            continue
        mver, mspec = published[mid]
        qids = "、".join(f"`{e['query_id']}`" for e in res.get("evidence", []))
        rows = res.get("rows", [])

        if kind == "compare" and rows:
            row = rows[0]
            cur_txt = format_display_value(row.get("value"), mspec.unit)
            base_txt = format_display_value(row.get("baseline"), mspec.unit)
            chg = row.get("change")
            pct = row.get("change_percent")
            comp_win = res.get("comparison_window") or {}
            if res["status"] == "ok" and chg is not None:
                chg_txt = format_display_value(
                    chg, "个百分点" if mspec.unit == "%" else mspec.unit
                )
                pct_txt = (
                    format_display_value(pct, "%")
                    if pct is not None
                    else "基期为 0 未定义"
                )
                what_happened.append(
                    f"**{mspec.label}**（`{mid}` v{mver}）：本期 `[{window.start}, {window.end})` 为 **{cur_txt}**，"
                    f"对比基期 `[{comp_win.get('start')}, {comp_win.get('end')})` 的 **{base_txt}**，"
                    f"绝对变化 **{chg_txt}**（相对变化 **{pct_txt}**）。［任务 `{task['id']}` · Query ID {qids}］"
                )
            else:
                what_happened.append(
                    f"**{mspec.label}**（`{mid}` v{mver}）：本期观察值为 **{cur_txt}**，基期状态为 `{res['status']}`（基期值 {base_txt}，暂无法形成完整同口径环比/同比率值）。［任务 `{task['id']}` · Query ID {qids}］"
                )
        elif kind == "kpi" and rows:
            val_txt = format_display_value(rows[0].get("value"), mspec.unit)
            what_happened.append(
                f"**{mspec.label}**（`{mid}` v{mver}）：在窗口 `[{window.start}, {window.end})` 内汇总结果为 **{val_txt}**（状态 `{res['status']}`）。［任务 `{task['id']}` · Query ID {qids}］"
            )
        elif kind == "trend" and rows:
            valid_pts = [
                (str(r["key"][0]), Fraction(str(r["value"])))
                for r in rows
                if r.get("value") is not None
            ]
            if len(valid_pts) >= 2:
                peak_k, peak_v = max(valid_pts, key=lambda item: item[1])
                low_k, low_v = min(valid_pts, key=lambda item: item[1])
                first_k, first_v = valid_pts[0]
                last_k, last_v = valid_pts[-1]
                what_happened.append(
                    f"**{mspec.label}时间走势**（粒度 `{req['grain']}`，共 {len(valid_pts)} 个有效周期）："
                    f"首期 `{first_k}` 为 {format_display_value(first_v, mspec.unit)}，末期 `{last_k}` 为 {format_display_value(last_v, mspec.unit)}；"
                    f"峰值出现在 `{peak_k}`（**{format_display_value(peak_v, mspec.unit)}**），低谷出现在 `{low_k}`（**{format_display_value(low_v, mspec.unit)}**）。"
                    f"［任务 `{task['id']}` · Query ID {qids}］"
                )
                if peak_v > low_v:
                    spread = peak_v - low_v
                    why_lines.append(
                        f"**时间波动结构（非因果关联）**：`{mspec.label}` 在 `{peak_k}` 与 `{low_k}` 之间存在 "
                        f"{format_display_value(spread, mspec.unit)} 的峰谷极差（Query ID {qids}）。"
                        "可能与周期性需求波动、节假日效应、促销排期或数据采集批次有关，需结合外部业务日历验证。"
                    )

        elif kind in {"dimension_compare", "contribution", "breakdown", "top"} and rows:
            dim_name = intent.get("dimension_label") or ",".join(
                req.get("dimensions", [])
            )
            if kind == "dimension_compare":
                changed_rows = [
                    (str(r["key"][0]), Fraction(str(r["change"])), r)
                    for r in rows
                    if r.get("change") is not None
                ]
                if changed_rows:
                    worst_k, worst_chg, worst_r = min(changed_rows, key=lambda x: x[1])
                    best_k, best_chg, best_r = max(changed_rows, key=lambda x: x[1])
                    why_lines.append(
                        f"**分组变动定位（`{dim_name}`）**：在 `{mspec.label}` 的分组对比中，"
                        f"`{worst_k}` 变动为 **{format_display_value(worst_chg, mspec.unit)}**（{format_display_value(worst_r.get('baseline'), mspec.unit)} → {format_display_value(worst_r.get('value'), mspec.unit)}），"
                        f"`{best_k}` 变动为 **{format_display_value(best_chg, mspec.unit)}**。［任务 `{task['id']}` · Query ID {qids}］"
                    )
            else:
                ranked_rows = sorted(
                    (
                        (" / ".join(map(str, r["key"])), Fraction(str(r["value"])))
                        for r in rows
                        if r.get("value") is not None
                    ),
                    key=lambda x: -x[1],
                )
                if ranked_rows:
                    top_k, top_v = ranked_rows[0]
                    bot_k, bot_v = ranked_rows[-1]
                    total_sum = sum(v for _, v in ranked_rows)
                    share_note = ""
                    if mspec.additive and total_sum > 0:
                        share_pct = Fraction(100) * top_v / total_sum
                        share_note = f"，占当前已观测分组总量的 **{format_display_value(share_pct, '%')}**"
                    why_lines.append(
                        f"**结构集中度拆解（`{dim_name}`）**：`{mspec.label}` 排名前列的分组为 `{top_k}`"
                        f"（**{format_display_value(top_v, mspec.unit)}**{share_note}），尾部为 `{bot_k}`"
                        f"（**{format_display_value(bot_v, mspec.unit)}**）。［任务 `{task['id']}` · Query ID {qids}］"
                    )

    if not why_lines:
        why_lines.append(
            "当前仅包含总体聚合指标或单一时间截面，尚无多维分组或跨期对照拆解。建议补充业务维度字段或延长对比窗口以开展归因拆解。"
        )

    primary_mid = intent["metrics"][0]
    primary_label = published[primary_mid][1].label
    basis_ids = [t["id"] for t in tasks if t["result"].get("evidence")][:3]
    actions.append(
        {
            "priority": "high",
            "action": f"针对已定位的核心指标（{primary_label}）峰谷区间与头部/异动分组开展明细抽样复核，优先排查是否存在集中波动、状态流转瓶颈或渠道结构迁移。",
            "owner": "业务运营与数据分析负责人",
            "cadence": "每周例行复盘",
            "monitoring": primary_mid,
            "monitoring_label": primary_label,
            "basis": basis_ids,
        }
    )
    if len(intent["metrics"]) >= 2:
        sec_mid = intent["metrics"][1]
        sec_label = published[sec_mid][1].label
        actions.append(
            {
                "priority": "medium",
                "action": f"联动监测「{primary_label}」与「{sec_label}」的同步变化，区分规模变动与单均/转化质量变动，避免单一总量指标掩盖结构恶化。",
                "owner": "经营分析岗",
                "cadence": "按周 / 按月对比",
                "monitoring": sec_mid,
                "monitoring_label": sec_label,
                "basis": basis_ids,
            }
        )
    actions.append(
        {
            "priority": "medium",
            "action": "核对数据源覆盖区间声明、空值处理规则与上游埋点/账单口径一致性，在确认外部运营变更记录后再制定因果干预实验。",
            "owner": "数据治理与业务负责人",
            "cadence": "每次快照更新时",
            "monitoring": primary_mid,
            "monitoring_label": primary_label,
            "basis": basis_ids[:1],
        }
    )

    ctx_line = (
        f"> 业务背景备注（本地保存，未外发）：{business_context}\n\n"
        if business_context
        else ""
    )
    md_lines = [
        f"# {intent['source_label']} · 商业分析与经营诊断报告",
        "",
        "- **生成模式**：本地确定性分析（`local_deterministic` · 零外部模型调用、零业务数据外发）",
        f"- **运行 ID**：`{run_id}` · **数据源**：`{intent['source']}` · **不可变快照**：`{intent['snapshot_id']}`",
        f"- **分析窗口**：`[{window.start}, {window.end})`（左闭右开，不含结束日）",
        f"- **用户问题**：{intent['question']}",
        "",
        *([ctx_line.rstrip(), ""] if ctx_line else []),
        "## 一、What happened · 业务发生了什么（已验证查询事实）",
        "",
        *(
            [f"- {line}" for line in what_happened]
            or ["- 当前窗口内无可计算的观测记录。"]
        ),
        "",
        "## 二、Why did it happen · 可能解释因素与结构拆解（相关性 vs 因果区分）",
        "",
        *(f"- {line}" for line in why_lines),
        "- **因果边界声明**：以上归因仅代表观测记录的算术构成、分组差异或时间共变（Correlation / Accounting Decomposition），**不能单独证明业务因果关系（Causation）**。",
        "- **待补充核验数据**：上游流量/漏斗曝光日志、价格或营销活动排期记录、异常订单/退单明细及完整数据覆盖确认。",
        "",
        "## 三、What should we do next · 有数据依据的行动建议（待人工审核）",
        "",
    ]
    p_map = {"high": "高优先级", "medium": "中优先级", "low": "低优先级"}
    for act in actions:
        md_lines.append(
            f"- **[{p_map[act['priority']]}]** {act['action']} "
            f"（建议负责人：{act['owner']} · 频率：{act['cadence']} · 持续监控指标：`{act['monitoring']}` / {act['monitoring_label']} · 依据任务：{', '.join(act['basis'])}）"
        )

    md_lines.extend(
        [
            "",
            "## 四、查询证据链与方法限制",
            "",
        ]
    )
    for task in tasks:
        for ev in task["result"].get("evidence", []):
            md_lines.append(
                f"- 任务 `{task['id']}`（`{task['request']['kind']}` · `{task['request']['metric']}` · 角色 `{ev['role']}`）："
                f"Query ID `{ev['query_id']}` · Snapshot `{ev['snapshot_id']}` · SQL SHA-256 `{ev['sql_sha256']}`"
            )
    if "coverage_unknown_no_record_is_not_proof_of_zero" in limitations:
        md_lines.append(
            "- **覆盖提示**：当前时间列未显式声明完整数据覆盖区间，结果仅描述已上传记录的观测值，空桶不解释为零业务量。"
        )
    if "period_outside_declared_coverage" in limitations:
        md_lines.append(
            "- **超界提示**：部分查询区间超出已声明的数据覆盖范围，超界区间已按规则保留不可计算状态。"
        )
    md_lines.append(
        "- **审核要求**：所有策略行动均为基于查询证据的辅助建议，须经业务负责人审核后执行。"
    )

    return {
        "run_id": run_id,
        "status": "completed" if what_happened else "partial",
        "report_status": "complete" if what_happened else "partial",
        "strategy_origin": "local_deterministic",
        "what_happened": what_happened,
        "why_it_happened": why_lines,
        "actions": actions,
        "query_ids": all_query_ids,
        "limitations": limitations,
        "markdown": "\n".join(md_lines) + "\n",
    }


def run_unified_workbench_analysis(
    service,
    source: str,
    question: str,
    window: WindowSpec,
    *,
    grain: str | None = None,
    comparison: str = "mom",
    mode: str = "offline",
) -> dict[str, object]:
    """Execute end-to-end NL analysis, dashboard generation, and diagnosis on a custom source."""
    store = service.studio()
    intent = parse_custom_nl_intent(
        store,
        source,
        question,
        window,
        default_grain=grain,
        default_comparison=comparison,
    )
    snapshot = store.snapshot(source, intent["snapshot_id"])
    published = metrics(store, source)
    meta = load_source_context(store, source)
    effective_window: WindowSpec = intent["window"]
    effective_grain: str = intent["grain"]
    selected_metrics: list[str] = intent["metrics"]
    run_id = uuid4().hex

    tasks: list[dict[str, object]] = []
    facts: list[dict[str, object]] = []

    def execute_op(
        kind: str, metric_id: str, *, dims: tuple[str, ...] = (), limit: int = 10
    ):
        ver, _ = published[metric_id]
        req = OperatorRequest(
            kind=kind,
            source=source,
            snapshot=snapshot.id,
            metric=metric_id,
            metric_version=ver,
            window=effective_window,
            grain=effective_grain,
            dimensions=dims,
            comparison=intent["comparison"],
            limit=limit,
        )
        res = service.operator(req)
        task_entry = {
            "id": f"task_{len(tasks) + 1}",
            "request": req.model_dump(mode="json"),
            "result": res,
        }
        tasks.append(task_entry)
        if (
            res["status"] == "ok"
            and res.get("rows")
            and all(r.get("value") is not None for r in res["rows"])
        ):
            facts.append(register_fact(run_id, task_entry, res))
        return res

    # 1. Execute overall KPI or Compare for every matched metric
    can_compare = bool(intent["can_month_compare"] and intent["wants_compare"])
    compare_ok_for_primary = False
    for idx, mid in enumerate(selected_metrics):
        if can_compare:
            comp_res = execute_op("compare", mid)
            if idx == 0 and comp_res["status"] == "ok":
                compare_ok_for_primary = True
            if comp_res["status"] != "ok":
                # Also surface current-period KPI when baseline period has no data
                execute_op("kpi", mid)
        else:
            execute_op("kpi", mid)

    # 2. Execute time trend for primary (and up to second) metric
    for mid in selected_metrics[:2]:
        execute_op("trend", mid)

    # 3. Execute dimensional breakdown / comparison / top ranking when available
    primary_id = selected_metrics[0]
    primary_spec = published[primary_id][1]
    chosen_dim = intent["dimension"]
    if chosen_dim and chosen_dim in primary_spec.dimensions:
        if compare_ok_for_primary and chosen_dim != primary_spec.time:
            execute_op("dimension_compare", primary_id, dims=(chosen_dim,))
        elif chosen_dim == primary_spec.time or intent["wants_rank"]:
            execute_op("top", primary_id, dims=(chosen_dim,), limit=10)
        else:
            execute_op("breakdown", primary_id, dims=(chosen_dim,))

    # 4. Build and render interactive BI Dashboard
    board_spec = build_workbench_dashboard_spec(
        store,
        source,
        effective_window,
        metric_ids=selected_metrics,
        grain=effective_grain,
        dimension=chosen_dim,
    )
    board_run = service.dashboard(board_spec, window=effective_window)

    # 5. Build Strategy / Diagnosis Report (honestly distinguishing model vs local deterministic)
    ai_report = None
    if mode == "deepseek":
        ai_report = service.analyst(
            AnalysisInput(
                source=source,
                snapshot=snapshot.id,
                question=intent["question"],
                window=effective_window,
                required_metrics=tuple(selected_metrics[:4]),
            ),
            mode="deepseek",
        )

    local_diagnosis = _build_local_deterministic_diagnosis(
        run_id=run_id,
        intent=intent,
        published=published,
        tasks=tasks,
        facts=facts,
        business_context=meta.get("business_context") or "",
    )

    scope_cards = []
    for mid in selected_metrics:
        ver, mspec = published[mid]
        cov = snapshot.definition.coverage.get(mspec.time)
        scope_cards.append(
            {
                "metric_id": mid,
                "label": mspec.label,
                "version": ver,
                "description": mspec.description,
                "fact": mspec.fact,
                "time_field": mspec.time,
                "unit": mspec.unit,
                "additive": mspec.additive,
                "dimensions": list(mspec.dimensions),
                "target_window": effective_window.model_dump(mode="json"),
                "declared_coverage": cov.model_dump(mode="json") if cov else None,
            }
        )

    return {
        "run_id": run_id,
        "intent": {
            k: (v.model_dump(mode="json") if isinstance(v, WindowSpec) else v)
            for k, v in intent.items()
            if k != "column_labels"
        },
        "scope_cards": scope_cards,
        "tasks": tasks,
        "facts": facts,
        "dashboard_spec": board_spec.model_dump(mode="json"),
        "dashboard_run": board_run,
        "diagnosis": local_diagnosis,
        "ai_strategy_report": ai_report,
    }


def export_report_to_workspace(
    store,
    filename: str,
    markdown_text: str,
    json_payload: dict[str, object] | None = None,
) -> dict[str, str]:
    """Persist exported Markdown (and optional JSON) into the workspace exports directory."""
    safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", filename.strip()).strip("_") or "report"
    exports_dir = Path(store.root) / "exports"
    exports_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    md_path = exports_dir / f"{safe_stem}_{stamp}.md"
    md_path.write_text(markdown_text, encoding="utf-8")
    result = {"markdown_path": str(md_path)}
    if json_payload is not None:
        json_path = exports_dir / f"{safe_stem}_{stamp}.json"
        json_path.write_text(
            json.dumps(json_payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        result["json_path"] = str(json_path)
    return result
