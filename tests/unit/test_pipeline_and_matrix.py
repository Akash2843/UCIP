"""Unit tests — Phase 4 lifecycle pipeline, real discovery confidence,
Capability Matrix, Plugin Compatibility Matrix, and capability-requirement
gating."""
import time

import plugins  # noqa: F401 — registers all plugins

from discovery.blueprint import Component, WebsiteBlueprint
from discovery.capability_engine import build_plan
from discovery.pipeline import DiscoveryPipeline, PhaseRecord, PipelineContext
from plugins.base import CapabilityRequirement, ValidationPlugin
from plugins.registry import PluginRegistry, register_plugin
from runner import precondition_gate

from tests.conftest import FakeDriver, FakeLogger


# ── DiscoveryPipeline ────────────────────────────────────────────────────────
def test_pipeline_runs_phases_in_order_with_timing():
    order = []

    def make(name):
        def phase(ctx):
            order.append(name)
            time.sleep(0.01)
            return f"{name} done"
        return phase

    ctx = PipelineContext(driver=FakeDriver(), logger=FakeLogger())
    records = DiscoveryPipeline([("a", make("a")), ("b", make("b"))]).run(ctx)

    assert order == ["a", "b"]
    assert [r.name for r in records] == ["a", "b"]
    assert all(r.status == "ok" and r.duration_s > 0 for r in records)
    assert records[0].summary == "a done"


def test_pipeline_failed_phase_recorded_and_rest_continue():
    def boom(ctx):
        raise RuntimeError("probe exploded")

    def fine(ctx):
        ctx.data["ran"] = True
        return "ok"

    logger = FakeLogger()
    ctx = PipelineContext(driver=FakeDriver(), logger=logger)
    records = DiscoveryPipeline([("broken", boom), ("next", fine)]).run(ctx)

    assert records[0].status == "failed"
    assert "probe exploded" in records[0].error
    assert records[1].status == "ok"
    assert ctx.data["ran"] is True
    assert any("Discovery phase 'broken' failed" in m for m in logger.messages("WARNING"))


def test_phase_record_to_dict():
    d = PhaseRecord(name="x", status="ok", duration_s=1.23456, summary="s").to_dict()
    assert d == {"name": "x", "status": "ok", "duration_s": 1.235,
                 "summary": "s", "error": ""}


# ── Stop-button fix (2026-08) ────────────────────────────────────────────────
# Root cause: discovery ("Understand First" — fingerprint, segment, runtime-
# API probe, semantic discovery, variant discovery, enrichment, persistence)
# used to be one opaque pass from the engine's point of view — _should_stop()
# is only re-polled at the NEXT module boundary, reached only AFTER the
# entire pipeline finishes. A Stop click while discovery is still running
# (plausible on a slow-loading site) previously had no effect until it
# completed on its own. These tests lock the fix: PipelineContext.should_stop
# is polled BETWEEN phases and any remaining phase is recorded as "skipped",
# never silently dropped.
def test_pipeline_stops_between_phases_when_should_stop_becomes_true():
    order = []

    def make(name):
        def phase(ctx):
            order.append(name)
            return f"{name} done"
        return phase

    # True once "b" has already run — simulates a Stop click landing while
    # phase "b" is executing; "c" must never start.
    def should_stop():
        return "b" in order

    ctx = PipelineContext(driver=FakeDriver(), logger=FakeLogger(), should_stop=should_stop)
    records = DiscoveryPipeline(
        [("a", make("a")), ("b", make("b")), ("c", make("c"))]
    ).run(ctx)

    assert order == ["a", "b"]   # "c" never ran
    assert [r.name for r in records] == ["a", "b", "c"]   # still one record each — never dropped
    assert records[0].status == "ok"
    assert records[1].status == "ok"
    assert records[2].status == "skipped"
    assert "stop requested" in records[2].summary.lower()


def test_pipeline_should_stop_true_before_first_phase_skips_everything():
    ran = []

    def phase(ctx):
        ran.append(True)
        return "ok"

    ctx = PipelineContext(driver=FakeDriver(), logger=FakeLogger(), should_stop=lambda: True)
    records = DiscoveryPipeline([("only", phase)]).run(ctx)

    assert ran == []
    assert records[0].status == "skipped"


def test_pipeline_without_should_stop_is_unaffected():
    """Omitting should_stop (every pre-existing caller) must behave
    byte-for-byte as before this fix — purely additive, opt-in field."""
    order = []

    def make(name):
        def phase(ctx):
            order.append(name)
            return f"{name} done"
        return phase

    ctx = PipelineContext(driver=FakeDriver(), logger=FakeLogger())
    records = DiscoveryPipeline([("a", make("a")), ("b", make("b"))]).run(ctx)

    assert order == ["a", "b"]
    assert all(r.status == "ok" for r in records)


# ── Real component confidence (classifier assignments) ──────────────────────
def test_classifier_confidence_tiers():
    from discovery import component_classifier
    from discovery.blueprint import RuntimeApiInfo
    from tests.integration.test_component_classifier import _nexa_like_driver

    comps = component_classifier.classify(
        _nexa_like_driver(), RuntimeApiInfo(present=True, global_name="Api"))
    by_kind = {}
    for c in comps:
        by_kind.setdefault(c.kind, c)

    assert by_kind["dom_baseline"].confidence == 1.0
    assert by_kind["dom_baseline"].verification_method == "always_on"
    assert by_kind["colors"].confidence == 0.9
    assert by_kind["colors"].verification_method == "pattern_dom_match"
    assert by_kind["doors"].confidence == 0.9
    assert by_kind["runtime_api"].confidence == 0.9
    assert by_kind["runtime_api"].verification_method == "api_inventory"
    assert by_kind["toggle_generic"].confidence == 0.6
    assert by_kind["radio_group"].confidence == 0.6
    assert by_kind["tabs"].confidence == 0.5
    fc = by_kind["feature_cluster"]
    assert fc.verification_method == "keyword_heuristic"
    assert 0.4 <= fc.confidence <= 0.7
    # score=3 → 0.4 + 0.15
    assert fc.confidence == 0.55


# ── Capability Matrix ────────────────────────────────────────────────────────
def _bp(*components):
    return WebsiteBlueprint(components=list(components))


def test_matrix_reports_supported_and_unmatched():
    bp = _bp(
        Component(kind="dom_baseline", source="pattern", confidence=1.0,
                  verification_method="always_on"),
        Component(kind="colors", source="pattern", confidence=0.9,
                  verification_method="pattern_dom_match", count=5),
        Component(kind="hologram", source="heuristic", confidence=0.5,
                  verification_method="structural_heuristic"),
    )
    plan = build_plan(bp)
    matrix = {e.capability: e for e in plan.capability_matrix}

    assert matrix["colors"].supported is True
    assert matrix["colors"].required_plugin == "colors"
    assert matrix["colors"].verification_method == "pattern_dom_match"
    assert matrix["colors"].confidence == 0.9

    assert matrix["hologram"].supported is False
    assert "no validation plugin" in matrix["hologram"].reason
    assert [c.kind for c in plan.new_components] == ["hologram"]


def test_matrix_confidence_threshold_excludes_step():
    @register_plugin
    class _PickyPlugin(ValidationPlugin):
        kinds = ["_picky_kind"]
        name = "_picky"
        min_confidence = 0.8

        def run(self, driver, logger, component, variant="", context=None):
            return True

    bp = _bp(Component(kind="_picky_kind", source="heuristic", confidence=0.5,
                       verification_method="structural_heuristic"))
    plan = build_plan(bp)

    assert plan.steps == []                       # below threshold → not scheduled
    entry = plan.capability_matrix[0]
    assert entry.supported is False
    assert "below plugin '_picky' minimum 0.80" in entry.reason
    assert any("not scheduled" in r for r in plan.recommendations)
    # and NOT counted as an unmatched new component (a plugin exists)
    assert plan.new_components == []


def test_matrix_fallback_method_for_pre_phase4_cached_components():
    # A component restored from an old cache has no verification_method.
    bp = _bp(Component(kind="colors", source="pattern", confidence=1.0))
    plan = build_plan(bp)
    assert plan.capability_matrix[0].verification_method == "pattern_dom_match"


def test_plugin_compatibility_matrix_contents():
    bp = _bp(Component(kind="colors", source="pattern", confidence=0.9))
    plan = build_plan(bp)
    by_name = {p["plugin"]: p for p in plan.plugin_compatibility}

    assert "colors" in by_name
    assert by_name["colors"]["matched_kinds"] == ["colors"]
    assert by_name["compare"]["frequency"] == "per_variant"
    assert by_name["compare"]["requires"] == [{"kind": "variants", "min_confidence": 0.0}]
    assert by_name["dom_baseline"]["matched_kinds"] == []   # not on this blueprint
    # every registered plugin appears
    assert len(plan.plugin_compatibility) == len(PluginRegistry.all())


def test_plan_to_dict_includes_matrices():
    bp = _bp(Component(kind="colors", source="pattern", confidence=0.9))
    d = build_plan(bp).to_dict()
    assert "capability_matrix" in d and "plugin_compatibility" in d
    assert d["capability_matrix"][0]["capability"] == "colors"
    assert d["capability_matrix"][0]["supported"] is True


# ── Capability-requirement gating (precondition gate step 3) ────────────────
class _RequiringPlugin(ValidationPlugin):
    kinds = ["_req_kind"]
    name = "_requiring"
    requires = [CapabilityRequirement(kind="variants", min_confidence=0.8)]

    def run(self, driver, logger, component, variant="", context=None):
        return True


def _settle_router(script, *args):
    if "getElementsByTagName" in script:
        return 50
    return None


def _gate(plugin, blueprint):
    comp = Component(kind="_req_kind", source="pattern", selectors={})
    driver = FakeDriver(script_router=_settle_router)
    context = {"blueprint": blueprint} if blueprint is not None else {}
    return precondition_gate.check(driver, plugin, comp, context, wait_timeout=1)


def test_gate_skips_when_required_capability_missing():
    result = _gate(_RequiringPlugin(), _bp())    # no variants component
    assert not result.ok
    assert "'variants' was not discovered" in result.reason


def test_gate_skips_when_required_confidence_too_low():
    bp = _bp(Component(kind="variants", source="heuristic", confidence=0.5))
    result = _gate(_RequiringPlugin(), bp)
    assert not result.ok
    assert "confidence 0.50 below required 0.80" in result.reason


def test_gate_passes_when_requirement_satisfied():
    bp = _bp(Component(kind="variants", source="heuristic", confidence=1.0))
    assert _gate(_RequiringPlugin(), bp).ok


def test_gate_requires_blueprint_when_requirements_declared():
    result = _gate(_RequiringPlugin(), None)
    assert not result.ok
    assert "no blueprint" in result.reason


def test_gate_without_requirements_ignores_blueprint():
    class _Plain(ValidationPlugin):
        kinds = ["_req_kind"]
        name = "_plain_gate"

        def run(self, driver, logger, component, variant="", context=None):
            return True

    assert _gate(_Plain(), None).ok            # pre-Phase-4 behavior intact
