"""Integration tests — reports/summary.py, json_reporter, html_reporter
(Reporting). These are the acceptance tests for audit defects D8 and D11,
plus (Phase 6, Final Reporting Integration) the "reporters render exactly
the ReportSections bundle they're given, computing nothing themselves"
contract.
"""
import json
from datetime import datetime, timedelta

from discovery.blueprint import Component, One3DInfo, WebsiteBlueprint
from discovery.capability_engine import build_plan
from reports.html_reporter import HTMLReporter
from reports.json_reporter import JSONReporter
from reports.sections import ReportSections
from reports.self_evaluation import evaluate as self_evaluate
from reports.summary import summarize
from reports.unknown_components import build_section as build_unknown_components


# ── Report-dict builders ──────────────────────────────────────────────────────
def _sections(results, blueprint=None, plan=None, **overrides):
    """Builds a real ReportSections the way gui/app.py's/launcher.py's own
    `_compute_report_sections()` would, for tests that don't care about
    exact analysis-section content. Pass overrides (e.g. ai_assessment=...,
    functional_outcome=...) for tests that need a specific, controlled
    value. self_evaluation/functional_outcome/unknown_components are
    computed via the real functions (not stubs) so tests exercise the
    real "inert when no blueprint" shapes rather than a fabricated one."""
    base = dict(
        self_evaluation=self_evaluate(results, blueprint, plan),
        functional_outcome={"version": "0.1", "engines_active": [], "generated_at": ""},
        unknown_components=build_unknown_components(blueprint),
        ai_assessment=None,
        root_cause_analysis=None,
    )
    base.update(overrides)
    return ReportSections(**base)


# ── summary math (D8 + D11) ──────────────────────────────────────────────────
def test_summary_skip_is_not_fail(variant_results):
    s = summarize(variant_results)
    assert s.total_variants == 4          # synthetic compare row excluded (D11)
    assert s.passed == 2
    assert s.failed == 1                  # ONLY the FAIL row (D8)
    assert s.skipped == 1                 # SKIP counted as its own bucket
    assert s.pass_rate == "66.7%"         # over decided (2 PASS / 3 decided)
    assert s.once_per_run == [{"name": "VARIANT_COMPARE", "status": "SKIP"}]


def test_summary_all_skipped_rate_is_na():
    from runner.execution_engine import VariantResult
    vr = VariantResult("ONLY", 1)
    vr.finish("SKIP")
    s = summarize([vr])
    assert s.pass_rate == "n/a"           # not a misleading 0% or 100%
    assert s.failed == 0 and s.skipped == 1


def test_summary_failing_synthetic_step_fails_the_run(variant_results):
    from runner.execution_engine import VariantResult
    bad_compare = VariantResult("VARIANT_COMPARE", 1, synthetic=True)
    bad_compare.finish("FAIL")
    s = summarize([variant_results[0], bad_compare])
    assert s.failed == 0                  # variant bucket is clean...
    assert s.failed_total == 1            # ...but the exit code still fails


def test_summary_empty_run():
    s = summarize([])
    assert s.total_variants == 0
    assert s.pass_rate == "n/a"
    assert s.failed_total == 0


# ── JSON reporter ────────────────────────────────────────────────────────────
def _blueprint():
    return WebsiteBlueprint(
        url="https://example.com/conf", title="Example",
        variants=["SIGMA", "DELTA", "ZETA", "ALPHA"],
        components=[Component(kind="dom_baseline", source="pattern", count=1),
                    Component(kind="colors", source="pattern", count=5)],
        one3d=One3DInfo(),
    )


def test_json_report_summary_and_shape(tmp_path, variant_results):
    import plugins  # noqa: F401 — registers plugins for build_plan

    rep = JSONReporter()
    rep._out_dir = tmp_path
    start = datetime.now() - timedelta(minutes=2)
    bp = _blueprint()
    plan = build_plan(bp)
    path = rep.generate(variant_results, start, datetime.now(),
                        sections=_sections(variant_results, blueprint=bp, plan=plan),
                        blueprint=bp, plan=plan)

    payload = json.loads(path.read_text(encoding="utf-8"))
    s = payload["summary"]
    assert s["total_variants"] == 4
    assert s["passed"] == 2 and s["failed"] == 1 and s["skipped"] == 1
    assert s["pass_rate"] == "66.7%"
    assert s["once_per_run_steps"] == [{"name": "VARIANT_COMPARE", "status": "SKIP"}]

    # All 5 rows (incl. synthetic) remain in the detailed list, flagged
    assert len(payload["variants"]) == 5
    assert [v["synthetic"] for v in payload["variants"]].count(True) == 1

    # Blueprint + plan artifacts present
    assert payload["website_blueprint"]["variant_count"] == 4
    assert "capability_plan" in payload
    assert "meta" in payload and "environment" in payload


def test_json_report_without_blueprint(tmp_path, variant_results):
    rep = JSONReporter()
    rep._out_dir = tmp_path
    path = rep.generate(variant_results, datetime.now(), datetime.now(),
                        sections=_sections(variant_results))
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert "website_blueprint" not in payload
    assert payload["summary"]["failed"] == 1


# ── include_system_info gating (config cleanup, 2026) ───────────────────────
# Previously always populated regardless of this setting's value — the
# toggle had no effect. Now explicitly marked, never silently omitted.
def test_json_report_omits_system_info_when_disabled(tmp_path, variant_results):
    from config.settings import Settings
    cfg = Settings()
    saved = cfg.get("reports.include_system_info")
    cfg.set("reports.include_system_info", False)
    try:
        rep = JSONReporter()
        rep._out_dir = tmp_path
        path = rep.generate(variant_results, datetime.now(), datetime.now(),
                            sections=_sections(variant_results))
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["environment"] == {"include_system_info": False}
    finally:
        cfg.set("reports.include_system_info", saved)


def test_json_report_includes_system_info_by_default(tmp_path, variant_results):
    rep = JSONReporter()
    rep._out_dir = tmp_path
    path = rep.generate(variant_results, datetime.now(), datetime.now(),
                        sections=_sections(variant_results))
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert "platform" in payload["environment"]
    assert "browser" in payload["environment"]


# ── AI Assisted Validation integration (Phase 3, 2026-07-24) ────────────────
# Phase 6: JSONReporter no longer computes AIAssessor itself — these tests
# now prove (a) the real AIAssessor's output shape renders faithfully when
# supplied, and (b) the section is cleanly omitted when not. The "gated by
# a config flag" / "a failure in AIAssessor never breaks the report"
# behaviors now live in gui/app.py's/launcher.py's own
# _compute_report_sections() — see tests/unit/test_gui_report_orchestration.py.
def test_json_report_includes_ai_assessment_when_supplied(tmp_path, variant_results):
    from engines.ai_assisted.assessor import AIAssessor
    fove_section = {"version": "0.1", "engines_active": [], "generated_at": ""}
    ai_assessment = AIAssessor().assess({
        "variants": [r.to_dict() for r in variant_results],
        "functional_outcome": fove_section,
    }).to_dict()

    rep = JSONReporter()
    rep._out_dir = tmp_path
    path = rep.generate(variant_results, datetime.now(), datetime.now(),
                        sections=_sections(variant_results, functional_outcome=fove_section,
                                           ai_assessment=ai_assessment))
    payload = json.loads(path.read_text(encoding="utf-8"))

    assert "ai_assessment" in payload
    ai = payload["ai_assessment"]
    assert set(ai) == {"generated_at", "detectors_run", "detectors_failed",
                       "finding_count", "severity_counts", "findings"}
    assert ai["detectors_run"]  # all 4 detectors ran cleanly against this shape
    assert not ai["detectors_failed"]


def test_json_report_omits_ai_assessment_when_not_supplied(tmp_path, variant_results):
    rep = JSONReporter()
    rep._out_dir = tmp_path
    path = rep.generate(variant_results, datetime.now(), datetime.now(),
                        sections=_sections(variant_results, ai_assessment=None))
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert "ai_assessment" not in payload
    assert payload["summary"]["failed"] == 1


# ── Root Cause Analysis integration (Phase 4, 2026-07-24) ───────────────────
def test_json_report_includes_root_cause_analysis_when_supplied(tmp_path, variant_results):
    from engines.rca.assessor import RCAAssessor
    fove_section = {"version": "0.1", "engines_active": [], "generated_at": ""}
    rca = RCAAssessor().assess({
        "variants": [r.to_dict() for r in variant_results],
        "functional_outcome": fove_section,
        "ai_assessment": {},
    }).to_dict()

    rep = JSONReporter()
    rep._out_dir = tmp_path
    path = rep.generate(variant_results, datetime.now(), datetime.now(),
                        sections=_sections(variant_results, functional_outcome=fove_section,
                                           root_cause_analysis=rca))
    payload = json.loads(path.read_text(encoding="utf-8"))

    assert "root_cause_analysis" in payload
    rca_payload = payload["root_cause_analysis"]
    assert set(rca_payload) == {"generated_at", "correlators_run", "correlators_failed",
                                "finding_count", "unclassified_count", "unclassified_effects", "findings"}
    assert rca_payload["correlators_run"]  # the FAIL variant's check is a real effect to run correlators against


def test_json_report_omits_root_cause_analysis_when_not_supplied(tmp_path, variant_results):
    rep = JSONReporter()
    rep._out_dir = tmp_path
    path = rep.generate(variant_results, datetime.now(), datetime.now(),
                        sections=_sections(variant_results, root_cause_analysis=None))
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert "root_cause_analysis" not in payload
    assert payload["summary"]["failed"] == 1


# ── HTML reporter ────────────────────────────────────────────────────────────
def test_html_report_cards_and_once_section(tmp_path, variant_results):
    rep = HTMLReporter()
    rep._out_dir = tmp_path
    bp = _blueprint()
    path = rep.generate(variant_results, datetime.now(), datetime.now(),
                        sections=_sections(variant_results, blueprint=bp), blueprint=bp)
    html = path.read_text(encoding="utf-8")

    # D8: FAIL card shows 1 (not 3 = total - passed as before the fix)
    assert '<div class="val fail-val">1</div>' in html
    assert '<div class="val skip-val">1</div>' in html
    assert '<div class="val pass-val">2</div>' in html
    assert '<div class="val info-val">4</div>' in html   # variants excl. synthetic
    assert "66.7%" in html

    # D11: synthetic step in its own section, not the variant table
    assert "Once-per-run Steps" in html
    assert "VARIANT_COMPARE" in html
    variant_table = html.split("Variant Summary")[1].split("Once-per-run Steps")[0]
    assert "VARIANT_COMPARE" not in variant_table


def test_html_report_no_synthetic_rows_no_once_section(tmp_path, variant_results):
    rep = HTMLReporter()
    rep._out_dir = tmp_path
    real_only = [r for r in variant_results if not r.synthetic]
    path = rep.generate(real_only, datetime.now(), datetime.now(),
                        sections=_sections(real_only))
    html = path.read_text(encoding="utf-8")
    assert "Once-per-run Steps" not in html


def test_html_report_omits_system_info_when_disabled(tmp_path, variant_results):
    from config.settings import Settings
    cfg = Settings()
    saved = cfg.get("reports.include_system_info")
    cfg.set("reports.include_system_info", False)
    try:
        rep = HTMLReporter()
        rep._out_dir = tmp_path
        path = rep.generate(variant_results, datetime.now(), datetime.now(),
                            sections=_sections(variant_results))
        html = path.read_text(encoding="utf-8")
        assert "System info omitted" in html
        assert "Platform:" not in html
    finally:
        cfg.set("reports.include_system_info", saved)


def test_html_report_handles_missing_blueprint(tmp_path, variant_results):
    rep = HTMLReporter()
    rep._out_dir = tmp_path
    path = rep.generate(variant_results, datetime.now(), datetime.now(),
                        sections=_sections(variant_results))
    assert "<html" in path.read_text(encoding="utf-8")


# ── AI/RCA sections (Phase 6, Final Reporting Integration — Finding A) ──────
# Constructed by hand rather than via the real assessors, to test the
# rendering logic in isolation without depending on whether the 4 AI
# detectors / 4 RCA correlators happen to fire on a given fixture.
def test_html_report_renders_ai_assessment_section_when_findings_present(tmp_path, variant_results):
    ai_assessment = {
        "generated_at": "", "detectors_run": ["x"], "detectors_failed": [],
        "finding_count": 1, "severity_counts": {"notice": 1},
        "findings": [{"detector": "x", "severity": "notice", "variant": "ZETA",
                      "module_kind": "dom_baseline", "summary": "distinctive-summary-text",
                      "reasoning": "distinctive-reasoning-text"}],
    }
    rep = HTMLReporter()
    rep._out_dir = tmp_path
    path = rep.generate(variant_results, datetime.now(), datetime.now(),
                        sections=_sections(variant_results, ai_assessment=ai_assessment))
    html = path.read_text(encoding="utf-8")
    assert "AI Assisted Findings" in html
    assert "distinctive-summary-text" in html
    assert "distinctive-reasoning-text" in html


def test_html_report_omits_ai_assessment_section_when_not_supplied(tmp_path, variant_results):
    rep = HTMLReporter()
    rep._out_dir = tmp_path
    path = rep.generate(variant_results, datetime.now(), datetime.now(),
                        sections=_sections(variant_results))
    html = path.read_text(encoding="utf-8")
    assert "AI Assisted Findings" not in html


def test_html_report_renders_root_cause_analysis_section_when_findings_present(tmp_path, variant_results):
    rca = {
        "generated_at": "", "correlators_run": ["x"], "correlators_failed": [],
        "finding_count": 1, "unclassified_count": 0, "unclassified_effects": [],
        "findings": [{"effect_ref": "variant=ZETA module=dom_baseline check=x",
                      "category": "coverage_gap", "confidence_tier": "plausible",
                      "contributing_correlators": ["x"], "evidence_refs": ["r"],
                      "reasoning": ["distinctive-rca-reasoning"]}],
    }
    rep = HTMLReporter()
    rep._out_dir = tmp_path
    path = rep.generate(variant_results, datetime.now(), datetime.now(),
                        sections=_sections(variant_results, root_cause_analysis=rca))
    html = path.read_text(encoding="utf-8")
    assert "Root Cause Analysis" in html
    assert "coverage_gap" in html
    assert "distinctive-rca-reasoning" in html


def test_html_report_omits_root_cause_analysis_section_when_not_supplied(tmp_path, variant_results):
    rep = HTMLReporter()
    rep._out_dir = tmp_path
    path = rep.generate(variant_results, datetime.now(), datetime.now(),
                        sections=_sections(variant_results))
    html = path.read_text(encoding="utf-8")
    assert "Root Cause Analysis" not in html


# ── WARNING status (Step 5/6, Functional Outcome roadmap) ───────────────────
def _warning_variant_results():
    """One WARNING variant whose module carries a FOVE-folded-in WARNING
    check alongside its real DOM-based PASS entries — the exact shape
    plugins/base.py's fold_reconciliation() produces, and (since Finding 5's
    fix) the exact module status ExecutionEngine._run_module() itself now
    computes for this shape — see
    tests/unit/test_execution_units.py::test_run_module_upgrades_to_warning_when_only_a_warning_check_is_present
    for the test that exercises that computation directly."""
    from runner.execution_engine import VariantResult

    vr = VariantResult("SIGMA", browser_id=1)
    vr.add_module("doors", "WARNING", 0.5, [
        {"name": "on", "status": "PASS"},
        {"name": "off", "status": "PASS"},
        {"name": "doors FUNCTIONAL OUTCOME", "status": "WARNING",
         "reason": "FOVE observed a specific, unconfirmed discrepancy"},
    ], [])
    vr.finish("WARNING")   # matches ExecutionEngine's own overall-status logic
    return [vr]


def test_summary_warned_bucket_is_counted_and_excluded_from_skipped(monkeypatch):
    results = _warning_variant_results()
    s = summarize(results)
    assert s.warned == 1
    assert s.skipped == 0   # must NOT be folded into skipped (the pre-Step-5 bug)
    assert s.passed == 0 and s.failed == 0
    assert s.total_variants == 1


def test_json_report_warned_field_present_and_correct(tmp_path):
    results = _warning_variant_results()
    rep = JSONReporter()
    rep._out_dir = tmp_path
    path = rep.generate(results, datetime.now(), datetime.now(), sections=_sections(results))
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["summary"]["warned"] == 1
    assert payload["variants"][0]["status"] == "WARNING"
    assert payload["variants"][0]["modules"]["doors"]["status"] == "WARNING"
    checks = payload["variants"][0]["modules"]["doors"]["checks"]
    assert any(c["status"] == "WARNING" for c in checks)


def test_html_report_renders_a_distinct_warning_badge_not_skip(tmp_path):
    """THE bug this pass fixes: before it, a WARNING status fell through
    _status_badge()'s default branch and rendered with skip's amber
    styling and CSS class — visually identical to an unrelated SKIP."""
    results = _warning_variant_results()
    rep = HTMLReporter()
    rep._out_dir = tmp_path
    path = rep.generate(results, datetime.now(), datetime.now(), sections=_sections(results))
    html = path.read_text(encoding="utf-8")

    assert '<span class="badge badge-warning">WARNING</span>' in html
    # the variant-level status badge is also WARNING, not silently PASS/skip
    assert 'badge-warning">WARNING</span>' in html.split("Variant Summary")[1].split("Once-per-run")[0]


def test_html_report_warned_card_reflects_summary_count(tmp_path):
    results = _warning_variant_results()
    rep = HTMLReporter()
    rep._out_dir = tmp_path
    path = rep.generate(results, datetime.now(), datetime.now(), sections=_sections(results))
    html = path.read_text(encoding="utf-8")
    assert '<div class="val warn-val">1</div>' in html
    assert "Warned" in html


def test_html_report_warned_card_is_zero_when_no_warnings(tmp_path, variant_results):
    rep = HTMLReporter()
    rep._out_dir = tmp_path
    path = rep.generate(variant_results, datetime.now(), datetime.now(),
                        sections=_sections(variant_results))
    html = path.read_text(encoding="utf-8")
    assert '<div class="val warn-val">0</div>' in html


# ── Functional Outcome fold-in (Step 6) ──────────────────────────────────────
def _pass_result(variant="SIGMA"):
    from runner.execution_engine import VariantResult
    vr = VariantResult(variant, browser_id=1)
    vr.add_module("doors", "PASS", 0.5, [{"name": "on", "status": "PASS"}], [])
    vr.finish("PASS")
    return vr


def _fail_result(variant="SIGMA"):
    from runner.execution_engine import VariantResult
    vr = VariantResult(variant, browser_id=1)
    vr.add_module("doors", "FAIL", 0.5, [{"name": "on", "status": "FAIL"}], [], error="boom")
    vr.finish("FAIL")
    return vr


def _isolated_baseline(tmp_path, monkeypatch):
    from engines.functional_outcome import baseline_store
    monkeypatch.setattr(baseline_store, "_default_store_dir", lambda: tmp_path)


def _bp_with_url():
    return WebsiteBlueprint(url="https://example.com/conf", title="Example")


def test_functional_outcome_section_always_present_even_when_inert(tmp_path):
    """No site_url, no prior history -> engines_active empty, evaluable
    False -- present as an honest, inert section, never omitted. Phase 6:
    build_section() is now called by the test itself (mirroring what the
    real orchestrator does), proving JSONReporter faithfully renders
    whatever real, inert shape it's given."""
    from engines.functional_outcome import report as fove_report
    results = [_pass_result()]
    fove_section = fove_report.build_section(results, blueprint=None, plan=None)

    rep = JSONReporter()
    rep._out_dir = tmp_path
    path = rep.generate(results, datetime.now(), datetime.now(),
                        sections=_sections(results, functional_outcome=fove_section))
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert "functional_outcome" in payload
    assert payload["functional_outcome"]["engines_active"] == ["regression_intelligence"]
    assert payload["functional_outcome"]["regression_intelligence"]["evaluable"] is False


def test_functional_outcome_section_surfaces_a_real_regression(tmp_path, monkeypatch):
    """PASS on run 1, FAIL on run 2 for the same (site, capability,
    variant) -- the second run's primary JSON report must show it. Phase
    6: build_section() is called exactly ONCE per run (by the test,
    mirroring the real orchestrator) -- this is also a direct proof that
    the single-call contract correctly finds the true prior run (see
    tests/integration/test_finding_b_fove_single_computation.py for the
    dedicated before/after regression test)."""
    _isolated_baseline(tmp_path, monkeypatch)
    bp = _bp_with_url()
    from engines.functional_outcome import report as fove_report

    run1 = [_pass_result()]
    fove1 = fove_report.build_section(run1, blueprint=bp)
    rep1 = JSONReporter()
    rep1._out_dir = tmp_path
    rep1.generate(run1, datetime.now(), datetime.now(),
                 sections=_sections(run1, blueprint=bp, functional_outcome=fove1), blueprint=bp)

    run2 = [_fail_result()]
    fove2 = fove_report.build_section(run2, blueprint=bp)
    rep2 = JSONReporter()
    rep2._out_dir = tmp_path
    path2 = rep2.generate(run2, datetime.now(), datetime.now(),
                         sections=_sections(run2, blueprint=bp, functional_outcome=fove2), blueprint=bp)

    payload = json.loads(path2.read_text(encoding="utf-8"))
    ri = payload["functional_outcome"]["regression_intelligence"]
    assert ri["evaluable"] is True
    assert ri["regressions_found"] == 1
    reg = ri["regressions"][0]
    assert reg["prior_status"] == "PASS" and reg["current_status"] == "FAIL"
    assert reg["confidence_result"]["verdict"] == "defect_confirmed"


def test_html_report_renders_the_regression_when_present(tmp_path, monkeypatch):
    _isolated_baseline(tmp_path, monkeypatch)
    bp = _bp_with_url()
    from engines.functional_outcome import report as fove_report
    fove_report.build_section([_pass_result()], blueprint=bp)   # seed the baseline (run 1)

    run2 = [_fail_result()]
    fove2 = fove_report.build_section(run2, blueprint=bp)   # run 2's own single computation

    rep = HTMLReporter()
    rep._out_dir = tmp_path
    path = rep.generate(run2, datetime.now(), datetime.now(),
                        sections=_sections(run2, blueprint=bp, functional_outcome=fove2), blueprint=bp)
    html = path.read_text(encoding="utf-8")

    assert "Functional Outcome — Regression Intelligence" in html
    assert "doors" in html.split("Functional Outcome")[1].split("Detailed Module")[0]
    assert "PASS" in html.split("Functional Outcome")[1].split("Detailed Module")[0]


def test_html_report_omits_functional_outcome_section_when_inert(tmp_path):
    results = [_pass_result()]
    rep = HTMLReporter()
    rep._out_dir = tmp_path
    path = rep.generate(results, datetime.now(), datetime.now(), sections=_sections(results))
    html = path.read_text(encoding="utf-8")
    assert "Functional Outcome — Regression Intelligence" not in html


def test_status_badge_pass_fail_skip_unaffected_by_warning_addition():
    """Locks that adding the WARNING branch didn't disturb the three
    existing, already-correct mappings."""
    rep = HTMLReporter()
    assert rep._status_badge("PASS") == '<span class="badge badge-pass">PASS</span>'
    assert rep._status_badge("FAIL") == '<span class="badge badge-fail">FAIL</span>'
    assert rep._status_badge("SKIP") == '<span class="badge badge-skip">SKIP</span>'
    assert rep._status_badge("WARNING") == '<span class="badge badge-warning">WARNING</span>'
    # a genuinely unknown status still degrades to skip styling, not a crash
    assert rep._status_badge("SOMETHING_ELSE") == '<span class="badge badge-skip">SOMETHING_ELSE</span>'
