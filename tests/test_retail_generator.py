import json
from collections import Counter
from dataclasses import replace
from datetime import date
from hashlib import file_digest

import pyarrow as pa
import pyarrow.csv as arrow_csv
import pyarrow.parquet as pq
import pytest

from datapilot.data.retail import RetailConfig, generate_retail

COLUMN_NAMES = {
    "channels": ["channel_id", "name"],
    "customers": ["customer_id", "signup_date", "region"],
    "products": ["product_id", "name", "category"],
    "orders": [
        "order_id",
        "customer_id",
        "channel_id",
        "order_date",
        "status",
        "paid_amount_cents",
        "refund_amount_cents",
    ],
    "order_items": [
        "order_id",
        "line_id",
        "product_id",
        "quantity",
        "unit_price_cents",
    ],
}


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    root = tmp_path_factory.mktemp("retail")
    config = RetailConfig(
        seed=42,
        order_count=1050,
        customer_count=8,
        start_date=date(2025, 2, 1),
        end_date=date(2025, 5, 15),
        analysis_reference_date=date(2025, 5, 15),
    )
    first, second = root / "first", root / "second"
    generate_retail(config, first)
    generate_retail(config, second)
    return config, first, second


def test_repeatable_records_and_file_checksums(generated):
    config, first, second = generated
    manifest = json.loads((first / "manifest.json").read_text(encoding="utf-8"))
    assert (first / "manifest.json").read_bytes() == (
        second / "manifest.json"
    ).read_bytes()
    assert manifest["source_id"] == "demo_retail"
    assert manifest["synthetic"] is True
    assert manifest["config"]["seed"] == config.seed
    assert manifest["complete_month_end_exclusive"] == "2025-05-01"
    for table in manifest["tables"].values():
        for entry in table["files"].values():
            first_file = first / entry["path"]
            second_file = second / entry["path"]
            assert first_file.stat().st_size == entry["bytes"]
            with first_file.open("rb") as a, second_file.open("rb") as b:
                assert file_digest(a, "sha256").hexdigest() == entry["sha256"]
                assert file_digest(b, "sha256").hexdigest() == entry["sha256"]

    changed = first.parent / "different-seed"
    generate_retail(replace(config, seed=43), changed)
    assert not pq.read_table(first / "orders.parquet").equals(
        pq.read_table(changed / "orders.parquet")
    )


def test_table_types_counts_and_csv_parquet_equivalence(generated):
    config, first, _ = generated
    manifest = json.loads((first / "manifest.json").read_text(encoding="utf-8"))
    assert set(manifest["tables"]) == set(COLUMN_NAMES)
    for name, fields in COLUMN_NAMES.items():
        parquet = pq.read_table(first / f"{name}.parquet")
        assert parquet.column_names == fields
        for field in parquet.schema:
            if field.name.endswith("_date"):
                expected_type = pa.date32()
            elif field.name in {"name", "region", "status", "category"}:
                expected_type = pa.string()
            else:
                expected_type = pa.int64()
            assert field.type == expected_type and not field.nullable
            assert parquet[field.name].null_count == 0
        spec = manifest["tables"][name]
        assert parquet.num_rows == spec["row_count"]
        assert [field["name"] for field in spec["fields"]] == fields
        assert [field["type"] for field in spec["fields"]] == [
            str(field.type) for field in parquet.schema
        ]
        if name == "orders":
            assert parquet.num_rows == config.order_count
        if name == "customers":
            assert parquet.num_rows == config.customer_count
        csv = arrow_csv.read_csv(
            first / f"{name}.csv",
            convert_options=arrow_csv.ConvertOptions(column_types=parquet.schema),
        )
        assert csv.cast(parquet.schema).equals(parquet)


def test_generated_relationships_dates_and_money(generated):
    config, first, _ = generated
    tables = {
        name: pq.read_table(first / f"{name}.parquet").to_pylist()
        for name in COLUMN_NAMES
    }
    keys = {
        "channels": ("channel_id",),
        "customers": ("customer_id",),
        "products": ("product_id",),
        "orders": ("order_id",),
        "order_items": ("order_id", "line_id"),
    }
    for name, columns in keys.items():
        rows = tables[name]
        values = {tuple(row[column] for column in columns) for row in rows}
        assert len(values) == len(rows)
        assert all(all(part is not None for part in key) for key in values)
    orders = {row["order_id"]: row for row in tables["orders"]}
    customers = {row["customer_id"]: row for row in tables["customers"]}
    products = {row["product_id"] for row in tables["products"]}
    channels = {row["channel_id"] for row in tables["channels"]}
    line_counts = Counter()
    line_totals = Counter()
    for line in tables["order_items"]:
        order_id = line["order_id"]
        assert order_id in orders and line["product_id"] in products
        assert line["quantity"] > 0 and line["unit_price_cents"] > 0
        line_counts[order_id] += 1
        line_totals[order_id] += line["quantity"] * line["unit_price_cents"]
    assert set(row["status"] for row in orders.values()) == {
        "paid",
        "refunded",
        "pending",
        "cancelled",
    }
    assert any(
        row["paid_amount_cents"] > 0
        and row["paid_amount_cents"] == row["refund_amount_cents"]
        for row in orders.values()
    )
    assert any(
        0 < row["refund_amount_cents"] < row["paid_amount_cents"]
        for row in orders.values()
    )
    for order_id, row in orders.items():
        assert row["channel_id"] in channels
        assert config.start_date <= row["order_date"] < config.end_date
        assert customers[row["customer_id"]]["signup_date"] <= row["order_date"]
        assert 1 <= line_counts[order_id] <= 3
        paid, refunded = row["paid_amount_cents"], row["refund_amount_cents"]
        assert 0 <= refunded <= paid
        if row["status"] == "refunded":
            assert paid == line_totals[order_id] and refunded > 0
        elif row["status"] == "paid":
            assert paid == line_totals[order_id] and refunded == 0
        else:
            assert paid == refunded == 0
    manifest = json.loads((first / "manifest.json").read_text(encoding="utf-8"))
    dates = [row["order_date"] for row in orders.values()]
    assert manifest["tables"]["orders"]["date_sample"] == {
        "min": min(dates).isoformat(),
        "max": max(dates).isoformat(),
    }


@pytest.mark.parametrize("file_format", ["csv", "parquet"])
def test_empty_orders_and_single_format(tmp_path, file_format):
    destination = tmp_path / "empty"
    generate_retail(RetailConfig(order_count=0), destination, file_format=file_format)
    manifest = json.loads((destination / "manifest.json").read_text(encoding="utf-8"))
    for name in ("orders", "order_items"):
        table = manifest["tables"][name]
        assert table["row_count"] == 0
        assert set(table["files"]) == {file_format}
        assert (destination / f"{name}.{file_format}").is_file()
    if file_format == "csv":
        assert (destination / "orders.csv").read_text(encoding="utf-8").count("\n") == 1
    else:
        assert pq.read_table(destination / "orders.parquet").num_rows == 0
    assert manifest["tables"]["orders"]["date_sample"] is None


def test_invalid_config_and_existing_destination(tmp_path):
    with pytest.raises(ValueError, match="customer_count"):
        RetailConfig(customer_count=0)
    with pytest.raises(ValueError, match="date range"):
        RetailConfig(end_date=date(2025, 1, 1))
    with pytest.raises(ValueError, match="analysis_reference_date"):
        RetailConfig(analysis_reference_date=date(2025, 4, 30))
    sentinel = tmp_path / "user-file.txt"
    sentinel.write_text("keep", encoding="utf-8")
    with pytest.raises(FileExistsError):
        generate_retail(RetailConfig(order_count=1), tmp_path)
    assert sentinel.read_text(encoding="utf-8") == "keep"
