from datetime import date
from fractions import Fraction

import pytest
from test_semantic import REF, WINDOW

from datapilot.semantic.analytics import Study, analyze, compare_values, contributions
from datapilot.semantic.registry import QueryPlan, SemanticError, Window, load_registry


def study(metric="net_revenue", dimension=None, comparison="mom", window=WINDOW):
    return Study(
        plan=QueryPlan(metric=metric, window=window, as_of=REF),
        breakdown=dimension,
        compare=comparison,
    )


def test_retail_trend_comparison_and_contributions(retail_engine):
    analysis = analyze(retail_engine, load_registry(), study(dimension="channel"))
    assert analysis.total == 380
    assert analysis.trend == (
        ("2025-02-01", 100),
        ("2025-03-01", 140),
        ("2025-04-01", 140),
    )
    assert dict(analysis.breakdown) == {"online": 230, "partner": 90, "store": 60}
    assert analysis.comparison.change == 0
    assert analysis.comparison.percent == 0 and not analysis.comparison.anomaly
    assert {
        c.label: (c.change, c.presence, c.share) for c in analysis.contribution
    } == {
        "online": (-30, "both", None),
        "store": (-60, "removed", None),
        "partner": (90, "new", None),
    }
    assert len({result.raw.evidence.query_id for _, result in analysis.components}) == 7


def test_march_growth_and_anomaly_are_descriptive(retail_engine):
    window = Window(start=date(2025, 3, 1), end=date(2025, 4, 1))
    analysis = analyze(
        retail_engine, load_registry(), study(dimension="region", window=window)
    )
    assert analysis.comparison.current == 140 and analysis.comparison.baseline == 100
    assert analysis.comparison.change == 40 and analysis.comparison.percent == 40
    assert analysis.comparison.anomaly
    assert sum(item.change for item in analysis.contribution) == 40


def test_yoy_baseline_is_not_invented(retail_engine):
    analysis = analyze(retail_engine, load_registry(), study(comparison="yoy"))
    assert (
        analysis.comparison is None and "base_outside_coverage" in analysis.limitations
    )


def test_category_uses_line_grain(retail_engine):
    analysis = analyze(
        retail_engine, load_registry(), study("line_list_value", "category", "none")
    )
    assert analysis.breakdown
    assert sum(value for _, value in analysis.breakdown) == analysis.total
    with pytest.raises(SemanticError, match="incompatible"):
        analyze(
            retail_engine, load_registry(), study("net_revenue", "category", "none")
        )


def test_zero_negative_missing_and_reconciliation():
    assert compare_values(Fraction(10), Fraction(0)).percent is None
    assert compare_values(None, Fraction(20)).change is None
    decline = compare_values(Fraction(60), Fraction(100))
    assert decline.percent == -40 and decline.anomaly
    (value,) = contributions({}, {"old": Fraction(40)}, Fraction(-40))
    assert value.share == 100 and value.change == -40 and value.presence == "removed"
    with pytest.raises(SemanticError, match="reconcile"):
        contributions({"label": Fraction(100)}, {}, Fraction(80))
