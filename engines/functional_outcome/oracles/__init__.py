"""
engines/functional_outcome/oracles/ — FOVE's active outcome oracles.
Each module is a pure-data consumer of engines.functional_outcome.
state_capture.CapturedState objects, producing
engines.functional_outcome.confidence.Evidence for the shared Confidence
Engine to score. No oracle here talks to a live driver directly — that
happens once, in state_capture.py, upstream of all of them.

Shipped: self_consistency, runtime_api_crosscheck, accessory_conflict_crosscheck,
target_match.
Deferred (needs a new surface_map.py — a separate, dedicated design/test
effort in its own right): cross_surface.

Step 4 (Functional Outcome roadmap): SHAPE_ORACLES routes a capability's
declared expected_state_shape (discovery.capability_engine.
ExpectedOutcomeEntry.shape) to the oracle module(s) that evaluate it —
pure routing metadata, no new evidence-scoring logic. Deliberately routes
to a MODULE, not one specific function inside it: each module exposes more
than one entry point for slightly different evidence shapes (e.g.
self_consistency has both check_pair, for one specific pair, and
check_capability, for many captures at once) — the caller, which knows
which captures it actually has in hand, picks the right one. This table
only answers "which oracle family", never "how to call it"; the oracles'
argument shapes (a list of captures / a before-after pair / two
list-valued getter snapshots / one captured state plus a target) genuinely
differ, and a single wrapper signature over all of them would only
obscure that, not simplify it.
"""
from engines.functional_outcome.oracles import (
    accessory_conflict_crosscheck,
    runtime_api_crosscheck,
    self_consistency,
    target_match,
)

SHAPE_ORACLES = {
    "n_way_distinctness": (self_consistency,),
    "boolean_flag": (self_consistency, runtime_api_crosscheck),
    "collection_membership": (accessory_conflict_crosscheck,),
    "scalar_equals": (target_match,),
    "composite_multi_field": (target_match,),
}


def oracles_for_shape(shape: str):
    """The oracle module(s) that evaluate `shape`, as a tuple — empty when
    none exist yet (honest absence, never a fabricated match). Never
    raises: an unrecognised or malformed shape degrades to ()."""
    try:
        return SHAPE_ORACLES.get(shape, ())
    except Exception:
        return ()
