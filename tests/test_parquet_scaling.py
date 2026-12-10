import json
from datetime import date
from pathlib import Path

import duckdb
import pyarrow.parquet as pq
import pytest

from datapilot.data.retail import RetailConfig, generate_retail
from datapilot.data.scaling import experiment, trusted_parquet_scan
from datapilot.engine import import_retail
from datapilot.engine._worker import open_restricted
from datapilot.engine.models import EngineError
from datapilot.semantic.registry import Window


def test_monthly_manifest_repeatable_and_partition_pruning(tmp_path):
    config = RetailConfig(order_count=2400)
    plain = tmp_path / "plain"
    partitioned = tmp_path / "monthly"
    duplicate = tmp_path / "duplicate"
    generate_retail(config, plain, file_format="parquet")
    first = generate_retail(config, partitioned, file_format="monthly_parquet")
    second = generate_retail(config, duplicate, file_format="monthly_parquet")
    assert first == second
    parts = first["tables"]["orders"]["partitions"]
    assert sum(part["row_count"] for part in parts.values()) == config.order_count
    for month, part in parts.items():
        values = pq.ParquetFile(partitioned / part["path"]).iter_batches(
            columns=["order_date"]
        )
        assert all(
            value.as_py().isoformat()[:7] == month
            for batch in values
            for value in batch.column(0)
        )
    window = Window(start=date(2025, 4, 1), end=date(2025, 5, 1))
    plain_scan = trusted_parquet_scan(plain, "parquet", window)
    part_scan = trusted_parquet_scan(partitioned, "monthly_parquet", window)
    assert plain_scan["net_revenue_cents"] == part_scan["net_revenue_cents"]
    assert plain_scan["effective_orders"] == part_scan["effective_orders"]
    assert part_scan["files_read"] < part_scan["files_available"]
    assert part_scan["decoded_rows"] < plain_scan["decoded_rows"]


@pytest.mark.parametrize("tampering", ["outside", "checksum", "wrong_month", "symlink"])
def test_monthly_import_refuses_unsafe_or_inconsistent_parts(tmp_path, tampering):
    source = tmp_path / "monthly"
    data = generate_retail(RetailConfig(), source, file_format="monthly_parquet")
    parts = data["tables"]["orders"]["partitions"]
    label, info = next(iter(parts.items()))
    if tampering == "outside":
        info["path"] = "../outside.parquet"
    elif tampering == "checksum":
        (source / info["path"]).write_bytes(b"invalid")
    elif tampering == "symlink":
        original = source / info["path"]
        original.rename(tmp_path / "outside.parquet")
        original.symlink_to(tmp_path / "outside.parquet")
    else:
        name = "orders-2023-01.parquet"
        (source / info["path"]).rename(source / name)
        info["path"] = name
        parts["2023-01"] = parts.pop(label)
    (source / "manifest.json").write_text(json.dumps(data))
    output = tmp_path / "rejected.duckdb"
    with pytest.raises(EngineError):
        import_retail(source, output, kind="monthly_parquet")
    assert not output.exists()


def test_failed_monthly_publish_leaves_no_partial_destination(tmp_path, monkeypatch):
    original = Path.rename

    def failing_rename(original_path, destination):
        if original_path.name == "manifest.json":
            raise OSError("simulated publishing interruption")
        return original(original_path, destination)

    monkeypatch.setattr(Path, "rename", failing_rename)
    output = tmp_path / "monthly"
    with pytest.raises(OSError, match="interruption"):
        generate_retail(RetailConfig(), output, file_format="monthly_parquet")
    assert not output.exists()
    assert list(tmp_path.iterdir()) == []


def test_small_layout_experiment_preserves_business_queries_and_readonly_boundary(
    tmp_path,
):
    path = tmp_path / "check"
    results = experiment(path, 240, 42)
    assert results["layout_results_equal"]
    run = results["layouts"]["monthly_parquet"]
    assert run["row_counts"]["orders"] == 240
    assert run["materialized_governed"]["mom"]["query_ids"]
    assert run["materialized_governed"]["yoy"]["query_ids"]
    assert run["materialized_governed"]["region_join"]["query_ids"]
    with open_restricted(str(path / "monthly_parquet.duckdb"), 256, 2) as connection:
        assert connection.execute("SELECT COUNT(*) FROM orders").fetchone() == (240,)
        with pytest.raises(duckdb.PermissionException):
            connection.execute(
                "SELECT * FROM read_parquet(?)",
                [str(path / "parquet" / "orders.parquet")],
            )
