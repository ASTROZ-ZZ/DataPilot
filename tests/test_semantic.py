from datetime import date
from fractions import Fraction
from pathlib import Path

import pytest
from pydantic import ValidationError

from datapilot.engine import DuckDBEngine, QueryRequest, import_retail
from datapilot.semantic.query import compile_query, metric_result, query_metric
from datapilot.semantic.registry import (
    MetricRegistry,
    QueryPlan,
    SemanticError,
    Window,
    load_registry,
)

GOLD = Path(__file__).parent / "fixtures" / "retail_gold"
REF = date(2025, 5, 15)
WINDOW = Window(start=date(2025, 2, 1), end=date(2025, 5, 1))


@pytest.fixture(scope="module")
def retail_engine(tmp_path_factory):
    source = import_retail(
        GOLD,
        tmp_path_factory.mktemp("semantic") / "gold.duckdb",
        source_id="retail_gold",
        kind="csv",
    )
    with DuckDBEngine([source]) as engine:
        yield engine


@pytest.mark.parametrize(
    "metric, expected",
    [
        ("net_revenue", 380),
        ("paid_orders", 6),
        ("avg_order_value", Fraction(220, 3)),
        ("refund_rate", Fraction(150, 11)),
        ("paying_customers", 3),
        ("avg_paid_per_customer", Fraction(440, 3)),
    ],
)
def test_six_independent_gold_metrics(retail_engine, metric, expected):
    result = query_metric(
        retail_engine,
        load_registry(),
        QueryPlan(metric=metric, window=WINDOW, as_of=REF),
    )
    assert result.points[0].value(result.query.metric) == expected
    assert result.raw.evidence.executed_sql_sha256 and result.raw.evidence.query_id


@pytest.mark.parametrize("day", [20, 24])
def test_empty_and_zero_denominator(retail_engine, day):
    window = Window(start=date(2025, 2, day), end=date(2025, 2, day + 1))
    registry = load_registry()
    for metric, expected in (
        ("paid_orders", 0),
        ("paying_customers", 0),
        ("net_revenue", None),
        ("refund_rate", None),
        ("avg_paid_per_customer", None),
    ):
        result = query_metric(
            retail_engine, registry, QueryPlan(metric=metric, window=window, as_of=REF)
        )
        assert result.points[0].value(result.query.metric) == expected


def test_monthly_and_channel_gold(retail_engine):
    result = query_metric(
        retail_engine,
        load_registry(),
        QueryPlan(
            metric="net_revenue",
            window=WINDOW,
            as_of=REF,
            monthly=True,
            dimension="channel",
        ),
    )
    values = {p.keys: p.value(result.query.metric) for p in result.points}
    assert values == {
        ("2025-02-01", "online"): 100,
        ("2025-03-01", "online"): 80,
        ("2025-03-01", "store"): 60,
        ("2025-04-01", "online"): 50,
        ("2025-04-01", "partner"): 90,
    }


def test_registered_join_cannot_bind_order_line_fanout(retail_engine):
    registry = load_registry()
    plan = QueryPlan(
        metric="net_revenue", window=WINDOW, as_of=REF, dimension="channel"
    )
    source = retail_engine.inspect_schema(registry.source_id)
    definitions = registry.model_dump()
    definitions["facts"]["orders"]["joins"] = [
        {"foreign_key": "order_id", "table": "order_items", "key": "order_id"}
    ]
    definitions["metrics"]["net_revenue"]["numerator"] = {
        "op": "sum",
        "fields": ["order_items.unit_price_cents"],
    }
    with pytest.raises(SemanticError, match="unique-dimension"):
        compile_query(
            MetricRegistry.model_validate(definitions),
            source,
            plan.model_copy(update={"dimension": None}),
        )
    raw = retail_engine.execute_readonly(
        QueryRequest(
            registry.source_id,
            """
        SELECT SUM(o.paid_amount_cents-o.refund_amount_cents) AS numerator
        FROM orders o JOIN order_items i ON o.order_id=i.order_id
        WHERE o.order_date >= DATE '2025-02-01' AND o.order_date < DATE '2025-05-01'
        AND o.status IN ('paid', 'refunded')
    """,
        )
    )
    assert raw.rows == ((56000,),)
    query = compile_query(registry, source, plan.model_copy(update={"dimension": None}))
    with pytest.raises(SemanticError, match="compiled metric"):
        metric_result(query, raw)


def test_validation_and_literal_handling(retail_engine):
    with pytest.raises(ValidationError):
        QueryPlan(
            metric="net_revenue",
            window=Window(start=date(2025, 3, 7), end=date(2025, 5, 1)),
            as_of=REF,
            monthly=True,
        )
    with pytest.raises(SemanticError, match="incompatible"):
        query_metric(
            retail_engine,
            load_registry(),
            QueryPlan(
                metric="net_revenue", window=WINDOW, as_of=REF, dimension="category"
            ),
        )
    result = query_metric(
        retail_engine,
        load_registry(),
        QueryPlan(
            metric="net_revenue",
            window=WINDOW,
            as_of=REF,
            filters={"channel": "not'a channel"},
        ),
    )
    assert result.points[0].numerator is None
