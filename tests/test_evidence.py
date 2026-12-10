from dataclasses import replace
from fractions import Fraction

import pytest
from test_business_analysis import study

from datapilot.semantic.evidence import EvidenceRun, format_value, markdown_report
from datapilot.semantic.registry import SemanticError, load_registry


@pytest.fixture(scope="module")
def verified(retail_engine):
    run = EvidenceRun(retail_engine, load_registry(), study(dimension="channel"))
    return run, run.verify(run.analysis())


def test_real_results_reconcile_in_traceable_report(verified):
    _, report = verified
    total = report.claims[0]
    assert total.kind == "verified_fact" and total.display == "380.00 CNY"
    assert report.verify_claim(total, "380.00 CNY")
    derived = next(
        claim for claim in report.claims if claim.key == ("contribution", "store")
    )
    assert derived.kind == "deterministic" and derived.value == -60
    assert len(derived.query_ids) == 4
    output = markdown_report(report)
    assert report.evidence_id in output and all(q in output for q in derived.query_ids)
    assert "执行指纹" in output and "SELECT SUM" not in output


def test_incorrect_values_units_and_rounding_are_rejected(verified):
    _, report = verified
    total = report.claims[0]
    assert not report.verify_claim(replace(total, value=Fraction(560)), "560.00 CNY")
    assert not report.verify_claim(replace(total, unit="USD"), "380.00 USD")
    assert not report.verify_claim(replace(total, query_ids=("a" * 32,)), "380.00 CNY")
    assert not report.verify_claim(total, "380.01 CNY")
    with pytest.raises(SemanticError, match="conflicting"):
        markdown_report(replace(report, claims=(replace(total, value=Fraction(560)),)))
    assert format_value(Fraction(1, 8), "percent") == "0.13%"
    assert format_value(Fraction(-1, 200), "CNY") == "-0.01 CNY"


def test_missing_and_conflicting_analysis_is_rejected(verified):
    run, report = verified
    candidate = report.analysis
    with pytest.raises(SemanticError, match="conflicts"):
        run.verify(replace(candidate, components=candidate.components[:-1]))
    with pytest.raises(SemanticError, match="conflicts"):
        run.verify(replace(candidate, total=Fraction(560)))
    shifted = candidate.study.plan.window.model_copy(
        update={"start": candidate.study.plan.window.end}
    )
    with pytest.raises(SemanticError, match="conflicts"):
        run.verify(
            replace(
                candidate,
                study=candidate.study.model_copy(
                    update={
                        "plan": candidate.study.plan.model_copy(
                            update={"window": shifted}
                        )
                    }
                ),
            )
        )


def test_historical_evidence_is_not_reusable(retail_engine, verified):
    run, report = verified
    older = EvidenceRun(
        retail_engine, load_registry(), study(comparison="none")
    ).analysis()
    assert older.total == report.analysis.total
    with pytest.raises(SemanticError, match="outside this run"):
        run.verify(older)
