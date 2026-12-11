"""Local Streamlit pages sharing the workspace service."""

import json

import streamlit as st

from datapilot.studio.metrics import metrics, save_metric
from datapilot.studio.specs import MetricSpec, SourceSpec


def json_editor(label, value, key):
    return st.text_area(
        label, json.dumps(value, ensure_ascii=False, indent=2), key=key, height=300
    )


def show_error(error):
    if hasattr(error, "code"):
        st.error(f"{error.code} · {error}")
    else:
        st.error("配置未通过验证。请检查字段、值和格式。")


def data_studio(store):
    st.header("Data Studio")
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
                        | {"allowed": False}
                        for col in info["columns"]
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
        if st.button("发布新快照"):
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
    st.header("Metric Studio")
    sources = store.sources()
    if not sources:
        st.info("先在 Data Studio 发布一个数据源。")
        return
    source = st.selectbox("指标数据源", list(sources), format_func=sources.__getitem__)
    snapshot = store.snapshot(source)
    published = metrics(store, source)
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
        col for col in fact.columns if col.allowed and col.type in {"date", "timestamp"}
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
            table.name: {col.name: col.label for col in table.columns if col.allowed}
            for table in snapshot.definition.tables
        },
        expanded=False,
    )
    raw = json_editor(
        "指标定义",
        value.model_dump(mode="json") if value else seed,
        f"metric-config-{source}-{chosen}-{version}",
    )
    if st.button("确认并发布指标"):
        try:
            result = save_metric(
                store, source, MetricSpec.model_validate_json(raw), version
            )
            st.success(f"指标版本 {result} 已发布。")
        except (ValueError, OSError) as exc:
            show_error(exc)


def operator_studio(service):
    from datetime import date, timedelta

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
            st.dataframe(result["rows"])
            with st.expander("查询证据"):
                st.json(result["evidence"])
        except (ValueError, OSError) as exc:
            show_error(exc)


def show_board(run):
    from fractions import Fraction

    import plotly.graph_objects as go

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
            st.subheader(component["title"])
            data = component["data"]
            rows, kind = data["rows"], component["chart"]
            if not rows:
                st.info(f"状态 {data['status']}")
                continue
            numbers = [
                float(Fraction(row["value"])) if row.get("value") is not None else None
                for row in rows
            ]
            keys = [" / ".join(str(item) for item in row["key"]) for row in rows]
            if kind == "kpi":
                st.metric(component["title"], rows[0]["value"] or "不可计算")
            elif kind == "line":
                st.plotly_chart(
                    go.Figure(go.Scatter(x=keys, y=numbers, mode="lines+markers")),
                    width="stretch",
                )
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
                st.dataframe(rows)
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
                            x=[p[0] for p in pairs], y=[p[1] for p in pairs], name=layer
                        )
                    figure.update_layout(barmode="stack")
                else:
                    figure = go.Figure(go.Bar(x=keys, y=numbers))
                st.plotly_chart(figure, width="stretch")
            else:
                st.dataframe(rows)
            with st.expander("证据与范围"):
                st.write(data["window"])
                st.json(data["evidence"])
    st.download_button(
        "下载看板分析报告",
        json.dumps(run, ensure_ascii=False, indent=2),
        "dashboard-report.json",
        "application/json",
    )


def dashboard_studio(service):
    from datetime import date
    from uuid import uuid4

    from datapilot.studio.dashboard import (
        DashboardSpec,
        dashboard_versions,
        load_dashboard,
        save_dashboard,
    )
    from datapilot.studio.specs import Filter, WindowSpec

    st.header("Dashboard Studio")
    store = service.studio()
    sources = store.sources()
    if not sources:
        st.info("先在 Data Studio 发布数据。")
        return
    source = st.selectbox("看板来源", list(sources), format_func=sources.__getitem__)
    snapshot = store.snapshot(source)
    available = metrics(store, source)
    versions = dashboard_versions(store)
    saved = st.selectbox("恢复已有看板", ["新看板", *versions])
    mode = f"board-{source}-{saved}"
    state = st.session_state
    if st.button("加载看板", disabled=saved == "新看板"):
        try:
            version, spec = load_dashboard(store, saved)
            if spec.source != source:
                raise ValueError
            state[mode] = (version, spec.model_dump(mode="json"))
        except (ValueError, OSError) as exc:
            show_error(exc)
    if mode not in state:
        state[mode] = (
            0,
            {
                "id": "board_" + uuid4().hex[:8],
                "title": "业务看板",
                "source": source,
                "snapshot": snapshot.id,
                "components": [],
                "window": {"start": "2025-02-01", "end": "2025-03-01"},
            },
        )
    version, draft = state[mode]
    if draft["snapshot"] != snapshot.id:
        st.warning("此看板固定到其他快照。恢复来源版本或创建新看板。")
    st.caption(f"快照 {draft['snapshot']} · 保存版本 {version}")
    selected = st.selectbox("添加组件的指标", list(available) or [None])
    kind = st.selectbox(
        "组件分析",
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
    chart = st.selectbox(
        "图表",
        [default_charts[kind], "table"]
        if kind not in {"trend", "breakdown"}
        else [default_charts[kind], "table", "stack"],
    )
    width = st.selectbox("列宽", [12, 6, 4, 8])
    dims = st.multiselect(
        "业务维度",
        available[selected][1].dimensions if selected else (),
        max_selections=2,
    )
    grain = st.selectbox("时间粒度", ["month", "week", "day"])
    if st.button("添加组件", disabled=not selected or len(draft["components"]) >= 8):
        draft["components"].append(
            {
                "id": "view_" + uuid4().hex[:8],
                "title": available[selected][1].label,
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
            "编辑组件顺序", [item["id"] for item in draft["components"]]
        )
        position = next(
            i for i, item in enumerate(draft["components"]) if item["id"] == component
        )
        actions = st.columns(2)
        if actions[0].button("上移组件", disabled=position == 0):
            draft["components"][position - 1], draft["components"][position] = (
                draft["components"][position],
                draft["components"][position - 1],
            )
        if actions[1].button("删除组件"):
            draft["components"].pop(position)
    fingerprint = json.dumps(draft, ensure_ascii=False, sort_keys=True)
    from hashlib import sha256

    raw = json_editor(
        "DashboardSpec（可编辑图表、事件映射和联动规则）",
        draft,
        mode + sha256(fingerprint.encode()).hexdigest()[:10],
    )
    start = st.date_input("全局开始日", date.fromisoformat(draft["window"]["start"]))
    end = st.date_input(
        "全局结束日（不含）", date.fromisoformat(draft["window"]["end"])
    )
    global_filter = st.text_input("全局维度过滤（可选，字段=值）")
    linked_origin = st.text_input("联动来源组件 ID（可选）")
    linked_filter = st.text_input("选择值／下钻（可选，字段=值）")
    if st.button("保存看板"):
        try:
            spec = DashboardSpec.model_validate_json(raw)
            version = save_dashboard(store, spec, version)
            state[mode] = (version, spec.model_dump(mode="json"))
            st.success(f"已保存 {spec.id} v{version}")
        except (ValueError, OSError) as exc:
            show_error(exc)
    if st.button("重新计算看板"):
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
