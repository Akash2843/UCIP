"""
engines/rca — Root Cause Analysis (Phase 4).

Implements docs/RCA_ARCHITECTURE_PROPOSAL.md exactly: given one "effect"
(a non-PASS/SKIP check, a FOVE regression, or an AI-Assisted finding),
classify it into a closed taxonomy of root-cause categories, each backed
by concrete evidence citations, or honestly report "unclassified" when no
correlator fires. Never re-probes the live site, never re-judges an
already-calibrated verdict, never fabricates a conclusion without a
traceable evidence_ref.

Package layout (mirrors engines/ai_assisted/'s proven shape):
    findings.py     -- taxonomy constants + RootCauseFinding/RootCauseAssessment
    evidence.py     -- Effect enumeration (Stage 0), EvidenceIndex (built once
                       per run), EffectContext (a cheap per-effect view into it)
    correlators.py  -- the correlation logic itself (Stage 2)
    assessor.py     -- RCAAssessor, the single public facade

Four correlators ship in this initial implementation -- one per taxonomy
category with a concrete, non-speculative evidence signature available
today (site_behavioral_regression, rendering_state_desync,
runtime_api_instability, coverage_gap). Three named categories have no
correlator yet:
  - engine_defect: the one known example that motivated this category
    (Accessories' nested-dict status bug) is already fixed; there is no
    current known-bad-shape signature left to detect generically.
  - state_leakage: discovery/vehicle_state_guard.py.reset_active_toggles()
    already returns structured per-toggle results, but
    runner/execution_engine.py's caller discards that return value today
    -- it never reaches the report. Enabling this correlator needs a
    small, separate, explicitly-approved change to capture that value
    into VariantResult; it is not part of this phase.
  - environmental_flake: the only defensible signal ("no other tier
    corroborates, but this still feels like transient noise") would
    require an invented keyword/heuristic guess. Per this project's
    "prefer Unclassified over an unsupported conclusion" discipline,
    effects that don't match anything else stay unclassified rather than
    force this category to fire on a guess.

Because every one of these three categories currently has zero
correlators, none of them can appear in a RootCauseAssessment yet --
consistent with the architecture's own rule that "a category with zero
correlators is not a category, it's a wish." The names stay reserved in
the closed taxonomy for when a real correlator is built for them.
"""
