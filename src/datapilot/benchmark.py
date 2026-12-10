"""Repeat fixed analytical workloads on governed local engines and host Parquet."""

import argparse
import hashlib
import json
import platform
from contextlib import ExitStack
from datetime import date
from itertools import groupby
from math import ceil
from pathlib import Path
from time import perf_counter

import duckdb

from datapilot.application import run_study
from datapilot.data.scaling import trusted_parquet_scan
from datapilot.engine._worker import open_restricted
from datapilot.engine.catalog import RegisteredSource, allowed_schema, database_stamp
from datapilot.engine.clickhouse import ClickHouseEngine, ClickHouseSource
from datapilot.engine.clickhouse_http import local_connections
from datapilot.engine.clickhouse_ingest import publish_clickhouse
from datapilot.engine.duckdb_engine import DuckDBEngine
from datapilot.engine.ingest import _read_metadata, _table_files, _verified_file
from datapilot.engine.models import QueryStatus
from datapilot.semantic.analytics import Study
from datapilot.semantic.evidence import run_verified
from datapilot.semantic.query import compile_query, metric_result
from datapilot.semantic.registry import QueryPlan, Window, load_registry


def _window(dates):
    return Window(start=date.fromisoformat(dates[0]), end=date.fromisoformat(dates[1]))


def verify_reused_snapshot(directory, baseline):
    """Rebind the same previously materialized P3-01 database and verify its manifest."""
    layout = baseline["layouts"]["parquet"]
    raw, manifest = _read_metadata(directory / "parquet", "demo_retail", True)
    if hashlib.sha256(raw).hexdigest() != layout["storage_manifest_sha256"]:
        raise ValueError("Manifest differs from the accepted P3-01 snapshot.")
    snapshot = hashlib.sha256(raw + b"parquet")
    for name, table in manifest["tables"].items():
        for filename, _, entry in _table_files(name, "parquet", table):
            with _verified_file(directory / "parquet", filename, entry) as (_, digest):
                snapshot.update(bytes.fromhex(digest))
    if snapshot.hexdigest() != layout["engine_snapshot_id"]:
        raise ValueError("Verified files differ from the registered snapshot.")
    schema = allowed_schema("demo_retail", snapshot.hexdigest(), None)
    database = directory / "parquet.duckdb"
    stamp = database_stamp(database)
    if stamp[2] != layout["database_bytes"]:
        raise ValueError("DuckDB file differs in size from the materialized snapshot.")
    with open_restricted(str(database), 256, 2) as connection:
        for table in schema.tables:
            actual = connection.execute(f'DESCRIBE "{table.name}"').fetchall()
            count = connection.execute(
                f'SELECT count(*) FROM "{table.name}"'
            ).fetchone()[0]
            fields = [(col.name, col.type) for col in table.columns]
            if (
                fields != [column[:2] for column in actual]
                or count != layout["row_counts"][table.name]
            ):
                raise ValueError(
                    "Existing DuckDB schema or table count differs from the manifest."
                )
    return RegisteredSource(schema, database, stamp)


def publish_or_reuse(source, control, output, scale, row_counts):
    path = output / f"{scale}-binding.json"
    if path.exists():
        data = json.loads(path.read_text())
        if data["snapshot_id"] != source.schema.snapshot_id:
            raise ValueError("The benchmark binding belongs to another snapshot.")
        published = ClickHouseSource(source.schema, data["database"])
        ingestion_ms = data["ingestion_ms"]
    else:
        start = perf_counter()
        published = publish_clickhouse(source, control)
        ingestion_ms = (perf_counter() - start) * 1000
        path.write_text(
            json.dumps(
                {
                    "database": published.database,
                    "snapshot_id": source.schema.snapshot_id,
                    "ingestion_ms": ingestion_ms,
                }
            )
        )
    for name, count in row_counts.items():
        actual = control.send(
            f'SELECT count() FROM {published.database}."{name}" FORMAT TSV'
        )
        if int(actual) != count:
            raise ValueError(
                "ClickHouse snapshot table count differs from the manifest."
            )
    stats = control.send(
        f"SELECT sum(bytes_on_disk) FROM system.parts WHERE active AND database='{published.database}' FORMAT TSV"
    )
    return published, {"ingestion_ms": ingestion_ms, "active_part_bytes": int(stats)}


def _native(components):
    stats = [raw.evidence.engine_statistics or {} for raw in components]
    return {
        "engine_latency_ms": sum(item["elapsed"] for item in stats) * 1000
        if all("elapsed" in item for item in stats)
        else None,
        "engine_peak_worker_rss_bytes": max(
            (item.get("peak_worker_rss_bytes", 0) for item in stats), default=0
        )
        or None,
        "engine_rows_read": sum(item["rows_read"] for item in stats)
        if all("rows_read" in item for item in stats)
        else None,
        "engine_bytes_read": sum(item["bytes_read"] for item in stats)
        if all("bytes_read" in item for item in stats)
        else None,
        "query_ids": [raw.evidence.query_id for raw in components],
        "query_ms": sum(raw.evidence.elapsed_ms for raw in components),
    }


def _observe(engine, registry, plan, spec, mode):
    compare = spec.get("compare")
    start = perf_counter()
    if compare:
        study = Study(plan=plan, breakdown=spec.get("breakdown"), compare=compare)
        state = None
        if mode == "agent":
            state = run_study(engine, registry, study, "分析最近完整月的净营收变化")
            report = state["report"]
            if report is None:
                raise ValueError(f"Agent failed: {state['termination_reason']}")
        else:
            report = run_verified(engine, registry, study)
        answer = [[list(claim.key), str(claim.value)] for claim in report.claims]
        valid = all(
            report.verify_claim(claim, claim.display) for claim in report.claims
        )
        queries = [component.raw for _, component in report.analysis.components]
        calls = (
            {key: state[key] for key in ("model_calls", "tool_calls", "sql_repairs")}
            if state
            else {}
        )
    else:
        compiled = compile_query(
            registry, engine.inspect_schema(registry.source_id), plan
        )
        raw = engine.execute_readonly(compiled.request)
        if raw.evidence.status != QueryStatus.OK:
            raise ValueError(raw.evidence.error.code)
        result = metric_result(compiled, raw)
        answer = [
            [list(point.keys), point.numerator, point.denominator]
            for point in result.points
        ]
        valid = True
        queries = [raw]
        calls = {}
    return {
        "elapsed_ms": (perf_counter() - start) * 1000,
        "result": answer,
        "evidence_valid": valid,
        "snapshot_id": queries[0].evidence.snapshot_id,
        **_native(queries),
        **calls,
    }


def _sample(write, existing, key, operation):
    if key in existing:
        return
    start = perf_counter()
    row = dict(
        zip(("scale", "mode", "backend", "workload", "sample"), key, strict=True)
    )
    try:
        row.update(operation(), status="ok")
    except (ValueError, RuntimeError, OSError) as exc:
        row.update(
            status="failed",
            error=str(exc)[:200],
            elapsed_ms=(perf_counter() - start) * 1000,
        )
    write.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    write.flush()


def _measure(output, existing, scale, dataset, config, baseline, source, engines):
    storage = _window(config["storage_window"])
    repeat = (
        config["primary_repeats"] if scale == "100k" else config["secondary_repeats"]
    )
    secondary = config["secondary_repeats"]
    warmups = config["warmup"]
    reference = date.fromisoformat(config["as_of"])
    registry = load_registry().model_copy(
        update={
            "source_id": source.schema.source_id,
            "coverage": _window(baseline["coverage"]),
        }
    )
    with (output / "samples.jsonl").open("a") as write:
        for index in range(1 - warmups, repeat + 1):
            for layout in ("parquet", "monthly_parquet"):

                def scan():
                    data = trusted_parquet_scan(dataset / layout, layout, storage)
                    return {
                        "elapsed_ms": data["elapsed_seconds"] * 1000,
                        "result": data["net_revenue_cents"],
                        **data,
                    }

                _sample(
                    write,
                    existing,
                    (scale, "host_storage", layout, "date_filter", index),
                    scan,
                )
        for spec in config["workloads"]:
            plan = QueryPlan(
                metric=spec["metric"],
                window=storage if spec.get("april") else _window(config["window"]),
                as_of=reference,
                monthly=spec.get("monthly", False),
                dimension=spec.get("dimension"),
            )
            mode = "analysis" if spec.get("compare") else "engine"
            for index in range(
                1 - warmups, (secondary if mode == "analysis" else repeat) + 1
            ):
                for backend, engine in engines.items():
                    _sample(
                        write,
                        existing,
                        (scale, mode, backend, spec["name"], index),
                        lambda: _observe(engine, registry, plan, spec, mode),
                    )
            if spec["name"] == "contribution":
                for index in range(1 - warmups, secondary + 1):
                    for backend, engine in engines.items():
                        _sample(
                            write,
                            existing,
                            (scale, "agent", backend, spec["name"], index),
                            lambda: _observe(engine, registry, plan, spec, "agent"),
                        )


def summarize(rows, baselines):
    keys = ("scale", "mode", "backend", "workload")

    def group_key(row):
        return tuple(row[key] for key in keys)

    expected = {}
    for row in rows:
        if row["backend"] == "duckdb" and row["status"] == "ok":
            expected.setdefault(
                (row["scale"], row["mode"], row["workload"]), row["result"]
            )
    report = []
    for key, cases in groupby(sorted(rows, key=group_key), key=group_key):
        scale, mode, backend, workload = key
        cases = list(cases)
        expected_value = (
            baselines[scale]["layouts"]["parquet"]["trusted_parquet_scan"][
                "net_revenue_cents"
            ]
            if mode == "host_storage"
            else expected.get((scale, mode, workload))
        )
        for row in cases:
            value = row.get("result")
            row["matched"] = row["status"] == "ok" and value == expected_value
            if workload == "date_filter" and mode == "engine" and row["matched"]:
                golden = baselines[scale]["layouts"]["parquet"]["trusted_parquet_scan"][
                    "net_revenue_cents"
                ]
                row["matched"] = value[0][1] == golden
        warm = [row for row in cases if row["sample"] > 0]
        times = sorted(row["elapsed_ms"] for row in warm if row["status"] == "ok")
        native = sorted(
            row["engine_latency_ms"]
            for row in warm
            if row.get("engine_latency_ms") is not None
        )
        report.append(
            {
                **dict(zip(keys, key, strict=True)),
                "samples": len(warm),
                "warmups": len(cases) - len(warm),
                "first_ms": next(
                    (row["elapsed_ms"] for row in cases if row["sample"] <= 0), None
                ),
                "passed": sum(row["status"] == "ok" for row in warm),
                "matched": sum(row["matched"] for row in warm),
                "evidence_valid": None
                if mode == "host_storage"
                else sum(row.get("evidence_valid", False) for row in warm),
                "p50_ms": _percentile(times, 0.5),
                "p95_ms": _percentile(times, 0.95),
                "native_p50_ms": _percentile(native, 0.5),
                "native_p95_ms": _percentile(native, 0.95),
                "worker_peak_bytes": max(
                    (row.get("engine_peak_worker_rss_bytes") or 0 for row in warm),
                    default=0,
                )
                or None,
            }
        )
    return report


def _percentile(values, fraction):
    return round(values[ceil(len(values) * fraction) - 1], 3) if values else None


def render_charts(output, summary):
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    figure = make_subplots(
        rows=3,
        cols=1,
        subplot_titles=(
            "100K governed-query latency (P50 and P95)",
            "RSS by process and sampling method",
            "April query latency by dataset size",
        ),
    )
    primary = [
        item
        for item in summary["groups"]
        if item["scale"] == "100k" and item["mode"] == "engine"
    ]
    for percentile in ("p50_ms", "p95_ms"):
        figure.add_trace(
            go.Bar(
                x=[f"{r['backend']} · {r['workload']}" for r in primary],
                y=[r[percentile] for r in primary],
                name=percentile,
            ),
            row=1,
            col=1,
        )
    for scale, data in summary["scales"].items():
        workers = [
            r["worker_peak_bytes"] or 0
            for r in summary["groups"]
            if r["scale"] == scale
        ]
        figure.add_trace(
            go.Bar(
                x=["DuckDB worker lifetime", "ClickHouse server sampled"],
                y=[max(workers) / 2**20, (data.get("server_rss_bytes") or 0) / 2**20],
                name=scale,
            ),
            row=2,
            col=1,
        )
    filters = [item for item in summary["groups"] if item["workload"] == "date_filter"]
    for backend in sorted({item["backend"] for item in filters}):
        chosen = [r for r in filters if r["backend"] == backend]
        figure.add_trace(
            go.Scatter(
                x=[summary["scales"][r["scale"]]["orders"] for r in chosen],
                y=[r["p50_ms"] for r in chosen],
                mode="lines+markers",
                name=backend,
            ),
            row=3,
            col=1,
        )
    figure.update_yaxes(title_text="ms", row=1, col=1)
    figure.update_yaxes(title_text="MiB", row=2, col=1)
    figure.update_yaxes(title_text="P50 ms (log)", type="log", row=3, col=1)
    figure.update_layout(height=1100, template="plotly_white")
    figure.write_html(output / "charts.html", include_plotlyjs=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--datasets", type=Path, required=True)
    parser.add_argument("--instance", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--workloads", type=Path, default=Path("benchmarks/p3_workloads.json")
    )
    parser.add_argument(
        "--baseline", type=Path, default=Path("benchmarks/p3_storage_baseline.json")
    )
    parser.add_argument("--include-1m", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    config = json.loads(args.workloads.read_text())
    payload = args.output / "workloads.json"
    if payload.exists() and json.loads(payload.read_text()) != config:
        raise ValueError("The existing experiment uses a different workload config.")
    payload.write_text(json.dumps(config, indent=2))
    baselines = json.loads(args.baseline.read_text())["measurements"]
    path = args.output / "samples.jsonl"
    existing_rows = (
        [json.loads(line) for line in path.read_text().splitlines()]
        if path.exists()
        else []
    )
    existing = {
        tuple(row[k] for k in ("scale", "mode", "backend", "workload", "sample"))
        for row in existing_rows
    }
    control, reader = local_connections(args.instance)
    scales = {}
    for scale in ("100k", "1m") if args.include_1m else ("100k",):
        print(f"Benchmark {scale}", flush=True)
        dataset = args.datasets / scale
        baseline = baselines[scale]
        source = verify_reused_snapshot(dataset, baseline)
        resources = args.instance / "resources.jsonl"
        with resources.open() as monitor:
            monitor.seek(0, 2)
            published, native = publish_or_reuse(
                source,
                control,
                args.output,
                scale,
                baseline["layouts"]["parquet"]["row_counts"],
            )
            with ExitStack() as stack:
                engines = {
                    "duckdb": stack.enter_context(DuckDBEngine([source])),
                    "clickhouse": stack.enter_context(
                        ClickHouseEngine([published], reader, control)
                    ),
                }
                _measure(
                    args.output,
                    existing,
                    scale,
                    dataset,
                    config,
                    baseline,
                    source,
                    engines,
                )
            samples = [json.loads(line) for line in monitor if line.endswith("\n")]
        scales[scale] = {
            "orders": baseline["orders"],
            "detail_rows": baseline["layouts"]["parquet"]["row_counts"]["order_items"],
            "snapshot": source.schema.snapshot_id,
            "storage": {
                layout: baseline["layouts"][layout]["parquet_bytes"]
                for layout in ("parquet", "monthly_parquet")
            },
            "duckdb_bytes": baseline["layouts"]["parquet"]["database_bytes"],
            "duckdb_ingestion_ms_p3_01": baseline["layouts"]["parquet"][
                "ingestion_seconds"
            ]
            * 1000,
            "clickhouse": native,
            "server_rss_bytes": max(
                (sample["rss_bytes"] for sample in samples), default=None
            ),
            "minimum_system_free_pct": min(
                (sample["system_free_memory_pct"] for sample in samples), default=None
            ),
        }
        (args.output / f"{scale}-resources.json").write_text(json.dumps(samples))
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    summary = {
        "platform": platform.platform(),
        "duckdb": duckdb.__version__,
        "clickhouse": control.send("SELECT version() FORMAT TSV").decode().strip(),
        "cache": "first observed and warm repetitions; OS caches not flushed",
        "scales": scales,
        "groups": summarize(rows, baselines),
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2))
    render_charts(args.output, summary)
    if any(group["matched"] != group["samples"] for group in summary["groups"]):
        raise SystemExit(
            "Benchmark contains a failed or mismatched sample. See samples.jsonl."
        )


if __name__ == "__main__":
    main()
