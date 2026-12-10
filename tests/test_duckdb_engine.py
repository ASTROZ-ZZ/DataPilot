import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from hashlib import sha256
from os import WNOHANG, geteuid, getuid, kill, waitpid
from pathlib import Path
from shutil import copytree
from threading import Event
from time import monotonic, sleep

import duckdb
import pytest

from datapilot.data.retail import RetailConfig, generate_retail
from datapilot.engine import DuckDBEngine, QueryBudget, QueryRequest, import_retail
from datapilot.engine._worker import open_restricted
from datapilot.engine.duckdb_engine import _run_worker
from datapilot.engine.models import EngineError, ErrorCode, QueryStatus
from datapilot.engine.sql_policy import prepare_sql

GOLD = Path(__file__).parent / "fixtures" / "retail_gold"
GOLD_ID = "retail_gold"
DEMO_ID = "demo_retail"
PERIOD = """
    order_date >= DATE '2025-02-01' AND order_date < DATE '2025-05-01'
    AND status IN ('paid', 'refunded')
"""
GOLD_QUERY = f"""
    SELECT COUNT(DISTINCT order_id) AS paid_orders,
           COUNT(DISTINCT customer_id) AS paying_customers,
           SUM(paid_amount_cents) AS gross_paid_cents,
           SUM(refund_amount_cents) AS refund_cents,
           SUM(paid_amount_cents - refund_amount_cents) AS net_revenue_cents
    FROM orders WHERE {PERIOD}
"""
HEAVY_QUERY = """
    SELECT SUM(a.order_id * b.order_id + c.order_id * d.order_id + e.order_id)
    FROM orders a CROSS JOIN orders b CROSS JOIN orders c
    CROSS JOIN orders d CROSS JOIN orders e
"""


@pytest.fixture(scope="module")
def gold(tmp_path_factory):
    path = tmp_path_factory.mktemp("gold") / "gold.duckdb"
    return import_retail(GOLD, path, source_id=GOLD_ID, kind="csv")


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    root = tmp_path_factory.mktemp("demo")
    dataset = root / "dataset"
    generate_retail(RetailConfig(), dataset)
    return dataset, import_retail(dataset, root / "parquet.duckdb")


def test_registered_schema_and_native_types(gold):
    with DuckDBEngine([gold]) as engine:
        schema = engine.inspect_schema(GOLD_ID)
        by_name = {table.name: table for table in schema.tables}
        assert set(by_name) == {
            "orders",
            "customers",
            "products",
            "channels",
            "order_items",
        }
        items = by_name["order_items"]
        assert items.primary_key == ("order_id", "line_id")
        assert ("product_id", "products", "product_id") in items.foreign_keys
        assert items.grain == "one row per line within an order"
        result = engine.execute_readonly(
            QueryRequest(
                GOLD_ID,
                "SELECT order_date, paid_amount_cents FROM orders ORDER BY order_id LIMIT 1",
            )
        )
        assert tuple(column.type for column in result.columns) == ("DATE", "BIGINT")
        assert result.rows == (("2025-02-03", 10000),)


@pytest.mark.parametrize("explain", [False, True], ids=["select", "explain"])
def test_exact_sql_fingerprints(gold, explain):
    raw = "  SELECT '零售' AS label /* DELETE is just a comment */ "
    budget = QueryBudget()
    authorized = prepare_sql(raw, gold.schema, budget)
    exact = f"EXPLAIN {authorized}" if explain else authorized
    with DuckDBEngine([gold], budget) as engine:
        run = engine.explain if explain else engine.execute_readonly
        result = run(QueryRequest(GOLD_ID, raw))
    evidence = result.evidence
    assert evidence.status == QueryStatus.OK
    assert evidence.original_sql_sha256 == sha256(raw.encode("utf-8")).hexdigest()
    assert evidence.authorized_sql_sha256 == sha256(exact.encode("utf-8")).hexdigest()
    assert evidence.executed_sql_sha256 == evidence.authorized_sql_sha256
    assert evidence.original_sql_sha256 != evidence.executed_sql_sha256
    if not explain:
        assert result.rows == (("零售",),)


@pytest.mark.parametrize("explain", [False, True], ids=["select", "explain"])
def test_worker_rejects_changed_sql_before_execution(gold, explain):
    budget = QueryBudget()
    sql_a = prepare_sql("SELECT 40 AS value", gold.schema, budget)
    sql_b = prepare_sql("SELECT 41 AS value", gold.schema, budget)
    if explain:
        sql_a, sql_b = f"EXPLAIN {sql_a}", f"EXPLAIN {sql_b}"
    payload = {
        "database": str(gold.checked_database()),
        "stamp": gold._stamp,
        "sql": sql_b,
        "authorized_sql_sha256": sha256(sql_a.encode("utf-8")).hexdigest(),
        "explain": explain,
        "budget": asdict(budget),
    }
    output, started, pid, exit_code = _run_worker(
        json.dumps(payload).encode("utf-8"), monotonic() + 10, Event()
    )
    assert output["error"] == ErrorCode.DENIED
    assert "fingerprint" in output["message"]
    assert not started and "rows" not in output and exit_code == 0
    _assert_reaped(pid)


def test_worker_observes_locked_settings_and_host_uid(gold):
    with DuckDBEngine([gold]) as engine:
        evidence = engine.execute_readonly(QueryRequest(GOLD_ID, "SELECT 1")).evidence
    assert evidence.status == QueryStatus.OK
    settings = asdict(evidence.worker_settings)
    assert settings == {
        "access_mode": "read_only",
        "enable_external_access": False,
        "autoinstall_known_extensions": False,
        "autoload_known_extensions": False,
        "lock_configuration": True,
        "memory_limit": "256.0 MiB",
        "threads": 2,
        "max_temp_directory_size": "0 bytes",
        "disabled_filesystems": "",
        "uid": getuid(),
        "effective_uid": geteuid(),
    }
    print(
        json.dumps(
            {"worker_settings": settings, "host_uid": getuid(), "host_euid": geteuid()}
        )
    )


def test_duckdb_gold_matches_independent_sqlite_fixture(gold):
    expected = json.loads((GOLD / "expected.json").read_text())
    metrics = expected["cases"]["complete_three_months"]
    with DuckDBEngine([gold]) as engine:
        result = engine.execute_readonly(QueryRequest(GOLD_ID, GOLD_QUERY))
        assert result.evidence.status == QueryStatus.OK
        assert dict(
            zip((column.name for column in result.columns), result.rows[0])
        ) == {
            name: metrics[name]
            for name in (
                "paid_orders",
                "paying_customers",
                "gross_paid_cents",
                "refund_cents",
                "net_revenue_cents",
            )
        }
        assert (
            result.evidence.original_sql_sha256
            == sha256(GOLD_QUERY.encode()).hexdigest()
        )
        assert result.evidence.executed_sql_sha256
        assert result.evidence.snapshot_id == gold.schema.snapshot_id
        assert result.evidence.returned_rows == 1
        assert result.evidence.query_id
        fanout = engine.execute_readonly(
            QueryRequest(
                GOLD_ID,
                f"""
                SELECT SUM(paid_amount_cents - refund_amount_cents)
                FROM orders o JOIN order_items i ON o.order_id = i.order_id
                WHERE {PERIOD}
            """,
            )
        )
        assert fanout.rows == (
            (expected["complete_period_naive_join_net_revenue_cents"],),
        )
        assert fanout.evidence.status == QueryStatus.OK
        assert fanout.evidence.query_id != result.evidence.query_id


def test_empty_rows_and_zero_denominator(gold):
    with DuckDBEngine([gold]) as engine:
        empty = engine.execute_readonly(
            QueryRequest(
                GOLD_ID,
                "SELECT order_id FROM orders WHERE order_date = DATE '2025-03-03'",
            )
        )
        assert empty.evidence.status == QueryStatus.OK and empty.rows == ()
        zero = engine.execute_readonly(
            QueryRequest(
                GOLD_ID,
                """
                SELECT COUNT(*) AS orders,
                       SUM(refund_amount_cents) / NULLIF(SUM(paid_amount_cents), 0) AS rate
                FROM orders WHERE order_date = DATE '2025-02-20'
                AND status IN ('paid', 'refunded')
            """,
            )
        )
        assert zero.rows == ((0, None),)


def test_cte_aliases_correlated_subquery_and_plain_explain(gold):
    request = QueryRequest(
        GOLD_ID,
        """
        WITH "Picked" AS (
            SELECT o."order_id" AS id FROM "Orders" o
            WHERE EXISTS (SELECT 1 FROM order_items i WHERE i.order_id = o.order_id)
        )
        SELECT p.id AS picked_id
        FROM (SELECT id FROM "Picked" WHERE id >= 2) p
        ORDER BY picked_id DESC LIMIT 2
    """,
    )
    with DuckDBEngine([gold]) as engine:
        result = engine.execute_readonly(request)
        assert result.rows == ((10,), (9,)), result.evidence
        plan = engine.explain(request)
        assert plan.evidence.status == QueryStatus.OK
        assert plan.evidence.operation == "explain"
        assert plan.rows[0][0] == "physical_plan"
        assert plan.evidence.executed_sql_sha256 != result.evidence.executed_sql_sha256


def test_csv_parquet_import_and_no_dependency_on_source_files(demo, tmp_path):
    dataset, parquet = demo
    copy = tmp_path / "csv-source"
    copytree(dataset, copy)
    csv = import_retail(copy, tmp_path / "csv.duckdb", kind="csv")
    copy.rename(tmp_path / "relocated-source")
    sql = "SELECT channel_id, COUNT(*) AS n, SUM(paid_amount_cents) FROM orders GROUP BY channel_id ORDER BY channel_id"
    results = []
    for source in (parquet, csv):
        with DuckDBEngine([source]) as engine:
            result = engine.execute_readonly(QueryRequest(DEMO_ID, sql))
            assert result.evidence.status == QueryStatus.OK
            results.append(result.rows)
    assert results[0] == results[1]
    assert sum(row[1] for row in results[0]) == 128


@pytest.mark.parametrize(
    "problem", ["checksum", "path", "source-id", "foreign-key", "row-count"]
)
def test_bad_import_does_not_publish(demo, tmp_path, problem):
    dataset, _ = demo
    copy = tmp_path / "source"
    copytree(dataset, copy)
    manifest_path = copy / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    csv_path = copy / "orders.csv"
    table = manifest["tables"]["orders"]
    if problem == "checksum":
        csv_path.write_bytes(csv_path.read_bytes() + b"\n")
    elif problem == "path":
        table["files"]["csv"]["path"] = "../orders.csv"
    elif problem == "source-id":
        manifest["source_id"] = "other"
    elif problem == "row-count":
        table["row_count"] += 1
    else:
        header, first, rest = csv_path.read_text().split("\n", 2)
        fields = first.split(",")
        fields[1] = "99999"
        raw = (header + "\n" + ",".join(fields) + "\n" + rest).encode()
        csv_path.write_bytes(raw)
        table["files"]["csv"].update(bytes=len(raw), sha256=sha256(raw).hexdigest())
    manifest_path.write_text(json.dumps(manifest))
    target = tmp_path / "invalid.duckdb"
    with pytest.raises(EngineError) as info:
        import_retail(copy, target, kind="csv")
    assert info.value.code == ErrorCode.SOURCE
    assert not target.exists()


def test_existing_database_unchanged(demo, tmp_path):
    dataset, _ = demo
    target = tmp_path / "keep.duckdb"
    target.write_bytes(b"keep")
    with pytest.raises(EngineError, match="overwrite"):
        import_retail(dataset, target)
    assert target.read_bytes() == b"keep"


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO orders (order_id) VALUES (1)",
        "UPDATE orders SET status = 'test'",
        "DELETE FROM orders",
        "CREATE TABLE example (id INT)",
        "DROP TABLE customers",
        "ALTER TABLE customers ADD COLUMN extra INT",
        "SELECT 1; SELECT 2",
        "ATTACH 'example.duckdb' AS other",
        "DETACH other",
        "COPY orders TO 'example.csv'",
        "INSTALL httpfs",
        "LOAD httpfs",
        "SET threads = 8",
        "PRAGMA version",
        "SELECT order_id FROM read_csv('example.csv')",
        "SELECT order_id FROM read_csv('https://example.invalid/example.csv')",
        "SELECT table_name FROM information_schema.tables",
        "SELECT table_name FROM duckdb_tables()",
        'SELECT order_id FROM "main"."orders"',
        "SELECT order_id FROM orders JOIN unseen ON orders.order_id = unseen.order_id",
        'WITH sample AS (SELECT "hidden" FROM "orders") SELECT hidden FROM sample',
        'SELECT p."hidden" FROM (SELECT order_id FROM orders) p',
        "SELECT orders.* FROM orders",
        "SELECT * FROM orders",
        "EXPLAIN ANALYZE SELECT order_id FROM orders",
        "SELECT n FROM query('SELECT 1 AS n')",
        "SELECT order_id FROM query_table('orders')",
        "SELECT name FROM duckdb_settings()",
        "SELECT name FROM duckdb_secrets()",
        "SELECT content FROM read_text('synthetic.txt')",
        "SELECT content FROM read_blob('synthetic.txt')",
        "SELECT order_id FROM read_csv_auto('synthetic.csv')",
        "SELECT order_id FROM read_parquet('synthetic.parquet')",
        "SELECT COLUMNS(*) FROM orders",
        "WITH orders AS (SELECT order_id FROM orders) SELECT order_id FROM orders",
        "/* synthetic fixture */ DELETE FROM orders",
        "CALL pragma_version()",
        "SET enable_external_access = true",
        "SET autoinstall_known_extensions = true",
        "SET autoload_known_extensions = true",
        "SET lock_configuration = false",
    ],
)
def test_sql_policy_rejections(gold, sql):
    with DuckDBEngine([gold]) as engine:
        result = engine.execute_readonly(QueryRequest(GOLD_ID, sql))
        assert result.evidence.status == QueryStatus.REJECTED
        assert result.evidence.error.code in (ErrorCode.DENIED, ErrorCode.PARSE)
        assert not result.evidence.error.retryable
        assert asdict(result.evidence.error)["retryable"] is False
        assert result.evidence.worker_pid is None
        assert result.evidence.executed_sql_sha256 is None


def test_column_grants_apply_to_nested_sql_and_explain(tmp_path):
    source = import_retail(
        GOLD,
        tmp_path / "narrow.duckdb",
        source_id=GOLD_ID,
        kind="csv",
        grants={"orders": ("order_id", "channel_id")},
    )
    with DuckDBEngine([source]) as engine:
        (table,) = engine.inspect_schema(GOLD_ID).tables
        assert tuple(column.name for column in table.columns) == (
            "order_id",
            "channel_id",
        )
        accepted = QueryRequest(
            GOLD_ID, 'SELECT "o"."order_id" FROM orders AS o LIMIT 1'
        )
        assert engine.execute_readonly(accepted).rows == ((1,),)
        for sql in (
            "SELECT paid_amount_cents FROM orders",
            'SELECT o."paid_amount_cents" FROM orders AS o',
            "WITH selected AS (SELECT /* projection */ paid_amount_cents AS price FROM orders) SELECT price FROM selected",
            "SELECT order_id FROM orders WHERE EXISTS (SELECT 1 FROM customers)",
            "SELECT order_id FROM orders ORDER BY refund_amount_cents",
            "WITH outer_cte AS (WITH inner_cte AS (SELECT customer_id FROM customers) SELECT customer_id FROM inner_cte) SELECT customer_id FROM outer_cte",
            "SELECT o.order_id FROM orders AS o WHERE EXISTS (SELECT 1 FROM customers AS c WHERE c.customer_id = o.order_id)",
            'SELECT o."paid_amount_cents" AS order_id FROM orders AS o',
        ):
            request = QueryRequest(GOLD_ID, sql)
            for operation in (engine.explain, engine.execute_readonly):
                evidence = operation(request).evidence
                assert evidence.error.code == ErrorCode.DENIED
                assert evidence.worker_pid is None


def test_restricted_native_settings_and_file_denial(gold, tmp_path):
    local = tmp_path / "synthetic.csv"
    local.write_text("value\n1\n")
    with open_restricted(str(gold.checked_database()), 64, 1) as con:
        assert con.execute("""
            SELECT current_setting('enable_external_access'),
                   current_setting('autoload_known_extensions'),
                   current_setting('autoinstall_known_extensions'),
                   current_setting('lock_configuration'),
                   current_setting('threads'),
                   current_setting('max_temp_directory_size'),
                   current_setting('memory_limit')
        """).fetchone() == (False, False, False, True, 1, "0 bytes", "64.0 MiB")
        assert con.execute("SELECT COUNT(*) FROM orders").fetchone() == (10,)
        with pytest.raises(duckdb.PermissionException):
            con.execute("SELECT COUNT(*) FROM read_csv(?)", [str(local)])
        with pytest.raises(duckdb.Error):
            con.execute("CREATE TABLE example (id INT)")
        for setting in (
            "enable_external_access = true",
            "autoinstall_known_extensions = true",
            "autoload_known_extensions = true",
            "lock_configuration = false",
        ):
            with pytest.raises(
                duckdb.InvalidInputException, match="configuration has been locked"
            ):
                con.execute(f"SET {setting}")
        assert con.execute("""
            SELECT current_setting('enable_external_access'),
                   current_setting('autoinstall_known_extensions'),
                   current_setting('autoload_known_extensions'),
                   current_setting('lock_configuration')
        """).fetchone() == (False, False, False, True)


def test_resource_limits_and_error_evidence(gold):
    with DuckDBEngine([gold], QueryBudget(max_rows=3)) as engine:
        result = engine.execute_readonly(
            QueryRequest(GOLD_ID, "SELECT order_id FROM orders ORDER BY order_id")
        )
        assert result.rows == ((1,), (2,), (3,))
        assert result.evidence.truncated and result.evidence.returned_rows == 3
        chosen = engine.execute_readonly(
            QueryRequest(
                GOLD_ID, "SELECT order_id FROM orders ORDER BY order_id LIMIT 2"
            )
        )
        assert chosen.rows == ((1,), (2,))
        assert not chosen.evidence.truncated
        invalid = engine.execute_readonly(QueryRequest(GOLD_ID, "SELECT ("))
        assert invalid.evidence.error.code == ErrorCode.PARSE
        source = engine.execute_readonly(QueryRequest("missing", "SELECT 1"))
        assert source.evidence.error.code == ErrorCode.SOURCE
        broken = engine.execute_readonly(
            QueryRequest(GOLD_ID, "SELECT CAST('not-an-integer' AS BIGINT)")
        )
        assert broken.evidence.error.code == ErrorCode.EXECUTION
        assert broken.evidence.execution_started
        assert engine.execute_readonly(QueryRequest(GOLD_ID, "SELECT 1")).rows == (
            (1,),
        )
    with DuckDBEngine(
        [gold], QueryBudget(max_ast_nodes=5, max_result_bytes=12)
    ) as engine:
        complex_sql = engine.execute_readonly(
            QueryRequest(GOLD_ID, "SELECT order_id FROM orders")
        )
        assert complex_sql.evidence.error.code == ErrorCode.RESOURCE
        assert not complex_sql.evidence.execution_started
        bulky = engine.execute_readonly(QueryRequest(GOLD_ID, "SELECT 1"))
        assert bulky.evidence.error.code == ErrorCode.RESOURCE
        assert bulky.evidence.execution_started and bulky.rows == ()
    with DuckDBEngine([gold], QueryBudget(max_sql_bytes=8)) as engine:
        long_sql = engine.execute_readonly(
            QueryRequest(GOLD_ID, "SELECT order_id FROM orders")
        )
        assert long_sql.evidence.error.code == ErrorCode.RESOURCE


def _assert_reaped(pid):
    assert pid is not None
    with pytest.raises(ChildProcessError):
        waitpid(pid, WNOHANG)
    with pytest.raises(ProcessLookupError):
        kill(pid, 0)


def test_real_timeout_reaps_worker_and_next_query_recovers(demo):
    _, source = demo
    with DuckDBEngine(
        [source], QueryBudget(timeout_s=10, execution_timeout_s=0.2, threads=1)
    ) as engine:
        result = engine.execute_readonly(QueryRequest(DEMO_ID, HEAVY_QUERY))
        evidence = result.evidence
        assert evidence.status == QueryStatus.TIMEOUT
        assert evidence.error.code == ErrorCode.TIMEOUT
        assert evidence.execution_started and evidence.worker_exit_code == -9
        assert 200 <= evidence.elapsed_ms < 10_000
        assert evidence.error.message == "Query execution deadline exceeded."
        _assert_reaped(evidence.worker_pid)
        recovery = engine.execute_readonly(
            QueryRequest(DEMO_ID, "SELECT COUNT(*) FROM orders")
        )
        assert recovery.rows == ((128,),)
        assert recovery.evidence.query_id != evidence.query_id
        assert not source.checked_database().with_suffix(".duckdb.tmp").exists()


def test_twenty_consecutive_timeouts_reap_workers_and_preserve_pipes(demo):
    _, source = demo
    parent = source.checked_database().parent
    paths_before = set(parent.rglob("*"))
    measurements = []
    with DuckDBEngine(
        [source], QueryBudget(timeout_s=10, execution_timeout_s=0.2, threads=1)
    ) as engine:
        for attempt in range(1, 21):
            result = engine.execute_readonly(QueryRequest(DEMO_ID, HEAVY_QUERY))
            evidence = result.evidence
            assert evidence.status == QueryStatus.TIMEOUT, (attempt, evidence)
            assert evidence.execution_started and evidence.worker_exit_code == -9, (
                attempt
            )
            assert evidence.authorized_sql_sha256 == evidence.executed_sql_sha256
            assert evidence.error.message == "Query execution deadline exceeded."
            assert result.columns == result.rows == ()
            _assert_reaped(evidence.worker_pid)
            measurements.append(
                {
                    "attempt": attempt,
                    "pid": evidence.worker_pid,
                    "ms": evidence.elapsed_ms,
                    "exit": evidence.worker_exit_code,
                }
            )
        recovery = engine.execute_readonly(
            QueryRequest(DEMO_ID, "SELECT COUNT(*) AS recovered FROM orders")
        )
        assert recovery.rows == ((128,),)
        assert [column.name for column in recovery.columns] == ["recovered"]
        assert recovery.evidence.status == QueryStatus.OK
        _assert_reaped(recovery.evidence.worker_pid)
    assert set(parent.rglob("*")) == paths_before
    print(
        json.dumps(
            {"timeouts": measurements, "recovery_rows": recovery.rows, "new_files": 0}
        )
    )


def test_worker_expired_before_execution_is_reaped():
    result, started, pid, exit_code = _run_worker(b"", monotonic() - 1, Event())
    assert result["error"] == ErrorCode.TIMEOUT
    assert result["message"] == "Query deadline exceeded before execution."
    assert started is False and exit_code == -9
    _assert_reaped(pid)


def test_explicit_cancel_and_close(demo):
    _, source = demo
    parent = source.checked_database().parent
    paths_before = set(parent.rglob("*"))
    with DuckDBEngine([source]) as engine, ThreadPoolExecutor(max_workers=1) as pool:
        run = pool.submit(engine.execute_readonly, QueryRequest(DEMO_ID, HEAVY_QUERY))
        deadline = monotonic() + 2
        while not engine.cancel():
            assert monotonic() < deadline
            sleep(0.01)
        evidence = run.result(timeout=5).evidence
        assert evidence.status == QueryStatus.CANCELLED
        assert evidence.worker_exit_code == -9
        _assert_reaped(evidence.worker_pid)
        assert engine.execute_readonly(QueryRequest(DEMO_ID, "SELECT 1")).rows == (
            (1,),
        )
    assert (
        engine.execute_readonly(QueryRequest(DEMO_ID, "SELECT 1")).evidence.error.code
        == ErrorCode.SOURCE
    )
    assert set(parent.rglob("*")) == paths_before
    print(
        json.dumps(
            {
                "cancel": {
                    "pid": evidence.worker_pid,
                    "exit": evidence.worker_exit_code,
                },
                "recovery_rows": [[1]],
                "new_files": 0,
            }
        )
    )


def test_native_memory_budget_with_spill_disabled(demo):
    _, source = demo
    with DuckDBEngine([source], QueryBudget(memory_mib=4, threads=1)) as engine:
        result = engine.execute_readonly(
            QueryRequest(
                DEMO_ID,
                """
            SELECT o.order_id, p.name FROM orders o
            JOIN order_items i ON o.order_id = i.order_id
            JOIN products p ON p.product_id = i.product_id
            ORDER BY o.order_id
        """,
            )
        )
        assert result.evidence.error.code == ErrorCode.RESOURCE
        assert result.evidence.execution_started
        assert result.evidence.budget.temp_disk_bytes == 0
        assert result.evidence.worker_exit_code == 0
        assert not source.checked_database().with_suffix(".duckdb.tmp").exists()


def test_sql_literals_are_absent_from_rejection_evidence_and_log(gold, caplog):
    token = "placeholder_never_recorded"
    with DuckDBEngine([gold]) as engine:
        result = engine.execute_readonly(
            QueryRequest(GOLD_ID, f"EXPLAIN SELECT '{token}'")
        )
    assert result.evidence.error.code == ErrorCode.DENIED
    assert token not in caplog.text
    assert token not in repr(result.evidence)


def test_missing_published_snapshot_returns_source_error(tmp_path):
    path = tmp_path / "snapshot.duckdb"
    source = import_retail(GOLD, path, source_id=GOLD_ID, kind="csv")
    path.rename(tmp_path / "relocated.duckdb")
    with DuckDBEngine([source]) as engine:
        result = engine.execute_readonly(
            QueryRequest(GOLD_ID, "SELECT COUNT(*) FROM orders")
        )
    assert result.evidence.error.code == ErrorCode.SOURCE
    assert not result.evidence.execution_started
