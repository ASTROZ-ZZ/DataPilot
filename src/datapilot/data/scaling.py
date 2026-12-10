"""Run bounded retail Parquet layout experiments from the trusted host."""

import argparse
import json
import resource
import shutil
import sys
from datetime import date
from hashlib import sha256
from pathlib import Path
from time import perf_counter

import duckdb
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from datapilot.data.retail import RetailConfig, generate_retail
from datapilot.data.schema import RETAIL_TABLES
from datapilot.engine import DuckDBEngine, import_retail
from datapilot.engine.ingest import _read_metadata, _table_files, _verified_file
from datapilot.semantic.analytics import Study, shift_month
from datapilot.semantic.evidence import run_verified
from datapilot.semantic.query import query_metric
from datapilot.semantic.registry import QueryPlan, Window, load_registry

SCALES = (100_000, 1_000_000, 10_000_000, 100_000_000)
_LAYOUTS = ("parquet", "monthly_parquet")
_START = date(2024, 1, 1)
_REFERENCE = date(2025, 5, 15)
_RANGE = Window(start=date(2025, 2, 1), end=date(2025, 5, 1))
_SCAN_WINDOW = Window(start=date(2025, 4, 1), end=date(2025, 5, 1))
_STATUS = pa.array(["paid", "refunded"])


def trusted_parquet_scan(directory: Path, layout: str, window: Window) -> dict:
    """Project a fixed aggregate over manifest-listed files outside the Agent engine."""
    if directory.is_symlink() or not directory.is_dir() or layout not in _LAYOUTS:
        raise ValueError("Select a registered Parquet layout directory.")
    _, manifest = _read_metadata(directory, "demo_retail", True)
    if manifest["file_format"] != layout:
        raise ValueError("Manifest does not match the selected storage layout.")
    files = _table_files("orders", layout, manifest["tables"]["orders"])
    totals = {
        "files_available": len(files),
        "files_read": 0,
        "selected_file_bytes": 0,
        "row_groups_available_in_selected_files": 0,
        "row_groups_read": 0,
        "decoded_rows": 0,
        "effective_orders": 0,
        "net_revenue_cents": 0,
        "columns_projected": 4,
        "file_hash_seconds": 0.0,
    }
    start = perf_counter()
    for filename, month, entry in files:
        if month:
            first = date.fromisoformat(f"{month}-01")
            if first >= window.end or shift_month(first, 1) <= window.start:
                continue
        verifying = perf_counter()
        with _verified_file(directory, filename, entry) as (stream, _):
            totals["file_hash_seconds"] += perf_counter() - verifying
            reader = pq.ParquetFile(stream)
            schema = RETAIL_TABLES["orders"].schema
            if not reader.schema_arrow.equals(schema):
                raise ValueError("Wrong order schema in Parquet scan.")
            group_count = reader.num_row_groups
            totals["files_read"] += 1
            totals["selected_file_bytes"] += entry["bytes"]
            totals["row_groups_available_in_selected_files"] += group_count
            groups = []
            for i in range(group_count):
                stats = (
                    reader.metadata.row_group(i)
                    .column(schema.get_field_index("order_date"))
                    .statistics
                )
                if (
                    stats is None
                    or not stats.has_min_max
                    or (stats.max >= window.start and stats.min < window.end)
                ):
                    groups.append(i)
            totals["row_groups_read"] += len(groups)
            columns = [
                "order_date",
                "status",
                "paid_amount_cents",
                "refund_amount_cents",
            ]
            for batch in reader.iter_batches(
                columns=columns, row_groups=groups, batch_size=4096, use_threads=False
            ):
                totals["decoded_rows"] += batch.num_rows
                dates, statuses, paid, refunded = batch.columns
                mask = pc.and_(
                    pc.and_(
                        pc.greater_equal(dates, window.start),
                        pc.less(dates, window.end),
                    ),
                    pc.is_in(statuses, value_set=_STATUS),
                )
                net = pc.filter(pc.subtract(paid, refunded), mask)
                totals["effective_orders"] += len(net)
                totals["net_revenue_cents"] += pc.sum(net).as_py() or 0
    totals["elapsed_seconds"] = perf_counter() - start
    if not totals["effective_orders"]:
        totals["net_revenue_cents"] = None
    return totals


def _run_queries(engine: DuckDBEngine, coverage: Window) -> dict:
    registry = load_registry().model_copy(
        update={"source_id": "demo_retail", "coverage": coverage}
    )
    plans = {
        "full_kpi": QueryPlan(metric="net_revenue", window=coverage, as_of=_REFERENCE),
        "april_kpi": QueryPlan(
            metric="net_revenue", window=_SCAN_WINDOW, as_of=_REFERENCE
        ),
        "april_orders": QueryPlan(
            metric="paid_orders", window=_SCAN_WINDOW, as_of=_REFERENCE
        ),
        "distinct_users": QueryPlan(
            metric="paying_customers", window=_RANGE, as_of=_REFERENCE
        ),
        "region_join": QueryPlan(
            metric="net_revenue", window=_RANGE, as_of=_REFERENCE, dimension="region"
        ),
    }
    outputs = {}
    for name, plan in plans.items():
        start = perf_counter()
        result = query_metric(engine, registry, plan)
        outputs[name] = {
            "points": [(p.keys, p.numerator, p.denominator) for p in result.points],
            "wall_seconds": perf_counter() - start,
            "engine_elapsed_ms": result.raw.evidence.elapsed_ms,
            "query_ids": [result.raw.evidence.query_id],
        }
    for comparison in ("mom", "yoy"):
        plan = QueryPlan(metric="net_revenue", window=_RANGE, as_of=_REFERENCE)
        start = perf_counter()
        report = run_verified(
            engine, registry, Study(plan=plan, breakdown="channel", compare=comparison)
        )
        outputs[comparison] = {
            "points": [
                (
                    claim.key,
                    str(claim.value) if claim.value is not None else None,
                    claim.unit,
                )
                for claim in report.claims
            ],
            "wall_seconds": perf_counter() - start,
            "engine_elapsed_ms": sum(
                result.raw.evidence.elapsed_ms
                for _, result in report.analysis.components
            ),
            "query_ids": [
                result.raw.evidence.query_id for _, result in report.analysis.components
            ],
        }
    return outputs


def experiment(root: Path, orders: int, seed: int) -> dict:
    root.mkdir(parents=True, exist_ok=False)
    config = RetailConfig(
        seed=seed,
        order_count=orders,
        customer_count=max(24, orders // 10),
        start_date=_START,
        end_date=_REFERENCE,
        analysis_reference_date=_REFERENCE,
    )
    coverage = Window(start=config.start_date, end=config.end_date)
    runs = {}
    for layout in _LAYOUTS:
        source = root / layout
        start = perf_counter()
        manifest = generate_retail(config, source, file_format=layout)
        generation_elapsed = perf_counter() - start
        table_rows = {
            table: value["row_count"] for table, value in manifest["tables"].items()
        }
        db = root / f"{layout}.duckdb"
        start = perf_counter()
        registered = import_retail(source, db, kind=layout)
        ingest_elapsed = perf_counter() - start
        storage_scan = trusted_parquet_scan(source, layout, _SCAN_WINDOW)
        with DuckDBEngine([registered]) as engine:
            governed = _run_queries(engine, coverage)
        if governed["april_kpi"]["points"][0][1] != storage_scan[
            "net_revenue_cents"
        ] or (
            governed["april_orders"]["points"][0][1] != storage_scan["effective_orders"]
        ):
            raise RuntimeError(
                "Independent April Parquet aggregate differs from governed SQL."
            )
        runs[layout] = {
            "row_counts": table_rows,
            "generation_seconds": generation_elapsed,
            "ingestion_seconds": ingest_elapsed,
            "parquet_bytes": sum(
                file.stat().st_size for file in source.glob("*.parquet")
            ),
            "database_bytes": db.stat().st_size,
            "storage_manifest_sha256": sha256(
                (source / "manifest.json").read_bytes()
            ).hexdigest(),
            "engine_snapshot_id": registered.schema.snapshot_id,
            "trusted_parquet_scan": storage_scan,
            "materialized_governed": governed,
        }
    plain, monthly = (runs[layout] for layout in _LAYOUTS)
    if plain["row_counts"] != monthly["row_counts"]:
        raise RuntimeError("Layout row counts differ.")
    left, right = (run["materialized_governed"] for run in (plain, monthly))
    for name in left:
        if left[name]["points"] != right[name]["points"]:
            raise RuntimeError(f"Layout result mismatch: {name}")
    summary = {
        "seed": seed,
        "orders": orders,
        "coverage": [str(coverage.start), str(coverage.end)],
        "duckdb": duckdb.__version__,
        "pyarrow": pa.__version__,
        "compression": "snappy",
        "layout_results_equal": True,
        "duckdb_ingest_memory_mib": 256,
        "governed_worker_memory_mib": 256,
        "governed_worker_threads": 2,
        "parent_peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        * (1 if sys.platform == "darwin" else 1024),
        "layouts": runs,
    }
    (root / "measurements.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n"
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--orders", type=int, choices=SCALES, default=SCALES[0])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    parent = args.output.parent
    parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(parent).free < 8 * 1024**3 + args.orders * 300:
        parser.error("Insufficient free disk for this scale and the safety reserve.")
    result = experiment(args.output, args.orders, args.seed)
    print(
        json.dumps(
            {
                "orders": result["orders"],
                "seed": result["seed"],
                "parent_peak_rss_bytes": result["parent_peak_rss_bytes"],
                "measurements": str(args.output / "measurements.json"),
            }
        )
    )


if __name__ == "__main__":
    main()
