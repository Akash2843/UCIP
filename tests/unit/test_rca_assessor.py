"""Unit tests — engines/rca/assessor.py (RCAAssessor) and engines/rca/
findings.py (RootCauseFinding/RootCauseAssessment dataclass contracts).
"""
from __future__ import annotations

import pytest

from engines.rca.assessor import RCAAssessor
from engines.rca.correlators import Correlation, correlate_site_behavioral_regression
from engines.rca.findings import (
    ALL_CATEGORIES,
    CONFIDENCE_PLAUSIBLE,
    CONFIDENCE_STRONG,
    RootCauseAssessment,
    RootCauseFinding,
)


# ── Report-dict builders (same shape as test_rca_evidence.py) ───────────────
def _module(status="PASS", checks=None):
    return {"status": status, "duration_s": 0.1, "checks": checks or [],
            "js_errors": [], "error": None}


def _variant(name, modules=None, status="PASS", synthetic=False):
    return {"variant": name, "browser_id": 0, "synthetic": synthetic,
            "status": status, "duration_s": 1.0, "start": "2026-01-01T00:00:00",
            "end": "2026-01-01T00:00:01", "error": None, "js_errors": [],
            "modules": modules or {}}


def _regression(capability_kind, variant, verdict, confidence=0.9):
    return {"capability_kind": capability_kind, "variant": variant,
            "selected_value": "X", "confidence_result": {
                "verdict": verdict, "confidence": confidence, "reasoning": "detail"}}


def _ai_finding(detector, variant="", module_kind=""):
    return {"detector": detector, "severity": "notice", "confidence": 0.5,
            "summary": "s", "reasoning": "r", "variant": variant,
            "module_kind": module_kind, "evidence_refs": []}


def _report(variants, regressions=None, ai_findings=None):
    return {
        "variants": variants,
        "functional_outcome": {
            "regression_intelligence": {"evaluable": True, "regressions": regressions or []},
        },
        "ai_assessment": {"findings": ai_findings or []},
    }


# ── RootCauseFinding / RootCauseAssessment contracts ─────────────────────────
def test_root_cause_finding_requires_at_least_one_evidence_ref():
    with pytest.raises(ValueError):
        RootCauseFinding(effect_ref="e", category="c", confidence_tier=CONFIDENCE_PLAUSIBLE, evidence_refs=[])


def test_root_cause_finding_to_dict_shape():
    f = RootCauseFinding(effect_ref="e", category="c", confidence_tier=CONFIDENCE_PLAUSIBLE,
                         contributing_correlators=["x"], evidence_refs=["ref1"], reasoning=["why"])
    d = f.to_dict()
    for key in ("effect_ref", "category", "confidence_tier", "contributing_correlators",
                "evidence_refs", "reasoning"):
        assert key in d


def test_root_cause_assessment_to_dict_shape():
    a = RootCauseAssessment(
        findings=[RootCauseFinding(effect_ref="e", category="c", confidence_tier=CONFIDENCE_PLAUSIBLE,
                                    evidence_refs=["r"])],
        unclassified_effects=["e2"], correlators_run=["a", "b"], correlators_failed=[],
    )
    d = a.to_dict()
    assert d["finding_count"] == 1
    assert d["unclassified_count"] == 1
    assert d["unclassified_effects"] == ["e2"]
    assert len(d["findings"]) == 1


def test_all_categories_contains_exactly_eight_closed_categories_no_duplicates():
    assert len(ALL_CATEGORIES) == 8
    assert len(set(ALL_CATEGORIES)) == 8


# ── RCAAssessor.assess() — real correlators ──────────────────────────────────
def test_assess_never_raises_on_malformed_report():
    assessment = RCAAssessor().assess(None)
    assert assessment.findings == []
    assert assessment.unclassified_effects == []
    assert assessment.correlators_failed == []


def test_assess_classifies_a_confirmed_regression():
    report = _report([_variant("Red")], regressions=[_regression("colors", "Red", "defect_confirmed")])
    assessment = RCAAssessor().assess(report)
    assert len(assessment.findings) == 1
    assert assessment.findings[0].category == "site_behavioral_regression"
    assert assessment.findings[0].confidence_tier == CONFIDENCE_PLAUSIBLE


def test_assess_records_unclassified_effects_with_no_matching_correlator():
    report = _report([_variant("Red", modules={
        "colors": _module("FAIL", checks=[{"name": "c1", "status": "FAIL"}]),
    })])
    assessment = RCAAssessor().assess(report)
    assert assessment.findings == []
    assert assessment.unclassified_effects == ["variant=Red module=colors check=c1"]


def test_assess_correlators_run_is_empty_when_there_are_no_effects():
    """Documents real, slightly non-obvious behavior: correlators are only
    invoked against enumerated effects, so a report with nothing to
    explain never runs any correlator at all."""
    report = _report([_variant("Red", modules={
        "dom_baseline": _module("PASS", checks=[{"name": "ready", "status": "PASS"}]),
    })])
    assessment = RCAAssessor().assess(report)
    assert assessment.correlators_run == []
    assert assessment.findings == []
    assert assessment.unclassified_effects == []


def test_assess_real_correlators_never_reach_strong_today():
    """Documents the current, honest state: with exactly one correlator
    shipped per category, "strong" is structurally unreachable using the
    real CORRELATORS list — not a bug, see assessor.py's own docstring."""
    report = _report(
        [_variant("Red", modules={
            "webgl_runtime": _module("FAIL", checks=[{"name": "context_not_lost", "status": "FAIL"}]),
        })],
        regressions=[_regression("colors", "Red", "defect_confirmed")],
        ai_findings=[_ai_finding("detect_dom_webgl_contradiction", variant="Red", module_kind="webgl_runtime")],
    )
    assessment = RCAAssessor().assess(report)
    assert assessment.findings
    assert all(f.confidence_tier == CONFIDENCE_PLAUSIBLE for f in assessment.findings)


# ── RCAAssessor.assess() — fault isolation & confidence model (synthetic) ────
def test_assess_isolates_one_failing_correlator(monkeypatch):
    def _boom(ctx):
        raise RuntimeError("synthetic correlator failure")

    monkeypatch.setattr("engines.rca.assessor.CORRELATORS", [correlate_site_behavioral_regression, _boom])
    report = _report([_variant("Red")], regressions=[_regression("colors", "Red", "defect_confirmed")])
    assessment = RCAAssessor().assess(report)
    assert "_boom" in assessment.correlators_failed
    assert "correlate_site_behavioral_regression" in assessment.correlators_run
    assert len(assessment.findings) == 1


def test_assess_reports_all_firing_categories_never_collapses_to_one(monkeypatch):
    """Direct proof of the "never collapse multiple real causes to one"
    principle (docs/RCA_ARCHITECTURE_PROPOSAL.md Sec 4 Stage 4)."""
    def _correlator_a(ctx):
        return Correlation(category="category_a", evidence_refs=["ref_a"], reasoning="a")

    def _correlator_b(ctx):
        return Correlation(category="category_b", evidence_refs=["ref_b"], reasoning="b")

    monkeypatch.setattr("engines.rca.assessor.CORRELATORS", [_correlator_a, _correlator_b])
    report = _report([_variant("Red", modules={
        "colors": _module("FAIL", checks=[{"name": "c1", "status": "FAIL"}]),
    })])
    assessment = RCAAssessor().assess(report)
    categories = {f.category for f in assessment.findings}
    assert categories == {"category_a", "category_b"}


def test_assess_confidence_reaches_strong_only_with_two_distinct_correlators(monkeypatch):
    """Proves the hardened confidence model actually works end-to-end: 2
    DIFFERENT correlators agreeing on the SAME category promotes to
    "strong" — a scenario that cannot occur yet with the 4 real,
    one-per-category shipped correlators, so it must be exercised with
    synthetic ones."""
    def _correlator_a(ctx):
        return Correlation(category="shared_category", evidence_refs=["ref_a"], reasoning="a")

    def _correlator_b(ctx):
        return Correlation(category="shared_category", evidence_refs=["ref_b"], reasoning="b")

    monkeypatch.setattr("engines.rca.assessor.CORRELATORS", [_correlator_a, _correlator_b])
    report = _report([_variant("Red", modules={
        "colors": _module("FAIL", checks=[{"name": "c1", "status": "FAIL"}]),
    })])
    assessment = RCAAssessor().assess(report)
    assert len(assessment.findings) == 1
    assert assessment.findings[0].confidence_tier == CONFIDENCE_STRONG
    assert set(assessment.findings[0].contributing_correlators) == {"_correlator_a", "_correlator_b"}
    assert set(assessment.findings[0].evidence_refs) == {"ref_a", "ref_b"}


def test_assess_confidence_stays_plausible_with_one_correlator(monkeypatch):
    def _correlator_a(ctx):
        return Correlation(category="shared_category", evidence_refs=["ref_a"], reasoning="a")

    monkeypatch.setattr("engines.rca.assessor.CORRELATORS", [_correlator_a])
    report = _report([_variant("Red", modules={
        "colors": _module("FAIL", checks=[{"name": "c1", "status": "FAIL"}]),
    })])
    assessment = RCAAssessor().assess(report)
    assert assessment.findings[0].confidence_tier == CONFIDENCE_PLAUSIBLE
