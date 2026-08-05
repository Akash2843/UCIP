"""Unit tests — engines/rca/correlators.py (the 4 shipped correlators).

Each correlator is exercised directly against a hand-built EffectContext,
mirroring how tests/unit/test_ai_assisted_validation.py tests AI-Assisted's
detectors directly against RunEvidence rather than only through the
full assessor pipeline.
"""
from __future__ import annotations

from engines.rca import correlators as corr
from engines.rca.evidence import Effect, EffectContext, EvidenceIndex
from engines.rca.findings import (
    CATEGORY_COVERAGE_GAP,
    CATEGORY_RENDERING_STATE_DESYNC,
    CATEGORY_RUNTIME_API_INSTABILITY,
    CATEGORY_SITE_BEHAVIORAL_REGRESSION,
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


def _ctx(report, kind, variant, module_kind, check_name="", source_index=-1):
    idx = EvidenceIndex.build(report)
    effect = Effect(kind=kind, variant=variant, module_kind=module_kind,
                     check_name=check_name, source_index=source_index)
    return EffectContext(effect=effect, index=idx)


# ── correlate_site_behavioral_regression ─────────────────────────────────────
def test_site_behavioral_regression_fires_on_defect_confirmed():
    report = _report([_variant("Red")],
                      regressions=[_regression("colors", "Red", "defect_confirmed", confidence=0.8)])
    ctx = _ctx(report, "fove_regression", "Red", "colors", source_index=0)
    result = corr.correlate_site_behavioral_regression(ctx)
    assert result is not None
    assert result.category == CATEGORY_SITE_BEHAVIORAL_REGRESSION
    assert result.evidence_refs == ["functional_outcome.regression_intelligence.regressions[0]"]
    assert "0.80" in result.reasoning


def test_site_behavioral_regression_silent_on_not_evaluable():
    report = _report([_variant("Red")], regressions=[_regression("colors", "Red", "not_evaluable")])
    ctx = _ctx(report, "fove_regression", "Red", "colors", source_index=0)
    assert corr.correlate_site_behavioral_regression(ctx) is None


def test_site_behavioral_regression_silent_when_no_matching_regression():
    report = _report([_variant("Red")], regressions=[_regression("colors", "Blue", "defect_confirmed")])
    ctx = _ctx(report, "check", "Red", "colors")
    assert corr.correlate_site_behavioral_regression(ctx) is None


# ── correlate_rendering_state_desync ─────────────────────────────────────────
def test_rendering_state_desync_fires_on_ai_finding_effect():
    report = _report([_variant("Red")], ai_findings=[
        _ai_finding("detect_dom_webgl_contradiction", variant="Red", module_kind="webgl_runtime"),
    ])
    ctx = _ctx(report, "ai_finding", "Red", "webgl_runtime", source_index=0)
    result = corr.correlate_rendering_state_desync(ctx)
    assert result is not None
    assert result.category == CATEGORY_RENDERING_STATE_DESYNC
    assert "ai_assessment.findings[0]" in result.evidence_refs


def test_rendering_state_desync_fires_on_direct_webgl_context_check():
    report = _report([_variant("Red", modules={
        "webgl_runtime": _module("FAIL", checks=[{"name": "context_not_lost", "status": "FAIL"}]),
    })])
    ctx = _ctx(report, "check", "Red", "webgl_runtime", check_name="context_not_lost")
    result = corr.correlate_rendering_state_desync(ctx)
    assert result is not None
    assert any("context_not_lost" in ref for ref in result.evidence_refs)


def test_rendering_state_desync_silent_outside_webgl_dom_scope():
    report = _report([_variant("Red")], ai_findings=[
        _ai_finding("detect_dom_webgl_contradiction", variant="Red", module_kind="webgl_runtime"),
    ])
    ctx = _ctx(report, "check", "Red", "colors", check_name="c1")
    assert corr.correlate_rendering_state_desync(ctx) is None


def test_rendering_state_desync_silent_when_ai_finding_is_different_detector():
    report = _report([_variant("Red")], ai_findings=[
        _ai_finding("detect_silent_evidence_gap", variant="Red", module_kind="webgl_runtime"),
    ])
    ctx = _ctx(report, "ai_finding", "Red", "webgl_runtime", source_index=0)
    assert corr.correlate_rendering_state_desync(ctx) is None


def test_rendering_state_desync_silent_when_webgl_context_healthy():
    report = _report([_variant("Red", modules={
        "webgl_runtime": _module("PASS", checks=[{"name": "context_not_lost", "status": "PASS"}]),
    })])
    ctx = _ctx(report, "check", "Red", "webgl_runtime", check_name="context_not_lost")
    assert corr.correlate_rendering_state_desync(ctx) is None


# ── correlate_runtime_api_instability ─────────────────────────────────────────
def test_runtime_api_instability_fires_across_two_variants_same_kind():
    report = _report([
        _variant("Red", modules={"runtime_api": _module("FAIL", checks=[{"name": "getModel", "status": "FAIL"}])}),
        _variant("Blue", modules={"runtime_api": _module("FAIL", checks=[{"name": "getModel", "status": "FAIL"}])}),
    ])
    ctx = _ctx(report, "check", "Red", "runtime_api", check_name="getModel")
    result = corr.correlate_runtime_api_instability(ctx)
    assert result is not None
    assert result.category == CATEGORY_RUNTIME_API_INSTABILITY
    assert len(result.evidence_refs) == 2


def test_runtime_api_instability_fires_across_legacy_and_vendor_neutral_kind():
    report = _report([
        _variant("Red", modules={"runtime_api": _module("FAIL", checks=[{"name": "getModel", "status": "FAIL"}])}),
        _variant("Blue", modules={"one3d_api": _module("FAIL", checks=[{"name": "getModel", "status": "FAIL"}])}),
    ])
    ctx = _ctx(report, "check", "Red", "runtime_api", check_name="getModel")
    assert corr.correlate_runtime_api_instability(ctx) is not None


def test_runtime_api_instability_ignores_unrelated_module_kinds():
    """Regression test (adversarial review): two unrelated toggle labels
    that happen to share a parenthesis-truncated prefix (a realistic real
    automotive accessory label shape, e.g. "Roof Rails (Black) OFF" vs
    "Roof Rails (Silver) OFF") must NOT be misclassified as a runtime API
    getter/method instability -- this correlator only concerns itself with
    runtime_api/one3d_api module kinds, never generic toggle/feature UI."""
    report = _report([
        _variant("Red", modules={"accessories": _module("FAIL", checks=[
            {"name": "Roof Rails (Black) OFF", "status": "FAIL"},
        ])}),
        _variant("Blue", modules={"accessories": _module("FAIL", checks=[
            {"name": "Roof Rails (Silver) OFF", "status": "FAIL"},
        ])}),
    ])
    ctx = _ctx(report, "check", "Red", "accessories", check_name="Roof Rails (Black) OFF")
    assert corr.correlate_runtime_api_instability(ctx) is None


def test_runtime_api_instability_does_not_cross_scope_into_a_same_named_toggle():
    """A runtime_api getter and an unrelated toggle check that happen to
    share an exact stripped name must not be merged just because one side
    is in scope -- both occurrences must be in a runtime-api-kind module."""
    report = _report([
        _variant("Red", modules={"runtime_api": _module("FAIL", checks=[{"name": "getModel", "status": "FAIL"}])}),
        _variant("Blue", modules={"doors": _module("FAIL", checks=[{"name": "getModel", "status": "FAIL"}])}),
    ])
    ctx = _ctx(report, "check", "Red", "runtime_api", check_name="getModel")
    assert corr.correlate_runtime_api_instability(ctx) is None


def test_runtime_api_instability_silent_on_single_occurrence():
    report = _report([_variant("Red", modules={
        "runtime_api": _module("FAIL", checks=[{"name": "getModel", "status": "FAIL"}]),
    })])
    ctx = _ctx(report, "check", "Red", "runtime_api", check_name="getModel")
    assert corr.correlate_runtime_api_instability(ctx) is None


def test_runtime_api_instability_strips_parametrized_suffix():
    report = _report([
        _variant("Red", modules={"runtime_api": _module("FAIL", checks=[{"name": "setColor(Red)", "status": "FAIL"}])}),
        _variant("Blue", modules={"runtime_api": _module("FAIL", checks=[{"name": "setColor(Blue)", "status": "FAIL"}])}),
    ])
    ctx = _ctx(report, "check", "Red", "runtime_api", check_name="setColor(Red)")
    assert corr.correlate_runtime_api_instability(ctx) is not None


def test_runtime_api_instability_silent_for_non_check_effects():
    report = _report([_variant("Red")], regressions=[_regression("colors", "Red", "defect_confirmed")])
    ctx = _ctx(report, "fove_regression", "Red", "colors", source_index=0)
    assert corr.correlate_runtime_api_instability(ctx) is None


def test_runtime_api_instability_does_not_count_passing_occurrences():
    report = _report([
        _variant("Red", modules={"runtime_api": _module("FAIL", checks=[{"name": "getModel", "status": "FAIL"}])}),
        _variant("Blue", modules={"runtime_api": _module("PASS", checks=[{"name": "getModel", "status": "PASS"}])}),
    ])
    ctx = _ctx(report, "check", "Red", "runtime_api", check_name="getModel")
    assert corr.correlate_runtime_api_instability(ctx) is None


# ── correlate_coverage_gap ─────────────────────────────────────────────────────
def test_coverage_gap_fires_on_not_evaluable_regression():
    report = _report([_variant("Red")], regressions=[_regression("colors", "Red", "not_evaluable")])
    ctx = _ctx(report, "fove_regression", "Red", "colors", source_index=0)
    result = corr.correlate_coverage_gap(ctx)
    assert result is not None
    assert result.category == CATEGORY_COVERAGE_GAP


def test_coverage_gap_fires_on_silent_evidence_gap_finding():
    report = _report([_variant("Red")], ai_findings=[
        _ai_finding("detect_silent_evidence_gap", variant="Red", module_kind="runtime_api"),
    ])
    ctx = _ctx(report, "ai_finding", "Red", "runtime_api", source_index=0)
    result = corr.correlate_coverage_gap(ctx)
    assert result is not None


def test_coverage_gap_silent_when_neither_signal_present():
    report = _report([_variant("Red")], regressions=[_regression("colors", "Red", "defect_confirmed")])
    ctx = _ctx(report, "fove_regression", "Red", "colors", source_index=0)
    assert corr.correlate_coverage_gap(ctx) is None


def test_coverage_gap_ignores_silent_evidence_gap_for_a_different_module():
    report = _report([_variant("Red")], ai_findings=[
        _ai_finding("detect_silent_evidence_gap", variant="Red", module_kind="webgl_runtime"),
    ])
    ctx = _ctx(report, "ai_finding", "Red", "runtime_api", source_index=0)
    assert corr.correlate_coverage_gap(ctx) is None


# ── CORRELATORS registration ───────────────────────────────────────────────────
def test_correlators_list_contains_exactly_the_four_shipped():
    names = {c.__name__ for c in corr.CORRELATORS}
    assert names == {
        "correlate_site_behavioral_regression", "correlate_rendering_state_desync",
        "correlate_runtime_api_instability", "correlate_coverage_gap",
    }
