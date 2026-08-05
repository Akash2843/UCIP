"""Unit tests — engines/functional_outcome/oracles/__init__.py's
SHAPE_ORACLES dispatch table (Step 4 of the Functional Outcome roadmap).

Pure routing metadata: these tests only confirm a shape maps to the right
oracle MODULE(s), never re-test what those modules already validate in
their own dedicated test files (test_self_consistency_oracle.py,
test_runtime_api_crosscheck_oracle.py, test_accessory_conflict_oracle.py).
"""
from engines.functional_outcome.oracles import (
    SHAPE_ORACLES,
    accessory_conflict_crosscheck,
    oracles_for_shape,
    runtime_api_crosscheck,
    self_consistency,
    target_match,
)


def test_n_way_distinctness_routes_to_self_consistency():
    assert oracles_for_shape("n_way_distinctness") == (self_consistency,)


def test_boolean_flag_routes_to_both_applicable_oracles():
    """Mirrors what plugins/validators/toggles.py's existing _fove_observe
    already does today — it calls both self_consistency (is 'open'
    distinguishable from 'closed'?) and runtime_api_crosscheck (does the
    paired getter agree?) for the same boolean_flag-shaped probe."""
    assert oracles_for_shape("boolean_flag") == (self_consistency, runtime_api_crosscheck)


def test_collection_membership_routes_to_accessory_conflict_crosscheck():
    assert oracles_for_shape("collection_membership") == (accessory_conflict_crosscheck,)


def test_scalar_equals_and_composite_multi_field_route_to_target_match():
    """The gap flagged when Step 4 first shipped — closed in the very
    next step, not left open: both shapes now route to the new
    target_match oracle, which evaluates discovery/verification.py's
    Step 3 matched_target field against an already-captured state."""
    assert oracles_for_shape("scalar_equals") == (target_match,)
    assert oracles_for_shape("composite_multi_field") == (target_match,)


def test_unknown_shape_never_raises():
    assert oracles_for_shape("not_a_real_shape") == ()
    assert oracles_for_shape("") == ()
    assert oracles_for_shape(None) == ()  # type: ignore[arg-type]


def test_every_shape_capability_engine_declares_has_a_routed_oracle():
    """Cross-check against Step 1's actual table: every shape used by
    discovery.capability_engine.EXPECTED_OUTCOMES must resolve to a real
    oracle here — with target_match closing the last gap, there is no
    longer an honest-absence exception to carve out. Catches drift
    between the two tables if either changes later without the other."""
    from discovery.capability_engine import EXPECTED_OUTCOMES

    used_shapes = {o.shape for outcomes in EXPECTED_OUTCOMES.values() for o in outcomes}
    for shape in used_shapes:
        assert shape in SHAPE_ORACLES and oracles_for_shape(shape), (
            f"shape {shape!r} is used in EXPECTED_OUTCOMES but has no "
            "routed oracle in SHAPE_ORACLES"
        )
