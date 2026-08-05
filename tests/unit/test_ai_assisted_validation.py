"""Unit tests — engines/ai_assisted/ (AI Assisted Validation).

Pure data-function tests: every scenario builds a synthetic report dict
matching reports/json_reporter.py's real, on-disk schema (VariantResult.
to_dict() + engines/functional_outcome/report.py's build_section()) —
no driver, no browser, no live run, exactly this package's own "reads
already-produced evidence only" contract.
"""
from __future__ import annotations

from engines.ai_assisted import anomaly_detection as detectors
from engines.ai_assisted.assessor import AIAssessor
from engines.ai_assisted.evidence import (
    ModuleEvidence,
    RunEvidence,
    extract_run_evidence,
)
from engines.ai_assisted.findings import AIAssessment, Finding
from engines.functional_outcome.confidence import (
    DEFECT_CONFIRMED,
    FUNCTIONALLY_CONSISTENT,
    NOT_EVALUABLE,
)


# ── Report-dict builders (mirror the real on-disk schema) ───────────────────
def _module(status="PASS", checks=None, js_errors=None, error=None):
    return {"status": status, "duration_s": 0.1, "checks": checks or [],
            "js_errors": js_errors or [], "error": error}


def _variant(name, modules=None, status="PASS", synthetic=False):
    return {"variant": name, "browser_id": 0, "synthetic": synthetic,
            "status": status, "duration_s": 1.0, "start": "2026-01-01T00:00:00",
            "end": "2026-01-01T00:00:01", "error": None, "js_errors": [],
            "modules": modules or {}}


def _regression(capability_kind, variant, verdict, confidence=0.9, reasoning="detail"):
    return {"capability_kind": capability_kind, "variant": variant,
            "selected_value": "X", "prior_run_id": "prior", "prior_status": "PASS",
            "current_status": "FAIL", "confidence_result": {
                "verdict": verdict, "confidence": confidence, "reasoning": reasoning}}


def _report(variants, regressions=None, url="https://example.com/configurator"):
    return {
        "meta": {"url": url},
        "variants": variants,
        "functional_outcome": {
            "version": "0.1", "engines_active": ["regression_intelligence"],
            "regression_intelligence": {
                "engine": "regression_intelligence", "evaluable": True,
                "regressions": regressions or [],
            },
        },
    }


# ── evidence.py ───────────────────────────────────────────────────────────────
def test_extract_run_evidence_parses_variants_and_modules():
    report = _report([_variant("Red", modules={
        "dom_baseline": _module("PASS"),
        "webgl_runtime": _module("PASS", checks=[{"name": "webgl_context", "status": "PASS"}]),
    })])
    run = extract_run_evidence(report)
    assert run.url == "https://example.com/configurator"
    assert len(run.variants) == 1
    v = run.variants[0]
    assert v.variant == "Red"
    assert v.modules["dom_baseline"].status == "PASS"
    assert v.modules["webgl_runtime"].check_status("webgl_context") == "PASS"


def test_extract_run_evidence_handles_missing_functional_outcome():
    run = extract_run_evidence({"meta": {"url": "u"}, "variants": []})
    assert run.regression_findings == []
    assert run.fove_evaluable is False


def test_extract_run_evidence_never_raises_on_malformed_input():
    assert extract_run_evidence(None) == RunEvidence()
    assert extract_run_evidence({}) == RunEvidence()
    assert extract_run_evidence({"variants": "not-a-list"}) == RunEvidence()
    assert extract_run_evidence({"variants": [1, 2, "x", None]}).variants == []


def test_module_evidence_check_status_case_insensitive_substring_match():
    mod = ModuleEvidence(kind="webgl_runtime", checks=[
        {"name": "Context_Not_Lost", "status": "FAIL"},
        {"name": "draw_calls_observed", "status": "WARNING"},
    ])
    assert mod.check_status("context_not_lost") == "FAIL"
    assert mod.check_status("DRAW_CALLS") == "WARNING"
    assert mod.check_status("nonexistent") is None


def test_real_variants_excludes_synthetic():
    run = extract_run_evidence(_report([
        _variant("Red"), _variant("COMPARE", synthetic=True),
    ]))
    assert [v.variant for v in run.real_variants()] == ["Red"]


def test_variants_with_module_filters_correctly():
    run = extract_run_evidence(_report([
        _variant("Red", modules={"webgl_runtime": _module()}),
        _variant("Blue", modules={"dom_baseline": _module()}),
    ]))
    assert [v.variant for v in run.variants_with_module("webgl_runtime")] == ["Red"]


def test_extract_regressions_reads_confidence_result_verdict_and_confidence():
    run = extract_run_evidence(_report(
        [_variant("Red")],
        regressions=[_regression("colors", "Red", DEFECT_CONFIRMED, confidence=0.75)],
    ))
    assert len(run.regression_findings) == 1
    rf = run.regression_findings[0]
    assert rf.capability_kind == "colors" and rf.variant == "Red"
    assert rf.verdict == DEFECT_CONFIRMED and rf.confidence == 0.75


# ── detect_confirmed_regressions ─────────────────────────────────────────────
def test_detect_confirmed_regressions_fires_only_on_defect_confirmed():
    run = extract_run_evidence(_report(
        [_variant("Red"), _variant("Blue")],
        regressions=[
            _regression("colors", "Red", DEFECT_CONFIRMED),
            _regression("doors", "Blue", FUNCTIONALLY_CONSISTENT),
            _regression("views", "Blue", NOT_EVALUABLE),
        ],
    ))
    findings = detectors.detect_confirmed_regressions(run)
    assert len(findings) == 1
    assert findings[0].severity == "critical"
    assert findings[0].module_kind == "colors" and findings[0].variant == "Red"


def test_detect_confirmed_regressions_empty_when_no_regressions():
    run = extract_run_evidence(_report([_variant("Red")]))
    assert detectors.detect_confirmed_regressions(run) == []


# ── detect_dom_webgl_contradiction ───────────────────────────────────────────
def test_detect_dom_webgl_contradiction_fires_critical_on_lost_context():
    run = extract_run_evidence(_report([_variant("Red", modules={
        "dom_baseline": _module("PASS"),
        "webgl_runtime": _module("FAIL", checks=[
            {"name": "webgl_context", "status": "PASS"},
            {"name": "context_not_lost", "status": "FAIL"},
        ]),
    })]))
    findings = detectors.detect_dom_webgl_contradiction(run)
    assert len(findings) == 1
    assert findings[0].severity == "critical"
    assert findings[0].variant == "Red"


def test_detect_dom_webgl_contradiction_fires_notice_on_zero_draw_calls():
    run = extract_run_evidence(_report([_variant("Red", modules={
        "dom_baseline": _module("PASS"),
        "webgl_runtime": _module("WARNING", checks=[
            {"name": "context_not_lost", "status": "PASS"},
            {"name": "draw_calls_observed", "status": "WARNING"},
        ]),
    })]))
    findings = detectors.detect_dom_webgl_contradiction(run)
    assert len(findings) == 1
    assert findings[0].severity == "notice"


def test_detect_dom_webgl_contradiction_silent_when_dom_not_pass():
    run = extract_run_evidence(_report([_variant("Red", modules={
        "dom_baseline": _module("FAIL"),
        "webgl_runtime": _module("FAIL", checks=[{"name": "context_not_lost", "status": "FAIL"}]),
    })]))
    assert detectors.detect_dom_webgl_contradiction(run) == []


def test_detect_dom_webgl_contradiction_silent_when_webgl_healthy():
    run = extract_run_evidence(_report([_variant("Red", modules={
        "dom_baseline": _module("PASS"),
        "webgl_runtime": _module("PASS", checks=[
            {"name": "context_not_lost", "status": "PASS"},
            {"name": "draw_calls_observed", "status": "PASS"},
        ]),
    })]))
    assert detectors.detect_dom_webgl_contradiction(run) == []


def test_detect_dom_webgl_contradiction_silent_when_webgl_module_absent():
    run = extract_run_evidence(_report([_variant("Red", modules={"dom_baseline": _module("PASS")})]))
    assert detectors.detect_dom_webgl_contradiction(run) == []


# ── detect_variant_status_outlier ────────────────────────────────────────────
def test_detect_variant_status_outlier_fires_on_minority_variant():
    run = extract_run_evidence(_report([
        _variant("Red", modules={"colors": _module("PASS")}),
        _variant("Blue", modules={"colors": _module("PASS")}),
        _variant("Green", modules={"colors": _module("PASS")}),
        _variant("Black", modules={"colors": _module("FAIL")}),
    ]))
    findings = detectors.detect_variant_status_outlier(run)
    assert len(findings) == 1
    assert findings[0].variant == "Black"
    assert findings[0].module_kind == "colors"
    assert findings[0].confidence == 0.75          # 3/4 majority agreement


def test_detect_variant_status_outlier_requires_minimum_variant_count():
    run = extract_run_evidence(_report([
        _variant("Red", modules={"colors": _module("PASS")}),
        _variant("Blue", modules={"colors": _module("FAIL")}),
    ]))
    assert detectors.detect_variant_status_outlier(run) == []


def test_detect_variant_status_outlier_silent_on_even_split():
    run = extract_run_evidence(_report([
        _variant("Red", modules={"colors": _module("PASS")}),
        _variant("Blue", modules={"colors": _module("PASS")}),
        _variant("Green", modules={"colors": _module("FAIL")}),
        _variant("Black", modules={"colors": _module("FAIL")}),
    ]))
    assert detectors.detect_variant_status_outlier(run) == []      # 2/4 — no majority


def test_detect_variant_status_outlier_silent_when_all_agree():
    run = extract_run_evidence(_report([
        _variant("Red", modules={"colors": _module("PASS")}),
        _variant("Blue", modules={"colors": _module("PASS")}),
        _variant("Green", modules={"colors": _module("PASS")}),
    ]))
    assert detectors.detect_variant_status_outlier(run) == []


def test_detect_variant_status_outlier_ignores_synthetic_rows():
    run = extract_run_evidence(_report([
        _variant("Red", modules={"colors": _module("PASS")}),
        _variant("Blue", modules={"colors": _module("PASS")}),
        _variant("Green", modules={"colors": _module("PASS")}),
        _variant("COMPARE", modules={"colors": _module("FAIL")}, synthetic=True),
    ]))
    assert detectors.detect_variant_status_outlier(run) == []


# ── detect_silent_evidence_gap ────────────────────────────────────────────────
def test_detect_silent_evidence_gap_fires_when_all_skip():
    run = extract_run_evidence(_report([
        _variant("Red", modules={"runtime_api": _module("SKIP")}),
        _variant("Blue", modules={"runtime_api": _module("SKIP")}),
    ]))
    findings = detectors.detect_silent_evidence_gap(run)
    assert len(findings) == 1
    assert findings[0].module_kind == "runtime_api"
    assert findings[0].severity == "notice"


def test_detect_silent_evidence_gap_silent_when_kind_never_present():
    run = extract_run_evidence(_report([_variant("Red", modules={"dom_baseline": _module("PASS")})]))
    assert detectors.detect_silent_evidence_gap(run) == []


def test_detect_silent_evidence_gap_silent_when_some_pass():
    run = extract_run_evidence(_report([
        _variant("Red", modules={"webgl_runtime": _module("PASS")}),
        _variant("Blue", modules={"webgl_runtime": _module("SKIP")}),
    ]))
    assert detectors.detect_silent_evidence_gap(run) == []


# ── AIAssessor ────────────────────────────────────────────────────────────────
def test_assessor_runs_all_detectors_and_sorts_by_severity():
    report = _report(
        [
            _variant("Red", modules={
                "dom_baseline": _module("PASS"),
                "webgl_runtime": _module("FAIL", checks=[
                    {"name": "context_not_lost", "status": "FAIL"}]),
                "runtime_api": _module("SKIP"),
            }),
            _variant("Blue", modules={"runtime_api": _module("SKIP")}),
        ],
        regressions=[_regression("colors", "Red", DEFECT_CONFIRMED)],
    )
    assessment = AIAssessor().assess(report)
    assert isinstance(assessment, AIAssessment)
    assert set(assessment.detectors_run) == {
        "detect_confirmed_regressions", "detect_dom_webgl_contradiction",
        "detect_variant_status_outlier", "detect_silent_evidence_gap",
    }
    assert assessment.detectors_failed == []
    severities = [f.severity for f in assessment.findings]
    assert severities == sorted(severities, key=lambda s: -{"critical": 3, "warning": 2,
                                                             "notice": 1, "info": 0}[s])
    assert severities[0] == "critical"


def test_assessor_isolates_one_failing_detector(monkeypatch):
    def _boom(run):
        raise RuntimeError("synthetic detector failure")

    monkeypatch.setattr(
        "engines.ai_assisted.assessor._DETECTORS",
        [detectors.detect_confirmed_regressions, _boom, detectors.detect_silent_evidence_gap],
    )
    report = _report([_variant("Red")], regressions=[_regression("colors", "Red", DEFECT_CONFIRMED)])
    assessment = AIAssessor().assess(report)
    assert "_boom" in assessment.detectors_failed
    assert "detect_confirmed_regressions" in assessment.detectors_run
    assert len(assessment.findings) == 1     # the surviving detector's finding


def test_assessor_never_raises_on_malformed_report():
    assessment = AIAssessor().assess(None)      # type: ignore[arg-type]
    assert assessment.findings == []
    assert assessment.detectors_failed == []


# ── findings.py ───────────────────────────────────────────────────────────────
def test_finding_to_dict_shape():
    f = Finding(detector="d", severity="warning", confidence=0.5, summary="s",
                reasoning="r", variant="V", module_kind="k", evidence_refs=["a"])
    d = f.to_dict()
    for key in ("detector", "severity", "confidence", "summary", "reasoning",
                "variant", "module_kind", "evidence_refs"):
        assert key in d


def test_ai_assessment_severity_counts_and_to_dict():
    a = AIAssessment(findings=[
        Finding(detector="d", severity="critical", confidence=1.0, summary="s1", reasoning="r1"),
        Finding(detector="d", severity="critical", confidence=1.0, summary="s2", reasoning="r2"),
        Finding(detector="d", severity="notice", confidence=0.2, summary="s3", reasoning="r3"),
    ], detectors_run=["d"])
    counts = a.severity_counts()
    assert counts["critical"] == 2 and counts["notice"] == 1 and counts["warning"] == 0
    d = a.to_dict()
    assert d["finding_count"] == 3
    assert len(d["findings"]) == 3
