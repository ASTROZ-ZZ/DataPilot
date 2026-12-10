"""Integration tests for an isolated, host-provisioned ClickHouse instance."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import pytest

from datapilot.application import DEMO_SOURCES
from datapilot.benchmark import verify_reused_snapshot
from datapilot.engine.catalog import quote_identifier
from datapilot.engine.clickhouse import (
    ClickHouseEngine,
    ClickHouseSource,
    prepare_clickhouse_sql,
)
from datapilot.engine.clickhouse_http import ClickHouseResponseError, local_connections
from datapilot.engine.clickhouse_ingest import publish_clickhouse
from datapilot.engine.ingest import import_retail
from datapilot.engine.models import (
    EngineError,
    ErrorCode,
    QueryBudget,
    QueryRequest,
    QueryStatus,
    sql_fingerprint,
)

_AGGREGATE = QueryRequest(
    "retail_gold",
    "SELECT SUM(paid_amount_cents - refund_amount_cents) AS net FROM orders "
    "WHERE order_date >= DATE '2025-02-01' AND order_date < DATE '2025-05-01' "
    "AND status IN ('paid', 'refunded')",
)
_RECOVERY = QueryRequest("demo_retail", "SELECT COUNT(*) AS n FROM orders")
_LONG_QUERY = QueryRequest(
    "demo_retail",
    "SELECT SUM(a.paid_amount_cents * b.refund_amount_cents + b.paid_amount_cents) AS total "
    "FROM orders a CROSS JOIN orders b",
)


def test_clickhouse_projection_and_fingerprint_input(tmp_path):
    source = DEMO_SOURCES["retail_gold"].load(
        Path("tests/fixtures"), tmp_path / "gold.duckdb"
    )
    published = ClickHouseSource(source.schema, "dp_" + "a" * 24)
    sql = prepare_clickhouse_sql(_AGGREGATE, published, QueryBudget())
    assert '"' + published.database + '"."orders"' in sql
    assert "sumOrNull(" in sql and "LIMIT 201" in sql
    with pytest.raises(EngineError, match="Star is allowed only"):
        prepare_clickhouse_sql(
            QueryRequest("retail_gold", "SELECT * FROM orders"),
            published,
            QueryBudget(),
        )


@pytest.fixture(scope="module")
def clickhouse(tmp_path_factory):
    directory = os.environ.get("DATAPILOT_CLICKHOUSE_TEST_INSTANCE")
    if not directory:
        pytest.skip(
            "Set DATAPILOT_CLICKHOUSE_TEST_INSTANCE for real local ClickHouse integration."
        )
    dataset = Path(os.environ["DATAPILOT_CLICKHOUSE_TEST_DATA"])
    root = tmp_path_factory.mktemp("clickhouse")
    admin, reader = local_connections(Path(directory))
    golden = DEMO_SOURCES["retail_gold"].load(
        Path("tests/fixtures"), root / "gold.duckdb"
    )
    existing = os.environ.get("DATAPILOT_CLICKHOUSE_TEST_BINDING")
    test_grants = []
    if existing:
        baseline = json.loads(Path("benchmarks/p3_storage_baseline.json").read_text())
        binding = json.loads(Path(existing).read_text())
        source = verify_reused_snapshot(
            dataset.parent, baseline["measurements"]["100k"]
        )
        assert binding["snapshot_id"] == source.schema.snapshot_id
        large = ClickHouseSource(source.schema, binding["database"])
        gold = ClickHouseSource(
            golden.schema, os.environ["DATAPILOT_CLICKHOUSE_TEST_GOLD_DB"]
        )
    else:
        gold = publish_clickhouse(golden, admin)
        large = publish_clickhouse(
            import_retail(dataset, root / "sample.duckdb"),
            admin,
            readers=("dp_reader", "dp_timed", "dp_small"),
        )
    try:
        if existing:
            for table in large.schema.tables:
                fields = ", ".join(
                    quote_identifier(column.name) for column in table.columns
                )
                grant = f"SELECT ({fields}) ON {large.database}.{quote_identifier(table.name)}"
                admin.send(f"GRANT {grant} TO dp_timed, dp_small")
                test_grants.append(grant)
        yield Path(directory), admin, reader, gold, large
    finally:
        if existing:
            for grant in test_grants:
                admin.send(f"REVOKE {grant} FROM dp_timed, dp_small")
        else:
            for source in (gold, large):
                admin.send(f"DROP DATABASE {source.database} SYNC")


def test_clickhouse_gold_explain_and_boundary(clickhouse):
    _, admin, reader, gold, large = clickhouse
    with ClickHouseEngine(
        [gold, large], reader, admin, QueryBudget(max_rows=2)
    ) as engine:
        assert engine.inspect_schema("retail_gold") == gold.schema
        result = engine.execute_readonly(_AGGREGATE)
        assert result.rows == ((38000,),)
        evidence = result.evidence
        authorized = prepare_clickhouse_sql(_AGGREGATE, gold, evidence.budget)
        assert evidence.original_sql_sha256 == sql_fingerprint(_AGGREGATE.sql)
        assert (
            evidence.authorized_sql_sha256
            == evidence.executed_sql_sha256
            == sql_fingerprint(authorized + " FORMAT JSONCompact")
        )
        assert (
            evidence.backend == "clickhouse"
            and evidence.snapshot_id == gold.schema.snapshot_id
        )
        assert evidence.engine_statistics["rows_read"] > 0
        assert engine.explain(_AGGREGATE).evidence.status == QueryStatus.OK
        bounded = engine.execute_readonly(
            QueryRequest("retail_gold", "SELECT order_id FROM orders ORDER BY order_id")
        )
        assert bounded.evidence.truncated and len(bounded.rows) == 2
        assert engine.execute_readonly(_RECOVERY).rows == ((100000,),)


def test_clickhouse_database_permissions(clickhouse):
    _, admin, reader, gold, _ = clickhouse
    settings = reader.send(
        "SELECT currentUser(), getSetting('readonly'), getSetting('max_memory_usage'), getSetting('max_threads'), getSetting('max_execution_time') FORMAT TSV"
    )
    assert settings == b"dp_reader\t1\t268435456\t2\t30\n"
    test_table = f"{gold.database}.private_test_{uuid4().hex[:8]}"
    admin.send(f"CREATE TABLE {test_table} (visible Int64, hidden Int64) ENGINE=Memory")
    try:
        admin.send(f"GRANT SELECT (visible) ON {test_table} TO dp_reader")
        for sql in (
            f"SELECT hidden FROM {test_table}",
            f"CREATE TABLE {gold.database}.forbidden (n Int64) ENGINE=Memory",
            "SET readonly=0",
            "SELECT value FROM file('p3-nonexistent.csv', 'CSV', 'value Int64')",
            "SELECT value FROM url('http://127.0.0.1:1/p3', 'CSV', 'value Int64')",
        ):
            with pytest.raises(ClickHouseResponseError) as caught:
                reader.send(sql)
            assert caught.value.code in {164, 497}
    finally:
        admin.send(f"DROP TABLE {test_table} SYNC")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT order_id FROM orders; SELECT 1",
        "SELECT field FROM unauthorized_table",
        "SELECT unauthorized_field FROM orders",
        "SELECT value FROM file('p3-nonexistent.csv', 'CSV', 'value Int64')",
        "SELECT value FROM url('http://127.0.0.1:1/p3', 'CSV', 'value Int64')",
    ],
)
def test_clickhouse_shared_policy(clickhouse, sql):
    _, admin, reader, gold, _ = clickhouse
    with ClickHouseEngine([gold], reader, admin) as engine:
        for execute in (engine.execute_readonly, engine.explain):
            result = execute(QueryRequest("retail_gold", sql))
            assert result.evidence.error.code == ErrorCode.DENIED
            assert (
                not result.evidence.error.retryable
                and not result.evidence.execution_started
            )


def test_clickhouse_server_timeout_and_memory(clickhouse):
    directory, admin, _, _, large = clickhouse
    for user, budget, query, error in (
        ("dp_timed", QueryBudget(), _LONG_QUERY, ErrorCode.TIMEOUT),
        (
            "dp_small",
            QueryBudget(memory_mib=4),
            QueryRequest(
                "demo_retail",
                "SELECT SUM(o.paid_amount_cents * i.quantity) AS n "
                "FROM orders o JOIN order_items i ON o.order_id=i.order_id",
            ),
            ErrorCode.RESOURCE,
        ),
    ):
        _, reader = local_connections(directory, user=user)
        with ClickHouseEngine([large], reader, admin, budget) as engine:
            result = engine.execute_readonly(query)
            assert result.evidence.error and result.evidence.error.code == error, (
                result.evidence
            )
            assert not engine._server_active(result.evidence.query_id)
            assert engine.execute_readonly(_RECOVERY).rows == ((100000,),)


def test_clickhouse_server_cancellation_and_recovery(clickhouse):
    _, admin, reader, _, large = clickhouse
    with (
        ClickHouseEngine([large], reader, admin) as engine,
        ThreadPoolExecutor(1) as pool,
    ):
        pending = pool.submit(engine.execute_readonly, _LONG_QUERY)
        deadline = monotonic() + 10
        seen = None
        while monotonic() < deadline and not pending.done():
            with engine._state:
                tracked = engine._active
            if tracked and engine._server_active(tracked.query_id):
                seen = tracked.query_id
                break
            sleep(0.02)
        assert seen and engine.cancel()
        evidence = pending.result(timeout=10).evidence
        assert evidence.query_id == seen and evidence.status == QueryStatus.CANCELLED
        assert not engine._server_active(seen)
        assert engine.execute_readonly(_RECOVERY).rows == ((100000,),)


def test_clickhouse_client_timeout_requires_server_exit(clickhouse):
    _, admin, reader, _, large = clickhouse
    with ClickHouseEngine(
        [large], reader, admin, QueryBudget(execution_timeout_s=0.5)
    ) as engine:
        evidence = engine.execute_readonly(_LONG_QUERY).evidence
        assert evidence.status == QueryStatus.TIMEOUT, evidence
        assert evidence.execution_started and not engine._server_active(
            evidence.query_id
        )
        assert engine.execute_readonly(_RECOVERY).rows == ((100000,),)
