import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from threading import Event

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from datapilot.api import create_app
from datapilot.service import ApplicationService


def test_api_contract_knowledge_and_redacted_errors():
    with TestClient(create_app()) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/ready").json() == {"ready": True}
        assert "/analyze" in client.get("/openapi.json").json()["paths"]
        assert len(client.get("/sources").json()) == 2
        assert (
            client.get("/metrics", params={"source": "rides_gold"}).status_code == 200
        )
        assert client.get("/capabilities").json()["model"] == "offline"
        assert (
            client.post(
                "/knowledge/search", json={"source": "rides_gold", "question": "AOV"}
            ).json()
            == []
        )
        invalid = client.post(
            "/analyze",
            json={
                "source": "retail_gold",
                "question": "key marker",
                "database_path": "/secret",
            },
        )
        assert invalid.status_code == 422 and "/secret" not in invalid.text
        assert client.post("/analyze", content=b"x" * 8193).status_code == 413
        assert (
            client.post(
                "/analyze", json={"source": "private", "question": "订单"}
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/analyze",
                json={"source": "retail_gold", "question": "请展示订单的所有字段"},
            ).status_code
            == 403
        )


def test_api_reports_verified_analytics_and_connects_logs(caplog):
    with (
        TestClient(create_app()) as client,
        caplog.at_level(logging.INFO, logger="datapilot.audit"),
    ):
        request = {"source": "retail_gold", "question": "最近三个完整月净营收"}
        response = client.post("/analyze", json=request)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["result"]["total"] == "380.00 CNY"
    assert data["date_start"] == "2025-02-01" and data["knowledge"]
    entries = [json.loads(record.message) for record in caplog.records]
    events = [entry for entry in entries if entry["request_id"] == data["request_id"]]
    assert {item.query_id for item in response_model(data)} == {
        event["query_id"] for event in events if event["event"] == "query_result"
    }
    assert data["agent_run_id"] == events[-1]["agent_run_id"]
    assert request["question"] not in caplog.text


def response_model(data):
    from datapilot.api import AnalysisOutput

    return AnalysisOutput.model_validate(data).evidence


def test_cancel_and_concurrency_are_wired_to_service():
    class BlockingService(ApplicationService):
        entered = Event()

        def analyze(self, _source, _question, _reference, *, control, **_options):
            self.entered.set()
            if not control.stopped.wait(timeout=3):
                raise AssertionError("Cancellation signal was not propagated.")
            control.check()

    service = BlockingService(Path("tests/fixtures"))
    request = {
        "source": "retail_gold",
        "question": "最近三个完整月净营收",
        "as_of": date(2025, 5, 15).isoformat(),
    }
    request_id = "a" * 32
    with (
        TestClient(create_app(service, max_active=1)) as client,
        ThreadPoolExecutor(1) as pool,
    ):
        pending = pool.submit(
            client.post, "/analyze", json=request, headers={"X-Request-ID": request_id}
        )
        assert service.entered.wait(2)
        assert client.post("/analyze", json=request).status_code == 429
        assert client.post(f"/analyses/{request_id}/cancel").status_code == 200
        assert pending.result(timeout=4).json()["error"]["code"] == "query_cancelled"


def test_analysis_timeout_signals_cancellation_before_releasing_slot():
    class DelayedService(ApplicationService):
        stopped = Event()

        def analyze(self, _source, _question, _reference, *, control, **_options):
            assert control.stopped.wait(2)
            self.stopped.set()
            control.check()

    service = DelayedService()
    with TestClient(create_app(service, timeout_s=0.05)) as client:
        result = client.post(
            "/analyze", json={"source": "retail_gold", "question": "净营收"}
        )
        assert result.status_code == 504
        assert service.stopped.wait(2)
        assert result.json()["error"]["code"] == "analysis_timeout"


def test_api_clickhouse_real_binding(monkeypatch):
    import os

    instance = os.getenv("DATAPILOT_CLICKHOUSE_TEST_INSTANCE")
    if not instance:
        pytest.skip("Real ClickHouse instance not configured.")
    monkeypatch.setenv("DATAPILOT_CLICKHOUSE_INSTANCE", instance)
    monkeypatch.setenv(
        "DATAPILOT_CLICKHOUSE_RETAIL_GOLD_DB",
        os.environ["DATAPILOT_CLICKHOUSE_TEST_GOLD_DB"],
    )
    with TestClient(create_app()) as client:
        data = client.post(
            "/analyze",
            json={
                "source": "retail_gold",
                "question": "最近三个完整月净营收",
                "engine": "clickhouse",
            },
        )
        assert data.status_code == 200, data.text
        assert data.json()["result"]["total"] == "380.00 CNY"
        assert data.json()["engine"] == "clickhouse"
