from test_studio_operators import workspace  # noqa: F401

from datapilot.studio.completion import explicit_metrics


def test_registered_requirements_are_not_inferred_from_gold():
    catalog = {"buyers": {"label": "购买用户"}, "conversion": {"label": "购买转化率"}}
    assert explicit_metrics("比较购买用户与购买转化率", catalog) == set(catalog)
    assert explicit_metrics("购买用户下降怎么排查", catalog) == {"buyers"}
    assert explicit_metrics("想知道生意怎样", catalog) == set()


def test_host_required_metric_cannot_be_omitted_or_unauthorized(request):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parent))
    from test_studio_completion import plan
    from test_studio_workflow import analysis

    from datapilot.llm.models import ScriptedModel
    from datapilot.studio.completion import CompletionBudget
    from datapilot.studio.workflow import run_analysis

    fixture = request.getfixturevalue("workspace")
    store, _ = fixture
    req = analysis(fixture).model_copy(update={"required_metrics": ("active",)})
    result = run_analysis(
        store, req, ScriptedModel([plan()]), completion_budget=CompletionBudget(5)
    )
    assert result["query_calls"] == 0 and result["report_status"] != "complete"
