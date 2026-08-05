"""Unit tests — discovery/capability_engine.py (Capability Engine).

Uses the real PluginRegistry (populated by importing plugins) so the
component→plugin matching is exercised end-to-end.
"""
import plugins  # noqa: F401 — import side effect registers all plugins

from discovery import pattern_library as pl
from discovery.blueprint import Component, WebsiteBlueprint
from discovery.capability_engine import (
    DYNAMICALLY_RESOLVED_KINDS,
    EXPECTED_OUTCOMES,
    build_plan,
    total_estimate,
)

_VALID_SHAPES = {
    "boolean_flag", "scalar_equals", "collection_membership",
    "composite_multi_field", "n_way_distinctness",
}
_VALID_GRANULARITIES = {"per_action", "aggregate"}


def _bp(*kinds):
    return WebsiteBlueprint(components=[
        Component(kind=k, source="pattern", count=2) for k in kinds
    ])


def test_matched_kinds_become_steps_in_kind_order():
    # Deliberately shuffled input; the plan must follow pattern_library.KIND_ORDER.
    bp = _bp("compare", "doors", "colors", "dom_baseline")
    plan = build_plan(bp)
    assert [s.kind for s in plan.steps] == ["dom_baseline", "colors", "doors", "compare"]
    assert plan.new_components == []
    # Every step records the plugin that will handle it.
    assert all(s.plugin_name for s in plan.steps)


def test_unmatched_kind_reported_not_dropped_not_forced():
    bp = _bp("dom_baseline", "hologram_projector")
    plan = build_plan(bp)
    assert [s.kind for s in plan.steps] == ["dom_baseline"]
    assert [c.kind for c in plan.new_components] == ["hologram_projector"]
    assert any("hologram_projector" in r for r in plan.recommendations)
    assert any("plugins/validators/" in r for r in plan.recommendations)


def test_unknown_kind_sorts_after_known_kinds():
    bp = _bp("feature_cluster", "dom_baseline")
    plan = build_plan(bp)
    # feature_cluster is in KIND_ORDER; both known → ordered accordingly
    assert plan.steps[0].kind == "dom_baseline"
    assert pl.KIND_ORDER.index("dom_baseline") < pl.KIND_ORDER.index("feature_cluster")


def test_estimates_accumulate_and_scale():
    bp = _bp("dom_baseline", "colors", "environment")
    plan = build_plan(bp, animation_wait=2.0)
    assert plan.estimated_checks > 0
    assert plan.estimated_seconds > 0
    checks, seconds = total_estimate(plan, variant_count=3)
    assert checks == plan.estimated_checks * 3
    assert seconds == plan.estimated_seconds * 3
    # variant_count is floored at 1 — a 0-variant plan never estimates 0 work
    checks0, _ = total_estimate(plan, variant_count=0)
    assert checks0 == plan.estimated_checks


def test_plan_to_dict_schema():
    plan = build_plan(_bp("dom_baseline", "mystery_kind"))
    d = plan.to_dict()
    for key in ("steps", "new_components", "recommendations",
                "estimated_checks_per_variant", "estimated_seconds_per_variant"):
        assert key in d
    assert d["steps"][0]["kind"] == "dom_baseline"
    assert d["new_components"][0]["kind"] == "mystery_kind"


# ── Expected Outcome table (Step 1) ─────────────────────────────────────────

def test_curated_kinds_have_well_formed_expected_outcomes():
    """Every declared entry uses only the agreed shape/granularity
    vocabulary and carries a non-empty functional_outcome — catches a
    typo'd shape/granularity string that would otherwise silently fail
    to dispatch once a later step consumes this table."""
    assert EXPECTED_OUTCOMES  # the table isn't accidentally empty
    for kind, outcomes in EXPECTED_OUTCOMES.items():
        assert outcomes, f"{kind} has an empty list — should be absent, not empty"
        for outcome in outcomes:
            assert outcome.shape in _VALID_SHAPES, (kind, outcome.shape)
            assert outcome.granularity in _VALID_GRANULARITIES, (kind, outcome.granularity)
            assert outcome.functional_outcome, f"{kind} entry has no functional_outcome text"


def test_n_option_capabilities_declare_both_granularities():
    """Finding 1 (capability validation pass): colors/environment/views/
    interior/variants each need a per_action claim AND an aggregate
    distinctness claim — not one or the other. Locks that both survive."""
    for kind in ("colors", "environment", "views", "interior", "variants"):
        shapes = {(o.granularity) for o in EXPECTED_OUTCOMES[kind]}
        assert "per_action" in shapes, kind
        assert "aggregate" in shapes, kind
        aggregate = [o for o in EXPECTED_OUTCOMES[kind] if o.granularity == "aggregate"][0]
        assert aggregate.shape == "n_way_distinctness"


def test_boolean_flag_capabilities_declare_both_actions():
    """Finding 3: the unit of evaluation is the action, not the component
    — doors/windows/orvm/lights/wheels/hotspots each declare exactly two
    per_action boolean_flag entries with opposite target predicates."""
    for kind in ("doors", "windows", "orvm", "lights", "wheels", "hotspots"):
        outcomes = EXPECTED_OUTCOMES[kind]
        assert len(outcomes) == 2, kind
        assert all(o.shape == "boolean_flag" and o.granularity == "per_action"
                   for o in outcomes)
        targets = {o.target_predicate for o in outcomes}
        assert targets == {"becomes(true)", "becomes(false)"}, kind


def test_accessories_declares_add_and_remove_with_opposite_predicates():
    outcomes = EXPECTED_OUTCOMES["accessories"]
    targets = {o.target_predicate for o in outcomes}
    assert targets == {"contains(selected_item)", "not_contains(selected_item)"}
    assert all(o.shape == "collection_membership" for o in outcomes)


def test_orvm_and_wheels_both_declare_the_known_unreliable_getter_caveat():
    """docs/FLIGHT_RECORDER_DESIGN.md (RUNTIME_API_MISMATCH row): "ORVM/WHEEL
    deliberately excluded — their getters are already documented as
    unreliable and no longer checked." Both kinds, not just one, must
    carry this caveat — locks the review-checkpoint fix that caught wheels
    missing it on the first pass."""
    for kind in ("orvm", "wheels"):
        outcomes = EXPECTED_OUTCOMES[kind]
        assert all(o.allowed_variations for o in outcomes), kind
        assert any("unreliable" in v for o in outcomes for v in o.allowed_variations), kind


def test_doors_and_lights_do_not_carry_the_unreliable_getter_caveat():
    """The same source doc lists DOORS/LIGHTS as the kinds whose getters
    ARE trusted/checked — the caveat must stay specific to orvm/wheels,
    not spread to every boolean_flag kind by copy-paste."""
    for kind in ("doors", "lights"):
        outcomes = EXPECTED_OUTCOMES[kind]
        assert not any(o.allowed_variations for o in outcomes), kind


def test_runtime_api_kinds_are_dynamically_resolved_not_undeclared():
    """Finding 2: runtime_api/one3d_api cannot be declared statically —
    confirms they're absent from EXPECTED_OUTCOMES for a documented
    reason, not by oversight, and that the two facts stay consistent."""
    assert DYNAMICALLY_RESOLVED_KINDS == frozenset({"runtime_api", "one3d_api"})
    for kind in DYNAMICALLY_RESOLVED_KINDS:
        assert kind not in EXPECTED_OUTCOMES


def test_uncurated_kind_gets_no_expected_outcomes_not_a_crash():
    """A kind with no declared outcome (generic-component kinds,
    dom_baseline, feature_cluster, ...) must degrade to an empty list,
    never raise and never fabricate a claim."""
    bp = _bp("modals", "carousels", "dom_baseline", "feature_cluster")
    plan = build_plan(bp)
    for entry in plan.capability_matrix:
        assert entry.expected_outcomes == []


def test_build_plan_populates_expected_outcomes_on_matched_components():
    bp = _bp("doors", "colors")
    plan = build_plan(bp)
    by_kind = {e.capability: e for e in plan.capability_matrix}
    assert len(by_kind["doors"].expected_outcomes) == 2
    assert len(by_kind["colors"].expected_outcomes) == 2
    # Population happens regardless of whether a plugin ultimately matches —
    # pure declarative data, independent of scheduling.
    assert by_kind["doors"].supported is True


def test_expected_outcomes_survive_to_dict():
    bp = _bp("doors")
    plan = build_plan(bp)
    d = plan.to_dict()
    entry = d["capability_matrix"][0]
    assert "expected_outcomes" in entry
    assert len(entry["expected_outcomes"]) == 2
    first = entry["expected_outcomes"][0]
    for key in ("shape", "granularity", "functional_outcome", "target_predicate",
                "evidence_requirements", "allowed_variations", "failure_conditions"):
        assert key in first


def test_expected_outcomes_never_name_a_manufacturer_or_vendor():
    """Universality guard for this table specifically — the manufacturer
    ratchet doesn't scan capability_engine.py's data literals by content,
    only by filename-level violations, so this is a direct, local check."""
    import re
    forbidden = re.compile(r"nexa|msil|one3d|ONE3D", re.IGNORECASE)
    for kind, outcomes in EXPECTED_OUTCOMES.items():
        for outcome in outcomes:
            for text in (outcome.functional_outcome, outcome.target_predicate,
                         *outcome.allowed_variations, *outcome.failure_conditions,
                         *outcome.evidence_requirements):
                assert not forbidden.search(text), (kind, text)
