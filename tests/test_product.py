"""Exercise the product boundary with local engines and an offline wire transport."""

import json
from datetime import date
from hashlib import sha256
from pathlib import Path

import httpx
import pytest

from datapilot import product
from datapilot.data.nyc_taxi import SOURCE_ID
from datapilot.jobs import JobSpec, Scheduler
from datapilot.llm.models import ModelError
from datapilot.llm.product_budget import ProductLedger
from datapilot.p5_evaluation import adapter
from datapilot.product import LIVE_EXAMPLES, NYC_END, NYC_QUESTIONS, ProductError
from datapilot.service import ApplicationService

FIXTURES = Path(__file__).parent / "fixtures"


def test_real_model_rejects_unapproved_context_before_provider(monkeypatch, tmp_path):
    for filename in ("manifest.json", "trips.csv", "expected.json"):
        path = tmp_path / "sample" / filename
        path.parent.mkdir(exist_ok=True)
        path.touch()

    def unreachable(*_args, **_kwargs):
        pytest.fail("An unapproved question reached the provider.")

    monkeypatch.setattr(product, "adapter", unreachable)
    service = ApplicationService(nyc_sample=tmp_path, enable_deepseek=True)
    for source, question, reference in (
        (SOURCE_ID, NYC_QUESTIONS["count"][0], None),
        ("retail_gold", LIVE_EXAMPLES["retail_gold"] + " NYC 私人数据", None),
        ("retail_gold", LIVE_EXAMPLES["retail_gold"], date(2026, 1, 1)),
    ):
        with pytest.raises(ProductError, match="只能本地") as error:
            service.product_analyze(source, question, reference, mode="deepseek")
        assert error.value.http_status == 403
    with pytest.raises(ProductError, match="只能本地"):
        ApplicationService().product_analyze(
            "retail_gold", LIVE_EXAMPLES["retail_gold"], mode="deepseek"
        )


@pytest.mark.parametrize("failure", [False, True])
def test_paid_product_wire_and_engine(tmp_path, monkeypatch, failure):
    path = tmp_path / "budget.sqlite"
    with ProductLedger(path) as ledger:
        with pytest.raises(ModelError):
            ledger.check_history()
    monkeypatch.setattr(ProductLedger, "check_history", lambda self: None)
    monkeypatch.setattr(product, "PRODUCT_LEDGER", path)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "offline-test-placeholder")
    calls = []

    def respond(request):
        calls.append(json.loads(request.content))
        body = calls[-1]
        assert str(request.url) == "https://api.deepseek.com/chat/completions"
        assert body["thinking"] == {"type": "disabled"}
        assert body["model"] == "deepseek-flash" and body["max_tokens"] == 512
        assert "NYC" not in request.content.decode() and len(request.content) <= 8192
        if failure:
            return httpx.Response(401, json={"error": {"message": "opaque"}})
        plan = {
            "metric": "net_revenue",
            "kind": "total",
            "target_window": {"start": "2025-02-01", "end": "2025-05-01"},
            "dimension": None,
            "compare": None,
        }
        return httpx.Response(
            200,
            json={
                "id": "offline-product",
                "model": "deepseek-flash",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "tool_calls": [
                                {
                                    "id": "call_product",
                                    "type": "function",
                                    "function": {
                                        "name": "analyze",
                                        "arguments": json.dumps(plan),
                                    },
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 20,
                    "total_tokens": 120,
                },
            },
        )

    monkeypatch.setattr(
        product,
        "adapter",
        lambda settings, ledger: adapter(
            settings, ledger, httpx.MockTransport(respond)
        ),
    )
    service = ApplicationService(FIXTURES, enable_deepseek=True)
    if failure:
        with pytest.raises(ProductError) as error:
            service.product_analyze(
                "retail_gold", LIVE_EXAMPLES["retail_gold"], mode="deepseek"
            )
        assert error.value.code == "provider_error"
        with pytest.raises(ProductError) as blocked:
            service.product_analyze(
                "retail_gold", LIVE_EXAMPLES["retail_gold"], mode="deepseek"
            )
        assert blocked.value.code == "model_budget"
    else:
        report = service.product_analyze(
            "retail_gold", LIVE_EXAMPLES["retail_gold"], mode="deepseek"
        )
        assert (
            report.result == {"total": "380.00 CNY"}
            and report.usage["output_tokens"] == 20
        )
        assert report.evidence and all(
            item.query_id in report.markdown() and len(item.sql_sha256) == 64
            for item in report.evidence
        )
    with ProductLedger(path) as ledger:
        assert len(calls) == ledger.usage()["stage_attempts"]["product"] == 1


def test_product_cap_and_partitions(tmp_path):
    with ProductLedger(tmp_path / "budget.sqlite") as ledger:
        ledger.require_capacity("product", 8)
        with pytest.raises(ModelError):
            ledger.require_capacity("product", 9)
        with pytest.raises(ModelError):
            ledger.require_capacity("r1_v2_optimized", 1)
        ledger.db.executemany(
            "INSERT INTO requests(stage,trial,started_at,bytes,state,output) VALUES(?,?,?,?,?,?)",
            [("product", "prior", "", 100, "reported", 512)] * 8,
        )
        with pytest.raises(ModelError):
            ledger.require_capacity("product", 1)


def test_nyc_product_route_and_scheduler(tmp_path):
    fixture = tmp_path / "sample"
    fixture.mkdir()
    rows = b"sample_row,pickup_date,fare_cents,total_cents\n1,2025-01-01,1000,1200\n"
    (fixture / "trips.csv").write_bytes(rows)
    metadata = json.dumps(
        {
            "source_id": SOURCE_ID,
            "synthetic": False,
            "sample_sha256": sha256(rows).hexdigest(),
        }
    )
    (fixture / "manifest.json").write_text(metadata)
    (fixture / "expected.json").write_text(metadata)
    service = ApplicationService(nyc_sample=tmp_path)
    assert SOURCE_ID in service.sources()
    result = service.product_analyze(
        SOURCE_ID, NYC_QUESTIONS["recorded_charge"][0], NYC_END
    )
    assert result.result == {"total": "12.00 USD"} and result.evidence
    with pytest.raises(ProductError) as unsupported:
        service.product_analyze(SOURCE_ID, NYC_QUESTIONS["platform_net_income"][0])
    assert unsupported.value.code == "no_answer"
    scheduler = Scheduler(tmp_path / "reports", service)
    spec = JobSpec(job_id="nyc_sample", source_id=SOURCE_ID, metrics=("count",))
    run = scheduler.run(spec, NYC_END)
    assert run["status"] == "completed", scheduler.status()
    assert scheduler.run(spec, NYC_END)["duplicate"]
    payload = json.loads(
        (tmp_path / "reports" / run["run_id"] / "report.json").read_text()
    )
    [metric] = payload["metrics"]
    assert metric["values"] == {"total": "1"}
    assert metric["evidence"][0]["snapshot_id"] == result.evidence[0].snapshot_id
