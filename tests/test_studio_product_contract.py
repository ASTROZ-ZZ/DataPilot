import json
from pathlib import Path

import pytest
from pydantic import ValidationError
from test_studio_completion import plan, report, run, segment, studio  # noqa: F401
from test_studio_operators import workspace  # noqa: F401
from test_studio_workflow import call

from datapilot.studio.contract_feedback import validation_feedback
from datapilot.studio.workflow import InitialPlan

HISTORY = (
    Path(__file__).resolve().parents[1] / "benchmarks/p5_studio/closeout-results.json"
)
CASES = json.loads(HISTORY.read_text())["closeout"]


@pytest.mark.parametrize("case_id", CASES)
def test_replay_recorded_failure_shapes(case_id):
    # Historical payload values were not retained. Replay the exact recorded offending
    # paths in each wire attempt using independent, known-valid execution values.
    for turn in CASES[case_id]["turns"]:
        root = json.loads(plan().arguments)
        shapes = [
            item["field"].split(".")
            for item in turn["invalid_fields"]
            if item["type"] == "extra_forbidden"
        ]
        while len(root["requirements"]) <= max(int(path[1]) for path in shapes):
            root["requirements"].append({"kind": "kpi", "metric": "total"})
        for field, index, attribute in shapes:
            assert field == "requirements" and attribute in {"title", "reason"}
            root["requirements"][int(index)][attribute] = "脱敏展示说明"
        decoded = InitialPlan.model_validate(root)
        assert all(
            not {"title", "reason"} & item.executable().model_dump().keys()
            for item in decoded.requirements
        )


def test_metadata_does_not_block_guarded_sql(request):
    body = json.loads(plan().arguments)
    body["requirements"][0]["reason"] = "查总体"
    body["requirements"][1]["title"] = "渠道比较"
    result = run(
        request.getfixturevalue("studio"), call("plan", **body), segment, report()
    )
    assert result["report_status"] == "complete" and result["query_calls"] == 6
    assert result["facts"][0]["query_ids"]
    assert "查总体" not in json.dumps(result["requirements"], ensure_ascii=False)


def test_feedback_is_bounded_and_schema_based(request):
    body = json.loads(plan().arguments)
    body["requirements"][0]["kind"] = "SENSITIVE_ARBITRARY_VALUE"
    del body["requirements"][1]["kind"]
    body["requirements"][1]["dimensions"] = "SENSITIVE_ARBITRARY_VALUE"
    body["X_SECRET_USER_KEY"] = "private raw text"

    def retry(context):
        feedback = json.loads(context.feedback)
        errors = {info["field"]: info for info in feedback["errors"]}
        assert errors["requirements[0].kind"]["type"] == "literal_error"
        assert "compare" in errors["requirements[0].kind"]["values"]
        assert errors["requirements[1].kind"]["required"] == ["kind"]
        assert errors["requirements[1].dimensions"]["expected"] == "array"
        assert "SENSITIVE_ARBITRARY_VALUE" not in context.feedback
        assert "X_SECRET_USER_KEY" not in context.feedback
        return plan()

    result = run(
        request.getfixturevalue("studio"),
        call("plan", **body),
        retry,
        segment,
        report(),
    )
    assert result["status"] == "completed"


@pytest.mark.parametrize("field", ["budget", "window", "sql", "source_id"])
def test_forbidden_host_controls_are_not_repaired(request, field):
    body = json.loads(plan().arguments)
    body["requirements"][0][field] = "host-only"
    result = run(request.getfixturevalue("studio"), call("plan", **body))
    assert result["stop_reason"] == "permission_denied"
    assert result["model_calls"] == 1 and not result["query_calls"]


def test_bad_display_metadata_type_not_coerced():
    body = json.loads(plan().arguments)
    body["requirements"][0]["title"] = {"malicious": "not a label"}
    with pytest.raises(ValidationError) as exc:
        InitialPlan.model_validate(body)
    errors, protected = validation_feedback(exc.value, InitialPlan.model_json_schema())
    assert errors[0]["field"].startswith("requirements[0].title")
    assert not protected
