"""Unit tests — Phase 2 scheduling contract (PlanStep.frequency), the
compare capability gate, and picker-capability declaration
(Capability Engine + Plugin Registry + Execution layer)."""
import plugins  # noqa: F401 — registers all plugins

from discovery.blueprint import Component, WebsiteBlueprint
from discovery.capability_engine import PlanStep, build_plan
from plugins.registry import PluginRegistry
from plugins.validators.compare import ComparePlugin
from plugins.validators.variants import VariantsPlugin
from runner.execution_engine import ExecutionEngine


# ── Frequency scheduling ─────────────────────────────────────────────────────
def test_planstep_frequency_defaults_per_variant():
    step = PlanStep(kind="colors", component=Component(kind="colors", source="pattern"),
                    plugin_name="colors")
    assert step.frequency == "per_variant"
    assert step.to_dict()["frequency"] == "per_variant"


def test_build_plan_carries_plugin_declared_frequency():
    bp = WebsiteBlueprint(components=[
        Component(kind="colors", source="pattern", count=2),
        Component(kind="compare", source="adapter", count=1),
    ])
    plan = build_plan(bp)
    freq = {s.kind: s.frequency for s in plan.steps}
    assert freq["colors"] == "per_variant"
    # Compare now runs inside every variant's own step list (so every
    # variant gets its own compare-page/video validation instead of one
    # combined pass shared by up to 3 variants at the end of the run).
    assert freq["compare"] == "per_variant"


def test_every_registered_plugin_declares_a_valid_frequency():
    # No registered plugin currently declares "once_per_run" (compare moved
    # to "per_variant"); the mechanism itself is still covered directly at
    # the PlanStep/engine level in test_execution_units.py's synthetic fakes.
    seen = set()
    for kind in PluginRegistry.all_kinds():
        for p in PluginRegistry.plugins_for(kind):
            seen.add(p.frequency)
            assert p.frequency in ("per_variant", "once_per_run"), p.name


# ── ComparePlugin capability precheck ────────────────────────────────────────
class _ComparePicker:
    capabilities = frozenset({"compare"})

    def supports(self, cap):
        return cap in self.capabilities


class _NoComparePicker:
    capabilities = frozenset()

    def supports(self, cap):
        return False


class _AttrlessLegacyPicker:
    pass


def _pre(vp, variants):
    return ComparePlugin().precheck(None, None, {"vp": vp, "target_variants": variants})


def test_compare_precheck_requires_declared_capability():
    assert _pre(_ComparePicker(), ["A", "B"]).ok is True
    result = _pre(_NoComparePicker(), ["A", "B"])
    assert result.ok is False
    assert "no compare capability" in result.reason


def test_compare_precheck_requires_two_variants():
    result = _pre(_ComparePicker(), ["A"])
    assert result.ok is False
    assert "≥2" in result.reason
    assert _pre(None, ["A", "B"]).ok is False   # no picker at all


def test_compare_precheck_legacy_attrless_picker_keeps_old_default():
    # Pre-protocol third-party pickers with no declaration: assume-yes,
    # exactly as v2's getattr(vp, "supports_compare", True) behaved.
    assert _pre(_AttrlessLegacyPicker(), ["A", "B"]).ok is True


# ── VariantsPlugin protocol preference ───────────────────────────────────────
class _ProtocolPicker:
    def __init__(self):
        self.used = None

    def select(self, name):
        self.used = "select"
        return True

    def select_and_confirm(self, name):
        self.used = "legacy"
        return True


class _LegacyOnlyPicker:
    def __init__(self):
        self.used = None

    def select_and_confirm(self, name):
        self.used = "legacy"
        return True


def test_variants_plugin_prefers_protocol_select(fake_logger):
    picker = _ProtocolPicker()
    out = VariantsPlugin().run(None, fake_logger, None, variant="A",
                               context={"vp": picker})
    assert picker.used == "select"
    assert out[0]["status"] == "PASS"


def test_variants_plugin_falls_back_to_legacy_surface(fake_logger):
    picker = _LegacyOnlyPicker()
    out = VariantsPlugin().run(None, fake_logger, None, variant="A",
                               context={"vp": picker})
    assert picker.used == "legacy"
    assert out[0]["status"] == "PASS"


# ── ExecutionEngine._declare_picker_capabilities ─────────────────────────────
def _bp(*kinds):
    return WebsiteBlueprint(components=[
        Component(kind=k, source="pattern") for k in kinds])


def test_declares_compare_when_picker_supports_and_two_variants():
    bp = _bp("dom_baseline")
    ExecutionEngine._declare_picker_capabilities(bp, _ComparePicker(), ["A", "B"])
    compare = bp.components_of("compare")
    assert len(compare) == 1
    assert compare[0].source == "adapter"


def test_no_compare_without_capability_or_enough_variants():
    bp = _bp("dom_baseline")
    ExecutionEngine._declare_picker_capabilities(bp, _NoComparePicker(), ["A", "B"])
    assert not bp.has_kind("compare")

    bp2 = _bp("dom_baseline")
    ExecutionEngine._declare_picker_capabilities(bp2, _ComparePicker(), ["A"])
    assert not bp2.has_kind("compare")


def test_declaration_is_idempotent_against_cached_blueprints():
    bp = _bp("dom_baseline", "compare")
    ExecutionEngine._declare_picker_capabilities(bp, _ComparePicker(), ["A", "B"])
    assert len(bp.components_of("compare")) == 1   # not duplicated


def test_legacy_attrless_picker_keeps_v2_assume_yes():
    bp = _bp("dom_baseline")
    ExecutionEngine._declare_picker_capabilities(bp, _AttrlessLegacyPicker(), ["A", "B"])
    assert bp.has_kind("compare")


# ── ExecutionEngine._picker_reset protocol dispatch ──────────────────────────
def test_picker_reset_prefers_protocol():
    calls = []

    class _P:
        def reset(self):
            calls.append("reset")

        def open_panel(self):
            calls.append("open_panel")

    ExecutionEngine._picker_reset(_P())
    assert calls == ["reset"]


def test_picker_reset_legacy_fallback_sequence(monkeypatch):
    monkeypatch.setattr("runner.execution_engine.time.sleep", lambda s: None)
    calls = []

    class _Legacy:
        def click_explore(self, variant=""):
            calls.append("click_explore")

        def open_panel(self):
            calls.append("open_panel")

        def open_change_variant_dialog(self):
            calls.append("open_change_variant_dialog")

        def reset_filters(self):
            calls.append("reset_filters")

    ExecutionEngine._picker_reset(_Legacy())
    assert calls == ["click_explore", "open_panel",
                     "open_change_variant_dialog", "reset_filters"]
