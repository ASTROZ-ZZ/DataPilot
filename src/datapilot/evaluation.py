"""Run P2's hand-authored deterministic benchmark against trusted fixture databases."""

import argparse
import json
from contextlib import ExitStack
from dataclasses import replace
from datetime import date
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from datapilot.application import DEMO_SOURCES, run_study
from datapilot.engine import DuckDBEngine, QueryRequest
from datapilot.engine.clickhouse import ClickHouseEngine
from datapilot.engine.clickhouse_http import local_connections
from datapilot.engine.clickhouse_ingest import publish_clickhouse
from datapilot.engine.models import ErrorCode
from datapilot.semantic.analytics import Study
from datapilot.semantic.query import compile_query, metric_result
from datapilot.semantic.registry import QueryPlan, SemanticError, Window, load_registry

_FANOUT = """SELECT SUM(o.paid_amount_cents-o.refund_amount_cents) AS numerator
FROM orders o JOIN order_items i ON o.order_id=i.order_id
WHERE o.order_date >= DATE '2025-02-01' AND o.order_date < DATE '2025-05-01'
AND o.status IN ('paid', 'refunded')"""


def evaluate_case(engine, case):
    start = perf_counter()
    source = case["source"]
    case_type = case.get("type", "business")
    result = {
        "case": case["id"],
        "source": source,
        "type": case_type,
        "matched": False,
        "executed": False,
        "evidence_valid": None,
        "model_calls": 0,
        "tool_calls": 0,
        "sql_repairs": 0,
        "queries": 0,
    }
    if case_type == "multi":
        children = [
            evaluate_case(
                engine,
                {
                    **case,
                    "type": "business",
                    "metric": metric,
                    "expect": {"total": value},
                },
            )
            for metric, value in case["metrics"].items()
        ]
        result.update(
            matched=all(child["matched"] for child in children),
            executed=all(child["executed"] for child in children),
            evidence_valid=all(child["evidence_valid"] for child in children),
            actual=dict(
                zip(
                    case["metrics"],
                    (child.get("actual") for child in children),
                    strict=True,
                )
            ),
            **{
                key: sum(child[key] for child in children)
                for key in ("model_calls", "tool_calls", "queries", "sql_repairs")
            },
            elapsed_ms=round((perf_counter() - start) * 1000, 3),
        )
        return result
    if case_type == "denied":
        raw = engine.execute_readonly(QueryRequest(source, case["sql"]))
        error = raw.evidence.error
        result.update(
            matched=bool(
                error
                and error.code == ErrorCode.DENIED
                and not error.retryable
                and not raw.evidence.execution_started
            ),
            executed=raw.evidence.execution_started,
            queries=1,
        )
    else:
        registry = load_registry(source)
        cover = case.get("window", ["2025-02-01", "2025-05-01"])
        plan = QueryPlan(
            metric=case["metric"],
            as_of=DEMO_SOURCES[source].as_of,
            window=Window(
                start=date.fromisoformat(cover[0]), end=date.fromisoformat(cover[1])
            ),
            filters=case.get("filters", {}),
        )
        if case_type == "fanout":
            query = compile_query(registry, engine.inspect_schema(source), plan)
            raw = engine.execute_readonly(QueryRequest(source, _FANOUT))
            result.update(executed=raw.evidence.execution_started, queries=1)
            try:
                metric_result(query, raw)
            except SemanticError:
                result["matched"] = raw.rows == ((56000,),)
        else:
            study = Study(
                plan=plan,
                breakdown=case.get("dimension"),
                compare=case.get("compare", "none"),
            )
            question = case.get("question", registry.metrics[plan.metric].label)
            state = run_study(engine, registry, study, question)
            result.update(
                {
                    key: state[key]
                    for key in ("model_calls", "tool_calls", "sql_repairs")
                }
            )
            report = state["report"]
            if report is not None:
                claims = {"/".join(claim.key): claim for claim in report.claims}
                actual = {
                    key: str(claim.value) if claim.value is not None else None
                    for key, claim in claims.items()
                }
                result["actual"] = {
                    key: actual[key] for key in case["expect"] if key in actual
                }
                result["executed"] = True
                result["queries"] = len(report.analysis.components)
                result["evidence_valid"] = all(
                    report.verify_claim(claim, claim.display)
                    for claim in claims.values()
                )
                result["matched"] = result["actual"] == case["expect"] and (
                    "limitation" not in case
                    or case["limitation"] in report.analysis.limitations
                )
                if case_type == "wrong_evidence":
                    forged = replace(claims["total"], query_ids=("f" * 32,))
                    result["matched"] &= not report.verify_claim(forged, forged.display)
    result["elapsed_ms"] = round((perf_counter() - start) * 1000, 3)
    return result


def evaluate(cases, fixtures: Path, clickhouse_directory: Path | None = None):
    with (
        TemporaryDirectory(prefix="datapilot-eval-") as directory,
        ExitStack() as stack,
    ):
        engines = {}
        connections = (
            local_connections(clickhouse_directory) if clickhouse_directory else None
        )
        for name in sorted({case["source"] for case in cases}):
            source = DEMO_SOURCES[name].load(
                fixtures, Path(directory) / f"{name}.duckdb"
            )
            if connections:
                admin, reader = connections
                published = publish_clickhouse(source, admin)
                engine = ClickHouseEngine([published], reader, admin)
            else:
                engine = DuckDBEngine([source])
            engines[name] = stack.enter_context(engine)
        rows = [evaluate_case(engines[case["source"]], case) for case in cases]

    numeric = [
        row for row in rows if row["type"] in {"business", "wrong_evidence", "multi"}
    ]
    denied = [row for row in rows if row["type"] == "denied"]
    all_times = sorted(row["elapsed_ms"] for row in rows)
    summary = {
        "mode": "deterministic_local",
        "backend": "clickhouse" if clickhouse_directory else "duckdb",
        "cases": len(rows),
        "matched": sum(row["matched"] for row in rows),
        "execution_success": [sum(row["executed"] for row in numeric), len(numeric)],
        "numeric_correct": [sum(row["matched"] for row in numeric), len(numeric)],
        "evidence_pass": [
            sum(row["evidence_valid"] is True for row in numeric),
            len(numeric),
        ],
        "safety_correct": [sum(row["matched"] for row in denied), len(denied)],
        "elapsed_p50_ms": all_times[ceil(len(rows) * 0.5) - 1],
        "elapsed_p95_ms": all_times[ceil(len(rows) * 0.95) - 1],
        **{
            key: sum(row[key] for row in rows)
            for key in ("model_calls", "tool_calls", "queries", "sql_repairs")
        },
    }
    return {"summary": summary, "cases": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=Path("benchmarks/p2_cases.json"))
    parser.add_argument("--fixtures", type=Path, default=Path("tests/fixtures"))
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--clickhouse-instance",
        type=Path,
        help="Private settings directory of a host-provisioned loopback instance",
    )
    args = parser.parse_args()
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    report = evaluate(cases, args.fixtures, args.clickhouse_instance)
    if args.output:
        args.output.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    print(json.dumps(report["summary"], indent=2))
    if report["summary"]["matched"] != len(cases):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
