"""Unit tests -- gui/app.py's _compute_report_sections() (Phase 6, Final
Reporting Integration). A plain module-level function, not a method — no
`self`/live Tk state, so it is independently unit-testable without
instantiating AutomationApp or any GUI window, per docs/
FINAL_REPORTING_INTEGRATION_PROPOSAL.md's own design requirement.
"""
from __future__ import annotations

from gui.app import _compute_report_sections
from reports.sections import ReportSections


def _log(_msg):
    pass  # tests assert on the returned bundle / a captured list, not real logging


def _pass_result(variant="SIGMA"):
    from runner.execution_engine import VariantResult
    vr = VariantResult(variant, browser_id=1)
    vr.add_module("dom_baseline", "PASS", 0.5, [{"name": "ready", "status": "PASS"}], [])
    vr.finish("PASS")
    return vr


def _fail_result(variant="SIGMA"):
    from runner.execution_engine import VariantResult
    vr = VariantResult(variant, browser_id=1)
    vr.add_module("dom_baseline", "FAIL", 0.5, [{"name": "ready", "status": "FAIL"}], [])
    vr.finish("FAIL")
    return vr


class _Cfg:
    def __init__(self, ai=True, rca=True, baseline=False):
        self.ai_assisted_validation_enabled = ai
        self.root_cause_analysis_enabled = rca
        # Disabled by default, matching baseline_comparison_enabled's own
        # real default (config/config.json) -- every existing test in this
        # file that doesn't pass baseline=True exercises the exact
        # pre-baseline-comparison behavior, unchanged.
        self.baseline_comparison_enabled = baseline
        self.baseline_comparison_mode = "compare"


# ── Basic shape ───────────────────────────────────────────────────────────────
def test_returns_a_report_sections_with_all_five_fields():
    sections = _compute_report_sections([_pass_result()], None, None, _Cfg(), _log)
    assert isinstance(sections, ReportSections)
    assert sections.self_evaluation is not None
    assert sections.functional_outcome is not None
    assert sections.unknown_components == []


# ── Config-flag gating ────────────────────────────────────────────────────────
def test_ai_assessment_is_none_when_disabled():
    sections = _compute_report_sections([_pass_result()], None, None, _Cfg(ai=False), _log)
    assert sections.ai_assessment is None


def test_root_cause_analysis_is_none_when_disabled():
    sections = _compute_report_sections([_fail_result()], None, None, _Cfg(rca=False), _log)
    assert sections.root_cause_analysis is None


def test_ai_assessment_and_rca_present_when_enabled():
    sections = _compute_report_sections([_fail_result()], None, None, _Cfg(), _log)
    assert sections.ai_assessment is not None
    assert sections.root_cause_analysis is not None


# ── Fault isolation: one section failing never blocks the others ────────────
def test_self_evaluation_failure_is_isolated(monkeypatch):
    import reports.self_evaluation as self_eval_module

    def _boom(*a, **kw):
        raise RuntimeError("boom")

    monkeypatch.setattr(self_eval_module, "evaluate", _boom)
    warnings = []
    sections = _compute_report_sections([_pass_result()], None, None, _Cfg(), warnings.append)

    assert sections.self_evaluation == {}
    assert any("Self-Evaluation" in w for w in warnings)
    assert sections.functional_outcome is not None  # unaffected


def test_functional_outcome_failure_is_isolated(monkeypatch):
    import engines.functional_outcome.report as fove_report_module

    def _boom(*a, **kw):
        raise RuntimeError("boom")

    monkeypatch.setattr(fove_report_module, "build_section", _boom)
    warnings = []
    sections = _compute_report_sections([_pass_result()], None, None, _Cfg(), warnings.append)

    assert sections.functional_outcome["version"] == "0.1"
    assert sections.functional_outcome["engines_active"] == []
    assert any("Functional Outcome" in w for w in warnings)
    assert sections.self_evaluation is not None  # unaffected


def test_unknown_components_failure_is_isolated(monkeypatch):
    import reports.unknown_components as unknown_components_module

    def _boom(*a, **kw):
        raise RuntimeError("boom")

    monkeypatch.setattr(unknown_components_module, "build_section", _boom)
    warnings = []
    sections = _compute_report_sections([_pass_result()], None, None, _Cfg(), warnings.append)

    assert sections.unknown_components == []
    assert any("Unknown component" in w for w in warnings)


def test_ai_assessment_failure_is_isolated_and_stays_none(monkeypatch):
    import engines.ai_assisted.assessor as ai_module

    class _Boom:
        def assess(self, report):
            raise RuntimeError("boom")

    monkeypatch.setattr(ai_module, "AIAssessor", _Boom)
    warnings = []
    sections = _compute_report_sections([_pass_result()], None, None, _Cfg(), warnings.append)

    assert sections.ai_assessment is None
    assert any("AI Assisted" in w for w in warnings)
    assert sections.self_evaluation is not None  # unaffected


def test_root_cause_analysis_failure_is_isolated_and_stays_none(monkeypatch):
    import engines.rca.assessor as rca_module

    class _Boom:
        def assess(self, report):
            raise RuntimeError("boom")

    monkeypatch.setattr(rca_module, "RCAAssessor", _Boom)
    warnings = []
    sections = _compute_report_sections([_fail_result()], None, None, _Cfg(), warnings.append)

    assert sections.root_cause_analysis is None
    assert any("Root Cause Analysis" in w for w in warnings)


# ── Baseline Comparison gating (disabled by default) ─────────────────────────
def test_baseline_comparison_is_none_when_disabled_by_default():
    """_Cfg()'s default (baseline=False) mirrors config/config.json's real
    default -- confirms every pre-existing caller of _compute_report_
    sections (which never knew this field existed) keeps getting exactly
    the old ReportSections shape."""
    sections = _compute_report_sections([_pass_result()], None, None, _Cfg(), _log)
    assert sections.baseline_comparison is None


def test_baseline_comparison_is_none_when_enabled_but_no_blueprint_discovered():
    """Enabled, but this run never produced a blueprint (e.g. a
    discovery-only or pre-discovery failure) -- BaselineComparisonAssessor
    returns None rather than fabricating a result, and _compute_report_
    sections must not crash reading cfg.baselines_dir in that case."""
    sections = _compute_report_sections([_pass_result()], None, None, _Cfg(baseline=True), _log)
    assert sections.baseline_comparison is None


def test_baseline_comparison_present_when_enabled_with_a_real_blueprint(tmp_path, monkeypatch):
    import engines.baseline_comparison.assessor as baseline_module
    from discovery.blueprint import WebsiteBlueprint

    # Isolates this test from the real project baselines/ directory, the
    # same tmp_path-isolation pattern test_functional_outcome_with_real_
    # blueprint_uses_isolated_baseline_correctly (below) already
    # establishes for engines.functional_outcome.baseline_store.
    real_assessor = baseline_module.BaselineComparisonAssessor

    class _IsolatedAssessor(real_assessor):
        def assess(self, blueprint, mode=None, settings=None, baselines_dir=None):
            return super().assess(blueprint, mode=mode, settings=settings, baselines_dir=tmp_path)

    monkeypatch.setattr(baseline_module, "BaselineComparisonAssessor", _IsolatedAssessor)

    bp = WebsiteBlueprint(url="https://example.com/orchestration-baseline-test", title="Example")
    sections = _compute_report_sections([_pass_result()], bp, None, _Cfg(baseline=True), _log)

    assert sections.baseline_comparison is not None
    assert sections.baseline_comparison["status"] == "no_baseline"


def test_baseline_comparison_failure_is_isolated_and_stays_none(monkeypatch):
    import engines.baseline_comparison.assessor as baseline_module
    from discovery.blueprint import WebsiteBlueprint

    class _Boom:
        def assess(self, blueprint, mode=None, settings=None, baselines_dir=None):
            raise RuntimeError("boom")

    monkeypatch.setattr(baseline_module, "BaselineComparisonAssessor", _Boom)
    bp = WebsiteBlueprint(url="https://example.com/x", title="Example")
    warnings = []
    sections = _compute_report_sections([_pass_result()], bp, None, _Cfg(baseline=True), warnings.append)

    assert sections.baseline_comparison is None
    assert any("Baseline Comparison" in w for w in warnings)
    assert sections.self_evaluation is not None  # unaffected


# ── Determinism ───────────────────────────────────────────────────────────────
def test_determinism_same_inputs_produce_equal_output():
    """Same inputs, called twice, must produce equal sections -- excluding
    generated_at wall-clock stamps (a timestamp, not hidden nondeterministic
    logic). Deliberately uses blueprint=None: with no blueprint,
    engines.functional_outcome.regression.evaluate() takes its "no site_url"
    shortcut and never touches baseline_store at all (regression.py's own
    `if not site_url: return {..., "evaluable": False, ...}` branch), so
    this exercises pure, side-effect-free determinism only.

    This does NOT (and cannot honestly) cover the blueprint-present path:
    FOVE's baseline_store write is a real side effect, so two SEPARATE
    calls with a real blueprint are not expected to produce equal output
    (the second call's own "most recent prior" lookup legitimately sees
    the first call's just-written row) -- equality is the wrong assertion
    there. See test_functional_outcome_computed_exactly_once_per_call
    below for what actually matters on that path (the engine runs exactly
    once per call, never 2-3x), and test_functional_outcome_with_real_
    blueprint_uses_isolated_baseline_correctly for the correct, isolated
    way to exercise it at all -- adversarial review (2026-07-25) flagged
    that naively extending *this* test with a real blueprint would both
    silently write to the real production baseline directory (no
    isolation here) and reproduce Finding B's own masking pattern."""
    results = [_pass_result()]
    s1 = _compute_report_sections(results, None, None, _Cfg(), _log)
    s2 = _compute_report_sections(results, None, None, _Cfg(), _log)

    def _without_timestamp(d):
        return {k: v for k, v in (d or {}).items() if k != "generated_at"} if d is not None else None

    assert s1.self_evaluation == s2.self_evaluation
    assert s1.unknown_components == s2.unknown_components
    assert _without_timestamp(s1.ai_assessment) == _without_timestamp(s2.ai_assessment)
    assert _without_timestamp(s1.root_cause_analysis) == _without_timestamp(s2.root_cause_analysis)
    assert _without_timestamp(s1.functional_outcome) == _without_timestamp(s2.functional_outcome)


def test_functional_outcome_computed_exactly_once_per_call(monkeypatch):
    """Directly proves the crux of Finding B's fix: build_section() (the
    one computation with a real side effect -- writes to baseline_store)
    is invoked exactly once per _compute_report_sections() call, never
    2-3x like the pre-Phase-6 code (once each inside html_reporter.py,
    json_reporter.py, and gui/app.py's own explicit block). This is the
    guarantee the blueprint=None determinism test above cannot exercise on
    its own -- see that test's docstring, and tests/integration/
    test_finding_b_fove_single_computation.py for the full before/after
    reproduction of what happens when it's called more than once."""
    import engines.functional_outcome.report as fove_report_module

    calls = []
    real_build_section = fove_report_module.build_section

    def _counting_build_section(*args, **kwargs):
        calls.append(1)
        return real_build_section(*args, **kwargs)

    monkeypatch.setattr(fove_report_module, "build_section", _counting_build_section)
    _compute_report_sections([_pass_result()], None, None, _Cfg(), _log)

    assert len(calls) == 1


def test_functional_outcome_with_real_blueprint_uses_isolated_baseline_correctly(tmp_path, monkeypatch):
    """Models the correct, isolated way to exercise the blueprint-present /
    baseline_store-writing path in a test -- monkeypatching
    baseline_store._default_store_dir, the same pattern tests/integration/
    test_reporting.py's _isolated_baseline() already establishes. A single
    call over a real blueprint must not raise and must return a
    well-formed, evaluable functional_outcome section."""
    import engines.functional_outcome.baseline_store as baseline_store
    from discovery.blueprint import WebsiteBlueprint

    monkeypatch.setattr(baseline_store, "_default_store_dir", lambda: tmp_path)
    bp = WebsiteBlueprint(url="https://example.com/orchestration-test", title="Example")

    sections = _compute_report_sections([_pass_result()], bp, None, _Cfg(), _log)

    assert sections.functional_outcome["regression_intelligence"]["evaluable"] is True
