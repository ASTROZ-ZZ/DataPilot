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
