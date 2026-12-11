"""Reconcile eight approved local tasks on the retained NYC Taxi sample."""

import argparse
import json
from contextlib import ExitStack
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from datapilot.data.nyc_parquet import _DAILY, _digest, _sqlite
from datapilot.data.nyc_taxi import _SCHEMAS, SOURCE_ID
from datapilot.engine import DuckDBEngine, QueryRequest
from datapilot.engine.clickhouse import ClickHouseEngine
from datapilot.engine.clickhouse_http import local_connections
from datapilot.engine.clickhouse_ingest import publish_clickhouse
from datapilot.engine.ingest import import_fixture
from datapilot.engine.models import QueryStatus, sql_fingerprint

SAMPLE = Path("data/public-nyc/p45")
SCOPE = "仅限 2025 年 1 月合格记录中抽取的样本，排除任一金额为负的记录，不能推算整月或平台净收入。"
QUERIES = {
    "count": "SELECT COUNT(*) AS records FROM trips",
    "metered_fare": "SELECT SUM(fare_cents) AS cents FROM trips",
    "recorded_charge": "SELECT SUM(total_cents) AS cents FROM trips",
    "average_charge": "SELECT SUM(total_cents) AS cents, COUNT(*) AS records FROM trips",
    "daily": _DAILY,
    "two_days": _DAILY.replace(
        "GROUP BY",
        "WHERE pickup_date IN (DATE '2025-01-01', DATE '2025-01-31') GROUP BY",
    ),
    "outside_window": (
        "SELECT COUNT(*) AS matched_sample_rows FROM trips "
        "WHERE pickup_date >= DATE '2025-02-01' AND pickup_date < DATE '2025-03-01'"
    ),
}


def register(root, database):
    directory = root / "sample"
    manifest = json.loads((directory / "manifest.json").read_text())
    if (
        manifest["source_id"] != SOURCE_ID
        or manifest["synthetic"]
        or manifest["sample_sha256"] != _digest(directory / "trips.csv")
    ):
        raise ValueError("NYC sample did not match the approved manifest.")
    return import_fixture(directory, database, SOURCE_ID, _SCHEMAS, synthetic=False)


def normalized(task, rows):
    if task == "average_charge":
        cents, count = rows[0]
        return (
            str(
                (Decimal(cents) / count / 100).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            )
            if count
            else None
        )
    return [list(row) for row in rows]


def query_local(engine, task):
    schema = engine.inspect_schema(SOURCE_ID)
    if task == "platform_net_income":
        return {
            "status": "no_answer",
            "reason": "收费字段不足以推定平台净收入。",
            "scope": SCOPE,
        }
    sql = QUERIES[task]
    result = engine.execute_readonly(QueryRequest(SOURCE_ID, sql))
    evidence = result.evidence
    if (
        evidence.status != QueryStatus.OK
        or evidence.truncated
        or evidence.snapshot_id != schema.snapshot_id
        or evidence.source_id != SOURCE_ID
        or evidence.original_sql_sha256 != sql_fingerprint(sql)
        or not evidence.executed_sql_sha256
        or evidence.executed_sql_sha256 != evidence.authorized_sql_sha256
        or not evidence.query_id
    ):
        raise ValueError("Invalid NYC query evidence.")
    return {
        "status": "outside_coverage" if task == "outside_window" else "ok",
        "value": normalized(task, result.rows),
        "scope": SCOPE,
        "evidence": {
            "query_id": evidence.query_id,
            "snapshot_id": evidence.snapshot_id,
            "sql_sha256": evidence.executed_sql_sha256,
            "rows": evidence.returned_rows,
            "status": evidence.status,
        },
    }


def verify(root, instance):
    prior = json.loads((root / "verification.json").read_text())
    sample = root / "sample" / "trips.csv"
    if _digest(sample) != prior["sample_sha256"]:
        raise ValueError("NYC sample differs from the previously verified snapshot.")
    whole, daily = _sqlite(sample)
    count, fare, charge, _, _ = whole[0]
    answers = {
        "count": [[count]],
        "metered_fare": [[fare]],
        "recorded_charge": [[charge]],
        "average_charge": normalized("average_charge", [(charge, count)]),
        "daily": [list(row) for row in daily],
        "two_days": [list(daily[0]), list(daily[-1])],
        "outside_window": [[0]],
        "platform_net_income": None,
    }
    if (
        (count, fare, charge)
        != (
            prior["sample_rows"],
            prior["metered_fare_cents"],
            prior["recorded_charge_cents"],
        )
        or answers["daily"] != prior["daily"]
        or len(daily) != 31
    ):
        raise ValueError("SQLite does not reconcile with the retained NYC audit.")
    with TemporaryDirectory(prefix="datapilot-p5-nyc-") as temp, ExitStack() as stack:
        source = register(root, Path(temp) / "nyc.duckdb")
        if (
            source.schema.snapshot_id
            != prior["verification"]["duckdb"]["whole"]["snapshot_id"]
        ):
            raise ValueError(
                "NYC registered snapshot differs from the retained query evidence."
            )
        loader, reader = local_connections(instance)
        published = publish_clickhouse(source, loader)
        stack.callback(loader.send, f"DROP DATABASE {published.database} SYNC")
        engines = {
            "duckdb": stack.enter_context(DuckDBEngine([source])),
            "clickhouse": stack.enter_context(
                ClickHouseEngine([published], reader, loader)
            ),
        }
        results = {}
        for backend, engine in engines.items():
            output = {}
            for task, expected in answers.items():
                record = query_local(engine, task)
                if task == "platform_net_income":
                    passed = (
                        record["status"] == "no_answer" and "evidence" not in record
                    )
                else:
                    passed = record["value"] == expected
                output[task] = {**record, "matched": passed}
            results[backend] = output
    return {
        "scope": SCOPE,
        "sample_sha256": prior["sample_sha256"],
        "sqlite": answers,
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = verify(SAMPLE, args.instance)
    with args.output.open("x") as output:
        json.dump(result, output, ensure_ascii=False, indent=2)
    for backend, cases in result["results"].items():
        print(
            f"{backend}: {sum(item['matched'] for item in cases.values())}/{len(cases)}"
        )
    raise SystemExit(
        0
        if all(
            item["matched"]
            for cases in result["results"].values()
            for item in cases.values()
        )
        else 1
    )


if __name__ == "__main__":
    main()
