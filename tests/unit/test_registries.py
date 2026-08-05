"""Unit tests — plugins/registry.py and adapters/registry.py
(Plugin Registry + Adapter Layer)."""
import plugins  # noqa: F401 — registers all shipped plugins
import adapters  # noqa: F401 — registers all shipped adapters

from adapters.base import ConfiguratorAdapter
from adapters.registry import AdapterRegistry, register_adapter
from plugins.base import PreconditionResult, ValidationPlugin
from plugins.registry import PluginRegistry, register_plugin


# ── Plugin registry ──────────────────────────────────────────────────────────
def test_shipped_plugins_cover_expected_kinds():
    kinds = PluginRegistry.all_kinds()
    for kind in ("dom_baseline", "variants", "colors", "doors", "windows",
                 "orvm", "lights", "wheels", "hotspots", "toggle_generic",
                 "accessories", "interior", "environment", "views",
                 "one3d_api", "compare", "feature_cluster", "radio_group",
                 "tabs", "carousels", "sliders", "dropdowns", "galleries",
                 "videos", "modals"):
        assert kind in kinds, f"no plugin registered for kind '{kind}'"


def test_plugins_for_unknown_kind_is_empty():
    assert PluginRegistry.plugins_for("definitely_not_a_kind") == []


def test_plugins_for_sorts_by_priority():
    @register_plugin
    class _LowPri(ValidationPlugin):
        kinds = ["_test_sort_kind"]
        name = "low"
        priority = 90

        def run(self, driver, logger, component, variant="", context=None):
            return True

    @register_plugin
    class _HighPri(ValidationPlugin):
        kinds = ["_test_sort_kind"]
        name = "high"
        priority = 5

        def run(self, driver, logger, component, variant="", context=None):
            return True

    matches = PluginRegistry.plugins_for("_test_sort_kind")
    assert [p.name for p in matches] == ["high", "low"]


def test_plugin_default_precheck_is_compatible():
    plugin = PluginRegistry.plugins_for("dom_baseline")[0]
    result = plugin.precheck(driver=None, component=None, context=None)
    assert isinstance(result, PreconditionResult)
    assert result.ok is True


# ── ValidationPlugin.expected_outcomes_for (Step 2) ─────────────────────────
from discovery.blueprint import Component  # noqa: E402
from discovery.capability_engine import (  # noqa: E402
    CapabilityEntry,
    EXPECTED_OUTCOMES,
    ExpectedOutcomeEntry,
)

_dom_baseline = lambda: PluginRegistry.plugins_for("dom_baseline")[0]  # noqa: E731


class _FakePlan:
    def __init__(self, matrix):
        self.capability_matrix = matrix


def test_expected_outcomes_for_no_context_returns_empty():
    plugin = _dom_baseline()
    assert plugin.expected_outcomes_for(Component(kind="doors", source="pattern")) == []


def test_expected_outcomes_for_context_without_plan_returns_empty():
    plugin = _dom_baseline()
    assert plugin.expected_outcomes_for(
        Component(kind="doors", source="pattern"), context={"blueprint": object()},
    ) == []


def test_expected_outcomes_for_no_matching_capability_returns_empty():
    plugin = _dom_baseline()
    plan = _FakePlan([CapabilityEntry(capability="colors", verification_method="x",
                                       confidence=1.0)])
    assert plugin.expected_outcomes_for(
        Component(kind="doors", source="pattern"), context={"plan": plan},
    ) == []


def test_expected_outcomes_for_returns_the_declared_entries():
    plugin = _dom_baseline()
    entry = CapabilityEntry(capability="doors", verification_method="pattern_dom_match",
                            confidence=0.9, expected_outcomes=list(EXPECTED_OUTCOMES["doors"]))
    plan = _FakePlan([entry])
    result = plugin.expected_outcomes_for(
        Component(kind="doors", source="pattern"), context={"plan": plan},
    )
    assert result == EXPECTED_OUTCOMES["doors"]
    assert all(isinstance(o, ExpectedOutcomeEntry) for o in result)


def test_expected_outcomes_for_never_raises_on_malformed_context():
    plugin = _dom_baseline()
    component = Component(kind="doors", source="pattern")
    # A "plan" that isn't plan-shaped at all — must degrade, never raise.
    assert plugin.expected_outcomes_for(component, context={"plan": "not a plan"}) == []
    assert plugin.expected_outcomes_for(component, context={"plan": 42}) == []
    assert plugin.expected_outcomes_for(component, context="not even a dict") == []


# ── ValidationPlugin.reconcile_findings (Step 5) ────────────────────────────
def _row(verdict, confidence=0.0):
    return {"confidence_result": {"verdict": verdict, "confidence": confidence}}


def test_reconcile_findings_empty_input_is_skip():
    plugin = _dom_baseline()
    assert plugin.reconcile_findings([]) == "SKIP"
    assert plugin.reconcile_findings(None) == "SKIP"


def test_reconcile_defect_confirmed_maps_to_fail():
    plugin = _dom_baseline()
    assert plugin.reconcile_findings([_row("defect_confirmed", 0.9)]) == "FAIL"


def test_reconcile_functionally_consistent_maps_to_pass():
    plugin = _dom_baseline()
    assert plugin.reconcile_findings([_row("functionally_consistent", 0.8)]) == "PASS"


def test_reconcile_not_evaluable_with_weak_evidence_is_warning():
    plugin = _dom_baseline()
    assert plugin.reconcile_findings([_row("not_evaluable", 0.3)]) == "WARNING"


def test_reconcile_not_evaluable_with_zero_evidence_is_skip():
    plugin = _dom_baseline()
    assert plugin.reconcile_findings([_row("not_evaluable", 0.0)]) == "SKIP"


def test_reconcile_worst_verdict_wins_across_multiple_findings():
    plugin = _dom_baseline()
    rows = [_row("functionally_consistent"), _row("not_evaluable", 0.4), _row("defect_confirmed")]
    assert plugin.reconcile_findings(rows) == "FAIL"

    rows_no_fail = [_row("functionally_consistent"), _row("not_evaluable", 0.4)]
    assert plugin.reconcile_findings(rows_no_fail) == "WARNING"


def test_reconcile_findings_ignores_rows_without_confidence_result():
    """A row from an oracle that classifies directly (e.g.
    accessory_conflict_crosscheck's ConflictFinding-derived rows, which
    carry no confidence_result key at all) is skipped rather than guessed
    at — never crashes, never fabricates a verdict from a shape this
    function doesn't recognize."""
    plugin = _dom_baseline()
    assert plugin.reconcile_findings([{"kind": "conflict_fired", "is_defect": False}]) == "SKIP"


def test_reconcile_findings_never_raises_on_garbage_input():
    plugin = _dom_baseline()
    assert plugin.reconcile_findings(["not", "a", "list", "of", "dicts"]) == "SKIP"
    assert plugin.reconcile_findings([{"confidence_result": "not a dict"}]) == "SKIP"
    assert plugin.reconcile_findings([{"confidence_result": {"verdict": None}}]) == "SKIP"


# ── Adapter registry ─────────────────────────────────────────────────────────
def test_msil_nexa_adapter_is_registered():
    names = [a.name for a in AdapterRegistry.all()]
    assert "msil_nexa" in names


def test_adapter_registration_and_isolation():
    before = len(AdapterRegistry.all())

    @register_adapter
    class _FakeAdapter(ConfiguratorAdapter):
        name = "_test_adapter"

        def discover_variants(self, driver, logger):
            return object(), []

    all_now = AdapterRegistry.all()
    assert len(all_now) == before + 1
    assert any(a.name == "_test_adapter" for a in all_now)
    # AdapterRegistry.all() returns a copy — mutating it never mutates the registry
    all_now.clear()
    assert len(AdapterRegistry.all()) == before + 1


def test_adapter_contract_is_abstract():
    import pytest
    with pytest.raises(TypeError):
        ConfiguratorAdapter()  # abstract discover_variants
