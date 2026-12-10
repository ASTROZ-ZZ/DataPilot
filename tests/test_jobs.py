import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from threading import Event

from datapilot.jobs import JobSpec, Scheduler, due_date
from datapilot.service import ApplicationService


def job(**config):
    return JobSpec(
        job_id="retail_daily",
        source_id="retail_gold",
        metrics=("net_revenue",),
        dimension="channel",
        **config,
    )


def test_job_due_clock_respects_cadence_and_timezone():
    monday_bj = datetime(2025, 5, 5, 1, tzinfo=UTC)
    assert due_date(job(cadence="weekly"), monday_bj) == date(2025, 5, 5)
    assert due_date(job(cadence="monthly"), monday_bj) is None
    assert due_date(
        job(cadence="monthly"), datetime(2025, 5, 1, 1, tzinfo=UTC)
    ) == date(2025, 5, 1)
    assert due_date(job(), datetime(2025, 5, 5, 0, 59, tzinfo=UTC)) is None


def test_scheduler_publishes_verified_report_once(tmp_path):
    scheduler = Scheduler(tmp_path)
    specification = job(compare="mom")
    first = scheduler.run(specification, date(2025, 4, 15))
    assert first["status"] == "completed", scheduler.status()
    assert scheduler.run(specification, date(2025, 4, 15))["duplicate"]
    assert scheduler.run(job(compare="yoy"), date(2025, 4, 15))["status"] == "conflict"
    report_dir = tmp_path / first["run_id"]
    report = json.loads((report_dir / "report.json").read_text())
    metric = report["metrics"][0]
    direct = ApplicationService().analyze(
        "retail_gold", "最近一个完整月净营收", date(2025, 4, 15)
    )
    total = next(
        claim.display for claim in direct["report"].claims if claim.key == ("total",)
    )
    assert total == "140.00 CNY"
    assert (
        next(
            claim["display"] for claim in metric["claims"] if claim["field"] == "total"
        )
        == total
    )
    assert metric["knowledge"] and metric["evidence"]
    assert metric["anomaly"]["status"] == "threshold_exceeded"
    assert (report_dir / "alerts.json").is_file()
    assert "140.00 CNY" in (report_dir / "report.md").read_text()


def test_scheduler_retries_and_records_insufficient_baseline(tmp_path):
    class RetryService(ApplicationService):
        calls = 0

        def analyze_study(self, *args, **kwargs):
            self.calls += 1
            if self.calls == 1:
                raise OSError("Synthetic transient failure.")
            return super().analyze_study(*args, **kwargs)

    scheduler = Scheduler(tmp_path, RetryService())
    first = scheduler.tick(job(compare="yoy"), datetime(2025, 5, 15, 1, tzinfo=UTC))
    assert first["status"] == "completed", scheduler.status()
    stages = [event["event"] for event in scheduler.status()["events"]]
    assert stages == ["running", "retry_pending", "running", "completed"]
    report_dir = tmp_path / first["run_id"]
    report = json.loads((report_dir / "report.json").read_text())
    assert report["metrics"][0]["anomaly"]["status"] == "insufficient_data"
    assert not (report_dir / "alerts.json").exists()


def test_scheduler_excludes_concurrent_run_and_stops(tmp_path):
    class BlockingService(ApplicationService):
        entered = Event()

        def analyze_study(self, *_args, control, **_kwargs):
            self.entered.set()
            assert control.stopped.wait(4)
            control.check()

    service = BlockingService()
    scheduler = Scheduler(tmp_path, service)
    other = Scheduler(tmp_path, service)
    specification = job(compare="mom")
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(scheduler.run, specification, date(2025, 4, 15))
        assert service.entered.wait(2)
        assert other.run(specification, date(2025, 4, 15))["status"] == "busy"
        assert scheduler.stop()
        outcome = pending.result(timeout=5)
    assert outcome["status"] == "cancelled"
    assert not (tmp_path / outcome["run_id"]).exists()


def test_scheduler_deadline_leaves_no_report(tmp_path):
    class SlowService(ApplicationService):
        def analyze_study(self, *_args, control, **_kwargs):
            assert control.stopped.wait(3)
            control.check()

    scheduler = Scheduler(tmp_path, SlowService())
    outcome = scheduler.run(
        job(timeout_s=0.1, compare="mom", attempts=1), date(2025, 4, 15)
    )
    assert outcome["status"] == "failed" and outcome["error"] == "query_timeout"
    assert not (tmp_path / outcome["run_id"]).exists()
