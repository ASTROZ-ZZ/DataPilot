import sqlite3

import pytest
from test_studio import table

from datapilot.studio.metrics import save_metric
from datapilot.studio.operators import OperatorRequest, run_operator
from datapilot.studio.specs import MetricSpec, SourceSpec, StudioError
from datapilot.studio.store import StudioStore


@pytest.fixture(scope="module")
def workspace(tmp_path_factory):
    store = StudioStore(tmp_path_factory.mktemp("operators"))
    events = table(
        store,
        "activity",
        "No,Member,Day,Action,Group,Amount\n"
        "1,a,2025-01-01,visit,web,5\n2,a,2025-01-03,buy,web,8\n3,a,2025-01-08,return,web,2\n"
        "4,b,2025-01-01,visit,store,4\n5,b,2025-01-01,buy,store,1\n"
        "6,a,2025-02-01,visit,web,4\n7,c,2025-02-01,visit,store,3\n8,c,2025-02-03,buy,store,9\n"
        "9,c,2025-02-08,return,store,2\n10,a,2025-02-03,buy,web,1\n11,a,2025-02-04,buy,web,1\n",
        [
            ("id", "integer"),
            ("member", "text"),
            ("day", "date"),
            ("action", "text"),
            ("channel", "text"),
            ("amount", "integer"),
        ],
        ("id",),
    )
    spec = SourceSpec.model_validate(
        {"source_id": "custom_events", "label": "Events", "tables": [events]}
    )
    snap = store.publish(spec)
    for name, value in (
        ("total", {"op": "sum", "field": "activity.amount"}),
        ("active", {"op": "count_distinct", "field": "activity.member"}),
    ):
        save_metric(
            store,
            spec.source_id,
            MetricSpec.model_validate(
                {
                    "id": name,
                    "label": name,
                    "description": "test definition",
                    "fact": "activity",
                    "time": "activity.day",
                    "dimensions": ["activity.channel", "activity.action"],
                    "value": value,
                }
            ),
        )
    return store, snap


def request(workspace, kind, *, start="2025-02-01", end="2025-03-01", **params):
    store, snapshot = workspace
    body = {
        "kind": kind,
        "source": "custom_events",
        "snapshot": snapshot.id,
        "metric": "total",
        "window": {"start": start, "end": end},
    }
    return run_operator(store, OperatorRequest.model_validate(body | params))


@pytest.mark.parametrize(
    "grain, expected",
    [("day", ["7", "10", "1", "2"]), ("week", ["7", "13"]), ("month", ["20"])],
)
def test_date_grains(workspace, grain, expected):
    result = request(workspace, "trend", grain=grain)
    assert [row["value"] for row in result["rows"]] == expected
    assert result["evidence"][0]["query_id"]


def test_profile_breakdown_and_independent_sqlite(workspace):
    result = request(
        workspace, "breakdown", dimensions=["activity.channel", "activity.action"]
    )
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE gold(c TEXT, a TEXT, v INTEGER)")
        db.executemany(
            "INSERT INTO gold VALUES(?,?,?)",
            [
                ("web", "visit", 4),
                ("store", "visit", 3),
                ("store", "buy", 9),
                ("store", "return", 2),
                ("web", "buy", 1),
                ("web", "buy", 1),
            ],
        )
        expected = {
            (group, bucket): str(total)
            for group, bucket, total in db.execute(
                "SELECT c,a,SUM(v) FROM gold GROUP BY c,a"
            )
        }
    assert {tuple(row["key"]): row["value"] for row in result["rows"]} == expected
    profile = request(workspace, "profile", profile="activity.amount")["rows"][0]
    assert (
        profile["rows"],
        profile["minimum"],
        profile["maximum"],
        profile["mean"],
    ) == (6, 1, 9, "10/3")


@pytest.mark.parametrize(
    "kind, expected",
    [("top", "store"), ("bottom", "web"), ("rank", "store"), ("pareto", "store")],
)
def test_rank_operators(workspace, kind, expected):
    result = request(workspace, kind, dimensions=["activity.channel"])
    assert result["rows"][0]["key"] == [expected]
    if kind == "pareto":
        assert result["rows"][-1]["cumulative_percent"] == "100"
        with pytest.raises(StudioError, match="additive"):
            request(
                workspace, "pareto", metric="active", dimensions=["activity.channel"]
            )


def test_compare_contribution_and_anomaly(workspace):
    delta = request(workspace, "compare")["rows"][0]
    assert delta["baseline"] == "20" and delta["value"] == "20"
    relative = request(workspace, "contribution", dimensions=["activity.channel"])
    assert {row["key"][0]: row["value"] for row in relative["rows"]} == {
        "store": "9",
        "web": "-9",
    }
    assert len(relative["evidence"]) == 4
    assert (
        request(workspace, "anomaly", minimum_observations=6)["status"]
        == "insufficient_data"
    )


def test_ordered_funnel_and_right_censor(workspace):
    event = {
        "fact": "activity",
        "entity": "activity.member",
        "time": "activity.day",
        "event": "activity.action",
        "steps": ["visit", "buy"],
    }
    feb = request(workspace, "funnel", event=event)
    assert [row["count"] for row in feb["rows"]] == [2, 2]
    jan = request(
        workspace, "funnel", event=event, start="2025-01-01", end="2025-02-01"
    )
    assert [row["count"] for row in jan["rows"]] == [2, 1]
    retention = request(
        workspace,
        "retention",
        start="2025-01-01",
        end="2025-02-05",
        event=event
        | {
            "steps": ["visit", "return"],
            "observed_end": {"start": "2025-01-01", "end": "2025-02-05"},
        },
    )["rows"]
    assert [(row["entered"], row["retained"], row["value"]) for row in retention] == [
        (2, 1, "50"),
        (1, 0, None),
    ]


def test_year_over_year_reports_missing_basis(workspace):
    candidate = request(workspace, "compare", comparison="yoy")
    assert candidate["comparison_window"] == {
        "start": "2024-02-01",
        "end": "2024-03-01",
    }
    assert candidate["status"] == "insufficient_data"
    assert candidate["rows"][0]["value"] == "20"
    assert candidate["rows"][0]["baseline"] is None
    assert len(candidate["evidence"]) == 2


def test_dense_ties_are_stable():
    from fractions import Fraction

    from datapilot.studio.operators import _rank

    observed = _rank(
        [
            (("z",), Fraction(8)),
            (("lower",), Fraction(1)),
            (("a",), Fraction(8)),
        ],
        "rank",
        3,
    )
    assert [(item["key"][0], item["rank"]) for item in observed] == [
        ("a", 1),
        ("z", 1),
        ("lower", 2),
    ]
