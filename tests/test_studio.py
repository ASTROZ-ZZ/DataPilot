from datetime import date
from io import BytesIO

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from datapilot.engine import DuckDBEngine
from datapilot.studio.metrics import (
    Compiler,
    evaluate_value,
    read_metric,
    save_metric,
    verified_query,
)
from datapilot.studio.specs import MetricSpec, SourceSpec, StudioError, WindowSpec
from datapilot.studio.store import StudioStore


def table(store, name, text, columns, key):
    names = text.splitlines()[0].split(",")
    return {
        "name": name,
        "file_id": store.add(BytesIO(text.encode()), "csv"),
        "grain": "test business record",
        "primary_key": key,
        "columns": [
            {"name": item, "label": label, "type": kind, "allowed": item != "secret"}
            for (item, kind), label in zip(columns, names, strict=True)
        ],
    }


def source(store, amount="4.25", dimension="web"):
    sales = table(
        store,
        "sales",
        f"Id,When,Group,Amount,Private\n1,2025-02-01,1,{amount},token\n2,2025-02-03,1,2.75,private\n",
        [
            ("id", "integer"),
            ("day", "date"),
            ("group_id", "integer"),
            ("amount", "decimal"),
            ("secret", "text"),
        ],
        ("id",),
    )
    groups = table(
        store,
        "groups",
        f"Id,Label\n1,{dimension}\n",
        [("id", "integer"), ("label", "text")],
        ("id",),
    )
    return SourceSpec.model_validate(
        {
            "source_id": "custom_sales",
            "label": "Sales",
            "tables": [sales, groups],
            "relations": [
                {"child": "sales", "field": "group_id", "parent": "groups", "key": "id"}
            ],
        }
    )


def test_immutable_snapshot_and_exact_custom_metric(tmp_path):
    store = StudioStore(tmp_path)
    first = store.publish(source(store))
    metric = MetricSpec.model_validate(
        {
            "id": "avg_sales",
            "label": "Average",
            "description": "Exact net per row",
            "fact": "sales",
            "time": "sales.day",
            "value": {"op": "avg", "field": "sales.amount"},
            "dimensions": ["groups.label"],
            "unit": "USD",
        }
    )
    assert save_metric(store, "custom_sales", metric) == 1
    version, actual = read_metric(store, "custom_sales", "avg_sales")
    assert version == 1 and actual == metric
    window = WindowSpec(start=date(2025, 2, 1), end=date(2025, 3, 1))
    compiler = Compiler(first, "sales")
    sql = compiler.metric(metric, window, ("groups.label",))
    with DuckDBEngine([first.registered]) as engine:
        rows, evidence = verified_query(engine, first, sql)
    [(group, *parts)] = rows
    assert group == "web" and evaluate_value(metric, parts) == 7 / 2
    assert evidence["snapshot_id"] == first.id and evidence["query_id"]
    with pytest.raises(StudioError, match="unauthorized"):
        compiler.field("sales.secret")
    second = store.publish(source(store, amount="9"), 1)
    assert second.id != first.id and second.revision == 2
    assert store.restore("custom_sales", first.id, 2).id == first.id


def test_cannot_publish_orphan_or_duplicate(tmp_path):
    store = StudioStore(tmp_path)
    spec = source(store)
    replacement = table(
        store,
        "groups",
        "Id,Label\n99,bad\n",
        [("id", "integer"), ("label", "text")],
        ("id",),
    )
    spec = SourceSpec.model_validate(
        spec.model_dump() | {"tables": [spec.tables[0], replacement]}
    )
    with pytest.raises(StudioError, match="unmatched"):
        store.publish(spec)
    assert store.sources() == {}
    invalid = store.add(BytesIO(b"X,x\n1,2\n"), "csv")
    with pytest.raises(StudioError, match="unique"):
        store.inspect(invalid)
    with pytest.raises(StudioError, match="Unknown"):
        store.inspect("../../etc/passwd")


def test_parquet_and_xlsx_profiles(tmp_path):
    from openpyxl import Workbook

    store = StudioStore(tmp_path)
    parquet = BytesIO()
    pq.write_table(pa.table({"Name": ["one", "two"], "Count": [7, 8]}), parquet)
    parquet.seek(0)
    draft = store.add(parquet, "parquet")
    assert [item["type"] for item in store.inspect(draft)["columns"]] == [
        "text",
        "integer",
    ]
    workbook = Workbook()
    workbook.active.append(["Name", "Count"])
    workbook.active.append(["one", 7])
    xlsx = BytesIO()
    workbook.save(xlsx)
    xlsx.seek(0)
    assert store.inspect(store.add(xlsx, "xlsx"))["preview"] == [["one", "7"]]
    workbook.active.append(["two", "=7+1"])
    xlsx = BytesIO()
    workbook.save(xlsx)
    xlsx.seek(0)
    with pytest.raises(StudioError, match="Formula"):
        store.inspect(store.add(xlsx, "xlsx"))


def test_ratio_and_update_do_not_reenable_revoked_fields(tmp_path):
    store = StudioStore(tmp_path)
    first = store.publish(source(store))
    metric = MetricSpec.model_validate(
        {
            "id": "group_share",
            "label": "Group share",
            "description": "Distinct share with filter",
            "fact": "sales",
            "time": "sales.day",
            "value": {
                "op": "count_distinct",
                "field": "sales.id",
                "filters": [{"field": "groups.label", "value": "not web"}],
            },
            "other": {"op": "count_distinct", "field": "sales.id"},
            "combine": "ratio",
            "unit": "%",
            "scale": 100,
            "dimensions": ["groups.label"],
        }
    )
    assert save_metric(store, "custom_sales", metric) == 1
    work = source(store).model_dump()
    for column in work["tables"][1]["columns"]:
        if column["name"] == "label":
            column["allowed"] = False
    second = store.publish(SourceSpec.model_validate(work), 1)
    assert second.revision == 2
    with pytest.raises(StudioError, match="revoked"):
        store.restore("custom_sales", first.id, 2)
    with pytest.raises(StudioError, match="unauthorized"):
        Compiler(second, "sales").validate_metric(metric)
