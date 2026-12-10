import argparse
import json
from dataclasses import asdict
from pathlib import Path

from datapilot.engine import DuckDBEngine, QueryRequest, import_retail
from datapilot.engine.clickhouse import ClickHouseEngine
from datapilot.engine.clickhouse_http import local_connections
from datapilot.engine.clickhouse_ingest import publish_clickhouse
from datapilot.engine.models import EngineError

_AGGREGATE = """
SELECT COUNT(DISTINCT order_id) AS paid_orders,
       COUNT(DISTINCT customer_id) AS paying_customers,
       SUM(paid_amount_cents) AS gross_paid_cents,
       SUM(refund_amount_cents) AS refund_cents,
       SUM(paid_amount_cents - refund_amount_cents) AS net_revenue_cents
FROM orders
WHERE order_date >= DATE '2025-02-01' AND order_date < DATE '2025-05-01'
  AND status IN ('paid', 'refunded')
"""


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Materialize a trusted retail source and run a read-only demo."
    )
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--clickhouse-instance", type=Path)
    parser.add_argument(
        "--source-id", default="retail_gold", choices=("retail_gold", "demo_retail")
    )
    parser.add_argument(
        "--format", default="csv", choices=("csv", "parquet", "monthly_parquet")
    )
    args = parser.parse_args()
    try:
        source = import_retail(
            args.dataset, args.database, source_id=args.source_id, kind=args.format
        )
    except EngineError as exc:
        parser.error(str(exc))
    request = QueryRequest(args.source_id, _AGGREGATE)
    if args.clickhouse_instance:
        admin, reader = local_connections(args.clickhouse_instance)
        engine = ClickHouseEngine([publish_clickhouse(source, admin)], reader, admin)
    else:
        engine = DuckDBEngine([source])
    with engine:
        schema = engine.inspect_schema(args.source_id)
        result = engine.execute_readonly(request)
        rejection = engine.execute_readonly(
            QueryRequest(args.source_id, "SELECT * FROM orders")
        )
        plan = engine.explain(request)
        print(
            json.dumps(
                {
                    "schema": asdict(schema),
                    "aggregate": asdict(result),
                    "rejected_query": asdict(rejection),
                    "plan": asdict(plan),
                },
                ensure_ascii=False,
                indent=2,
                default=str,
            )
        )
    if result.evidence.error or plan.evidence.error or not rejection.evidence.error:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
