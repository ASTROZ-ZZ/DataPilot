import json

import pytest
from test_studio_operators import workspace  # noqa: F401

from datapilot.llm.models import ScriptedModel, ToolCall
from datapilot.studio.dashboard import (
    DashboardComponent,
    DashboardSpec,
    Link,
    load_dashboard,
    propose_dashboard,
    render_dashboard,
    save_dashboard,
)
from datapilot.studio.operators import OperatorRequest
from datapilot.studio.specs import Filter, StudioError, WindowSpec


def board(studio):
    _, snapshot = studio
    window = WindowSpec.model_validate({"start": "2025-02-01", "end": "2025-03-01"})
    base = dict(
        source=snapshot.definition.source_id,
        snapshot=snapshot.id,
        window=window,
        metric="active",
        metric_version=1,
    )
    return DashboardSpec.model_validate(
        {
            "id": "custom_board",
            "title": "Unique users",
            "source": base["source"],
            "snapshot": snapshot.id,
            "window": window,
            "components": [
                DashboardComponent(
                    id="users",
                    title="Users",
                    chart="kpi",
                    query=OperatorRequest(kind="kpi", **base),
                ),
                DashboardComponent(
                    id="groups",
                    title="Channel",
                    chart="bar",
                    query=OperatorRequest(
                        kind="breakdown", dimensions=("activity.channel",), **base
                    ),
                ),
            ],
            "links": [Link(origin="groups", targets=("users",))],
        }
    )


def test_dashboard_link_recomputes_nonadditive_metric_and_preserves_version(
    request,
):
    workspace_fixture = request.getfixturevalue("workspace")
    store, _ = workspace_fixture
    spec = board(workspace_fixture)
    assert save_dashboard(store, spec) == 1
    version, restored = load_dashboard(store, "custom_board", 1)
    assert version == 1 and restored == spec
    initial = render_dashboard(store, spec)["components"][0]["data"]
    assert initial["rows"][0]["value"] == "2"
    filtered = render_dashboard(
        store,
        spec,
        selection=("groups", Filter(field="activity.channel", value="store")),
    )["components"][0]["data"]
    assert filtered["rows"][0]["value"] == "1"
    assert filtered["evidence"][0]["query_id"] != initial["evidence"][0]["query_id"]
    assert filtered["evidence"][0]["sql_sha256"] != initial["evidence"][0]["sql_sha256"]


def test_proposed_dashboard_does_not_trust_model_metric_ids(request):
    workspace_fixture = request.getfixturevalue("workspace")
    store, snap = workspace_fixture
    window = board(workspace_fixture).window

    def model(name):
        return ScriptedModel(
            [
                ToolCall(
                    "design_board",
                    json.dumps(
                        {
                            "title": "Test",
                            "components": [
                                {
                                    "title": "a",
                                    "kind": "kpi",
                                    "chart": "kpi",
                                    "metric": name,
                                },
                                {
                                    "title": "b",
                                    "kind": "trend",
                                    "chart": "line",
                                    "metric": name,
                                },
                            ],
                        }
                    ),
                )
            ]
        )

    spec = propose_dashboard(
        store,
        snap.definition.source_id,
        window,
        "Build a board",
        model("active"),
        reportable={"active"},
    )
    assert len(spec.components) == 2 and spec.components[0].query.metric_version == 1
    assert all(
        item["data"]["evidence"] for item in render_dashboard(store, spec)["components"]
    )
    with pytest.raises(StudioError, match="outside"):
        propose_dashboard(
            store,
            snap.definition.source_id,
            window,
            "Build a board",
            model("total"),
            reportable={"active"},
        )
