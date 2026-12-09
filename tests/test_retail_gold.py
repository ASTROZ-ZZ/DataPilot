import csv
import json
import sqlite3
from contextlib import closing
from fractions import Fraction
from pathlib import Path

import pytest

GOLD = Path(__file__).parent / "fixtures" / "retail_gold"
EXPECTED = json.loads((GOLD / "expected.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def gold_db():
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("""
            PRAGMA foreign_keys = ON;
            CREATE TABLE customers (
                customer_id INTEGER PRIMARY KEY, signup_date TEXT, region TEXT
            );
            CREATE TABLE channels (channel_id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE products (product_id INTEGER PRIMARY KEY, name TEXT, category TEXT);
            CREATE TABLE orders (
                order_id INTEGER PRIMARY KEY,
                customer_id INTEGER REFERENCES customers(customer_id),
                channel_id INTEGER REFERENCES channels(channel_id),
                order_date TEXT, status TEXT, paid_amount_cents INTEGER,
                refund_amount_cents INTEGER
            );
            CREATE TABLE order_items (
                order_id INTEGER REFERENCES orders(order_id),
                line_id INTEGER, product_id INTEGER REFERENCES products(product_id),
                quantity INTEGER, unit_price_cents INTEGER,
                PRIMARY KEY (order_id, line_id)
            );
        """)
        for table, width in (
            ("customers", 3),
            ("channels", 2),
            ("products", 3),
            ("orders", 7),
            ("order_items", 5),
        ):
            with (GOLD / f"{table}.csv").open(newline="", encoding="utf-8") as source:
                rows = csv.reader(source)
                next(rows)
                placeholders = ", ".join("?" for _ in range(width))
                db.executemany(f"INSERT INTO {table} VALUES ({placeholders})", rows)
        yield db


def exact_ratio(numerator, denominator):
    return str(Fraction(numerator, denominator)) if denominator else None


@pytest.mark.parametrize("case", EXPECTED["cases"])
def test_hand_calculated_metrics_against_independent_sql(gold_db, case):
    expected = EXPECTED["cases"][case]
    period = expected["range"]
    (source_orders,) = gold_db.execute(
        "SELECT COUNT(*) FROM orders WHERE order_date >= ? AND order_date < ?",
        period,
    ).fetchone()
    count, customers, paid, refund, net = gold_db.execute(
        """
        SELECT COUNT(DISTINCT order_id), COUNT(DISTINCT customer_id),
               SUM(paid_amount_cents), SUM(refund_amount_cents),
               SUM(paid_amount_cents - refund_amount_cents)
        FROM orders
        WHERE order_date >= ? AND order_date < ?
          AND status IN ('paid', 'refunded')
        """,
        period,
    ).fetchone()
    assert {
        "range": period,
        "source_orders": source_orders,
        "paid_orders": count,
        "paying_customers": customers,
        "gross_paid_cents": paid,
        "refund_cents": refund,
        "net_revenue_cents": net,
        "avg_order_value_cents": exact_ratio(paid, count),
        "refund_rate": exact_ratio(refund, paid),
        "avg_paid_per_customer_gross_candidate_cents": exact_ratio(paid, customers),
    } == expected


def test_complete_months_and_channel_contribution(gold_db):
    months = dict(
        gold_db.execute(
            """
            SELECT substr(order_date, 1, 7) AS month,
                   SUM(paid_amount_cents - refund_amount_cents)
            FROM orders
            WHERE order_date >= ? AND order_date < ?
              AND status IN ('paid', 'refunded')
            GROUP BY month
            """,
            EXPECTED["complete_period"],
        )
    )
    assert months == EXPECTED["monthly_net_revenue_cents"]
    contributions = dict(
        gold_db.execute("""
            SELECT c.name, SUM(CASE
                WHEN o.order_date >= '2025-04-01' AND o.order_date < '2025-05-01'
                    THEN o.paid_amount_cents - o.refund_amount_cents
                WHEN o.order_date >= '2025-03-01' AND o.order_date < '2025-04-01'
                    THEN o.refund_amount_cents - o.paid_amount_cents
                ELSE 0 END)
            FROM channels AS c
            LEFT JOIN orders AS o ON o.channel_id = c.channel_id
                AND o.status IN ('paid', 'refunded')
            GROUP BY c.name
        """)
    )
    assert contributions == EXPECTED["april_vs_march_channel_contribution_cents"]
    assert sum(contributions.values()) == months["2025-04"] - months["2025-03"]


def test_order_item_fanout_and_safe_semijoin(gold_db):
    (naive_total,) = gold_db.execute(
        """
        SELECT SUM(o.paid_amount_cents - o.refund_amount_cents)
        FROM orders AS o JOIN order_items AS i USING (order_id)
        WHERE o.order_date >= ? AND o.order_date < ?
          AND o.status IN ('paid', 'refunded')
        """,
        EXPECTED["complete_period"],
    ).fetchone()
    (order_total,) = gold_db.execute(
        """
        SELECT SUM(o.paid_amount_cents - o.refund_amount_cents)
        FROM orders AS o
        WHERE o.order_date >= ? AND o.order_date < ?
          AND o.status IN ('paid', 'refunded')
          AND EXISTS (SELECT 1 FROM order_items AS i WHERE i.order_id = o.order_id)
        """,
        EXPECTED["complete_period"],
    ).fetchone()
    assert naive_total == EXPECTED["complete_period_naive_join_net_revenue_cents"]
    assert (
        order_total == EXPECTED["cases"]["complete_three_months"]["net_revenue_cents"]
    )


def test_gold_has_valid_relationships_and_paid_amounts(gold_db):
    assert gold_db.execute("PRAGMA foreign_key_check").fetchall() == []
    assert (
        gold_db.execute("""
        SELECT o.order_id FROM orders AS o
        LEFT JOIN order_items AS i USING (order_id)
        GROUP BY o.order_id
        HAVING COUNT(i.line_id) = 0 OR (
            o.status IN ('paid', 'refunded')
            AND o.paid_amount_cents <> SUM(i.quantity * i.unit_price_cents)
        )
    """).fetchall()
        == []
    )
