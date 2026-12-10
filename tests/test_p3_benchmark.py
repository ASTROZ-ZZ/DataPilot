from io import StringIO

from datapilot.benchmark import _sample, summarize


def test_summary_retains_failures_in_denominator_and_skips_warmup():
    groups = summarize(
        [
            {
                "scale": "100k",
                "mode": "engine",
                "backend": "duckdb",
                "workload": "kpi",
                "sample": sample,
                **values,
            }
            for sample, values in enumerate(
                [
                    {"status": "ok", "result": [[[], 100, None]], "elapsed_ms": 20},
                    {
                        "status": "ok",
                        "result": [[[], 100, None]],
                        "elapsed_ms": 10,
                        "evidence_valid": True,
                    },
                    {"status": "failed", "elapsed_ms": 100},
                ]
            )
        ],
        {},
    )
    assert len(groups) == 1
    group = groups[0]
    assert group["samples"] == 2 and group["warmups"] == 1
    assert group["passed"] == group["matched"] == group["evidence_valid"] == 1
    assert group["first_ms"] == 20
    assert group["p50_ms"] == group["p95_ms"] == 10


def test_runner_reuses_recorded_samples():
    sample = ("100k", "engine", "duckdb", "kpi", 1)
    output = StringIO()

    def fail():
        raise AssertionError("A recorded sample must not be rerun.")

    _sample(output, {sample}, sample, fail)
    assert output.getvalue() == ""
