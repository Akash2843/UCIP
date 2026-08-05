"""Unit tests — engines/rca/evidence.py (Effect Enumeration + EvidenceIndex).

Pure data-function tests: every scenario builds a synthetic report dict
matching reports/json_reporter.py's real on-disk schema, extended with the
ai_assessment/self_evaluation sections RCA also reads — no driver, no
browser, no live run, exactly this package's own "reads already-produced
evidence only" contract.
"""
from __future__ import annotations

from engines.rca.evidence import Effect, EffectContext, EvidenceIndex, enumerate_effects


# ── Report-dict builders (mirror the real on-disk schema) ───────────────────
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


def _report(variants, regressions=None, ai_findings=None, self_evaluation=None):
    return {
        "variants": variants,
        "functional_outcome": {
            "regression_intelligence": {"evaluable": True, "regressions": regressions or []},
        },
        "ai_assessment": {"findings": ai_findings or []},
        "self_evaluation": self_evaluation or {},
    }


# ── Effect.ref ───────────────────────────────────────────────────────────────
def test_effect_ref_for_check_kind():
    e = Effect(kind="check", variant="Red", module_kind="webgl_runtime", check_name="context_not_lost")
    assert e.ref == "variant=Red module=webgl_runtime check=context_not_lost"


def test_effect_ref_for_fove_regression_kind():
    e = Effect(kind="fove_regression", variant="Red", module_kind="colors", source_index=2)
    assert e.ref == "functional_outcome.regression_intelligence.regressions[2]"


def test_effect_ref_for_ai_finding_kind():
    e = Effect(kind="ai_finding", variant="Red", module_kind="webgl_runtime", source_index=0)
    assert e.ref == "ai_assessment.findings[0]"


def test_effect_ref_default_for_unknown_kind():
    e = Effect(kind="something_else", variant="Red", module_kind="colors")
    assert e.ref == "variant=Red module=colors"


# ── EvidenceIndex.build ──────────────────────────────────────────────────────
def test_evidence_index_build_never_raises_on_malformed_report():
    idx = EvidenceIndex.build(None)
    assert idx.run.variants == []
    assert idx.ai_findings == []
    assert idx.self_evaluation == {}
    assert idx.checks_by_name == {}

    assert EvidenceIndex.build("not-a-dict").run.variants == []
    assert EvidenceIndex.build({}).ai_findings == []


def test_evidence_index_build_parses_ai_findings_and_self_evaluation():
    report = _report(
        [_variant("Red")],
        ai_findings=[_ai_finding("detect_dom_webgl_contradiction", variant="Red")],
        self_evaluation={"coverage": {"discovery_coverage": 0.9}},
    )
    idx = EvidenceIndex.build(report)
    assert len(idx.ai_findings) == 1
    assert idx.ai_findings[0]["detector"] == "detect_dom_webgl_contradiction"
    assert idx.self_evaluation["coverage"]["discovery_coverage"] == 0.9


def test_evidence_index_build_ignores_non_dict_ai_findings():
    report = _report([_variant("Red")], ai_findings=[{"detector": "x"}, "not-a-dict", None])
    idx = EvidenceIndex.build(report)
    assert len(idx.ai_findings) == 1


def test_evidence_index_build_never_raises_when_ai_findings_is_not_a_list():
    """Regression test (adversarial review): ai_assessment.findings being a
    truthy non-iterable scalar (an int, float, or True) used to raise an
    uncaught TypeError via list(x or []) — must degrade to an empty list
    instead, matching every other malformed-input case in this function."""
    for bad_value in (1, 0, True, False, 3.14, "a string", {"nested": "dict"}):
        report = {"variants": [_variant("Red")], "ai_assessment": {"findings": bad_value}}
        idx = EvidenceIndex.build(report)
        assert idx.ai_findings == []


def test_evidence_index_checks_by_name_strips_parametrized_suffix():
    report = _report([_variant("Red", modules={
        "runtime_api": _module("FAIL", checks=[{"name": "setColor(Red)", "status": "FAIL"}]),
    })])
    idx = EvidenceIndex.build(report)
    assert ("Red", "runtime_api", "FAIL") in idx.checks_by_name["setColor"]
    assert "setColor(Red)" not in idx.checks_by_name


def test_evidence_index_checks_by_name_excludes_synthetic_variants():
    report = _report([
        _variant("Red", modules={"runtime_api": _module("FAIL", checks=[{"name": "getModel", "status": "FAIL"}])}),
        _variant("COMPARE", modules={"runtime_api": _module("FAIL", checks=[{"name": "getModel", "status": "FAIL"}])},
                  synthetic=True),
    ])
    idx = EvidenceIndex.build(report)
    assert idx.checks_by_name["getModel"] == [("Red", "runtime_api", "FAIL")]


def test_evidence_index_variant_lookup():
    idx = EvidenceIndex.build(_report([_variant("Red"), _variant("Blue")]))
    assert idx.variant("Red").variant == "Red"
    assert idx.variant("Nonexistent") is None


# ── enumerate_effects (Stage 0) ──────────────────────────────────────────────
def test_enumerate_effects_excludes_pass_and_skip_checks():
    report = _report([_variant("Red", modules={
        "dom_baseline": _module("PASS", checks=[{"name": "ready", "status": "PASS"}]),
        "runtime_api": _module("SKIP", checks=[{"name": "getModel", "status": "SKIP"}]),
    })])
    effects = enumerate_effects(EvidenceIndex.build(report))
    assert effects == []


def test_enumerate_effects_includes_fail_and_warning_checks():
    report = _report([_variant("Red", modules={
        "webgl_runtime": _module("FAIL", checks=[{"name": "context_not_lost", "status": "FAIL"}]),
        "colors": _module("WARNING", checks=[{"name": "c1", "status": "WARNING"}]),
    })])
    effects = enumerate_effects(EvidenceIndex.build(report))
    found = {(e.module_kind, e.check_name) for e in effects}
    assert ("webgl_runtime", "context_not_lost") in found
    assert ("colors", "c1") in found


def test_enumerate_effects_includes_module_level_status_when_no_checks_listed():
    report = _report([_variant("Red", modules={"accessories": _module("FAIL", checks=[])})])
    effects = enumerate_effects(EvidenceIndex.build(report))
    assert len(effects) == 1
    assert effects[0].kind == "check" and effects[0].module_kind == "accessories" and effects[0].check_name == ""


def test_enumerate_effects_excludes_synthetic_variants():
    report = _report([_variant("COMPARE",
                                modules={"colors": _module("FAIL", checks=[{"name": "c", "status": "FAIL"}])},
                                synthetic=True)])
    assert enumerate_effects(EvidenceIndex.build(report)) == []


def test_enumerate_effects_includes_every_fove_regression_regardless_of_verdict():
    report = _report([_variant("Red")], regressions=[
        _regression("colors", "Red", "defect_confirmed"),
        _regression("doors", "Red", "not_evaluable"),
    ])
    effects = enumerate_effects(EvidenceIndex.build(report))
    fove_effects = [e for e in effects if e.kind == "fove_regression"]
    assert len(fove_effects) == 2


def test_enumerate_effects_includes_every_ai_finding():
    report = _report([_variant("Red")], ai_findings=[
        _ai_finding("detect_dom_webgl_contradiction", variant="Red", module_kind="webgl_runtime"),
        _ai_finding("detect_silent_evidence_gap", variant="Red", module_kind="runtime_api"),
    ])
    effects = enumerate_effects(EvidenceIndex.build(report))
    ai_effects = [e for e in effects if e.kind == "ai_finding"]
    assert len(ai_effects) == 2


# ── EffectContext ─────────────────────────────────────────────────────────────
def test_effect_context_fove_regressions_for_matches_variant_and_capability():
    report = _report([_variant("Red")], regressions=[
        _regression("colors", "Red", "defect_confirmed"),
        _regression("colors", "Blue", "defect_confirmed"),
        _regression("doors", "Red", "defect_confirmed"),
    ])
    idx = EvidenceIndex.build(report)
    ctx = EffectContext(effect=Effect(kind="check", variant="Red", module_kind="colors"), index=idx)
    matches = ctx.fove_regressions_for()
    assert len(matches) == 1
    assert matches[0][1].capability_kind == "colors" and matches[0][1].variant == "Red"


def test_effect_context_ai_findings_for_matches_variant_only():
    report = _report([_variant("Red")], ai_findings=[
        _ai_finding("detect_dom_webgl_contradiction", variant="Red", module_kind="webgl_runtime"),
        _ai_finding("detect_dom_webgl_contradiction", variant="Blue", module_kind="webgl_runtime"),
    ])
    idx = EvidenceIndex.build(report)
    ctx = EffectContext(effect=Effect(kind="check", variant="Red", module_kind="webgl_runtime"), index=idx)
    matches = ctx.ai_findings_for()
    assert len(matches) == 1
    assert matches[0][1]["variant"] == "Red"


def test_effect_context_variant_evidence_returns_none_for_unknown_variant():
    idx = EvidenceIndex.build(_report([_variant("Red")]))
    ctx = EffectContext(effect=Effect(kind="check", variant="Nonexistent", module_kind="x"), index=idx)
    assert ctx.variant_evidence is None
