"""
Variants plugin — variant selection as an ordinary capability step.

Variant *discovery* happens once per session inside discovery/analyzer.py
(via the discover_variants hook ExecutionEngine supplies). This plugin
handles the per-variant *selection* step using the shared VariantPage
(context["vp"]) — kept as a real plugin (not a special-cased engine call)
so it's scheduled through the same capability-driven plan as everything
else, in KIND_ORDER right after dom_baseline.
"""
from __future__ import annotations

import time
from typing import Any, Dict, Optional, Tuple

from discovery.blueprint import Component
from plugins.base import PreconditionResult, ValidationPlugin
from plugins.registry import register_plugin


@register_plugin
class VariantsPlugin(ValidationPlugin):
    kinds = ["variants"]
    name = "variants"
    priority = 10

    def precheck(self, driver, component: Component,
                 context: Optional[Dict[str, Any]] = None) -> PreconditionResult:
        """Mirrors run()'s own guard — without a variant picker in context
        there is nothing this plugin can do. Moved into precheck() for a
        proper gate-level SKIP instead of a run() call that only ever
        produces the same SKIP row. run()'s own guard is left in place
        unchanged for direct/legacy callers."""
        if (context or {}).get("vp") is None:
            return PreconditionResult(False, "no variant picker in context")
        return PreconditionResult(True)

    def run(self, driver, logger, component: Component, variant: str = "",
            context: Optional[Dict[str, Any]] = None) -> Any:
        vp = (context or {}).get("vp")
        if vp is None:
            return [{"name": "select_variant", "status": "SKIP", "reason": "no variant picker in context"}]

        blueprint = (context or {}).get("blueprint")

        # No real, verified variant to select for this pass. ExecutionEngine.
        # _resolve_target_variants() (runner/execution_engine.py) falls back
        # to a single implicit whole-page pseudo-name — tagged "source":
        # "implicit_whole_page" in blueprint.variant_map — exactly when
        # variant DISCOVERY (discovery/variant_discovery.py) could not
        # confirm any real variant-selection UI. discovery/component_
        # classifier.py's _classify_variants() can still independently tag a
        # "variants" Component from the entry control's bare DOM presence
        # (a planning signal only — it never opens the panel or confirms a
        # name), so this plugin can be scheduled even when blueprint.variants
        # is empty. Calling vp.select() with the fabricated pseudo-name in
        # that case can only ever produce a spurious "card/element not
        # found" — not a genuine capability result — so this reports an
        # honest SKIP instead of a false FAIL, mirroring the "no vp in
        # context" SKIP immediately above. A real per-variant loop (is_
        # implicit=False) is completely unaffected: blueprint.variant_map
        # only carries this source for the fabricated implicit name.
        variant_entry = (blueprint.variant_map or {}).get(variant) if blueprint is not None else None
        if isinstance(variant_entry, dict) and variant_entry.get("source") == "implicit_whole_page":
            return [{
                "name": "select_variant", "status": "SKIP",
                "reason": "no verified variant-selection UI was discovered for this "
                          "page — nothing real to select (see the Variant Map)",
            }]

        # --- FOVE hook (additive, independent) ------------------------------
        # Captured strictly BEFORE the real selection call below and, when
        # selection succeeds, strictly AFTER it — never overlapping or
        # interleaved with vp.select()/select_and_confirm() itself. This
        # plugin is the first capability step in KIND_ORDER every other
        # step for this variant depends on, so any interference here risks
        # silently invalidating every downstream capability's result for
        # this variant (they would all validate against the wrong
        # configuration), not merely this one check — a materially bigger
        # consequence than the same class of mistake anywhere else in the
        # Functional Outcome roadmap. The strict before/then-select/then-
        # after ordering is what keeps that risk contained; see
        # _fove_before/_fove_after for the rest of the isolation discipline
        # every other FOVE hook already follows (flag-gated, try/except-
        # wrapped, never able to replace the real result).
        # Sub-step timing (Performance Investigation, 2026-08-03): the
        # module-level TIMING line execution_engine.py already logs for
        # "variants" is one aggregate number — it cannot distinguish a slow
        # FOVE capture from a slow real selection from a slow reconciliation
        # pass. These four are purely additive (logged via logger.timing(),
        # the same sink/format the module-level number already uses) and
        # never change control flow, ok/reconciliation_status, or what gets
        # captured/compared — see logger.timing()'s docstring.
        _t0 = time.perf_counter()
        capture, before = None, None
        try:
            capture, before = self._fove_before(driver, blueprint, logger)
        except Exception as fove_exc:
            logger.warning(f"FOVE observation failed (non-fatal): {fove_exc}",
                           variant=variant, module="FOVE")
        logger.timing("variants.fove_before", time.perf_counter() - _t0)

        try:
            # Universal protocol first (Phase 2); legacy surface for
            # transitional pickers.
            _t0 = time.perf_counter()
            if hasattr(vp, "select"):
                ok = vp.select(variant)
            else:
                ok = vp.select_and_confirm(variant)
            logger.timing("variants.select", time.perf_counter() - _t0)

            reconciliation_status = None
            if ok:
                try:
                    _t0 = time.perf_counter()
                    reconciliation_status = self._fove_after(capture, before, variant, logger)
                    logger.timing("variants.fove_after", time.perf_counter() - _t0)
                except Exception as fove_exc:
                    logger.warning(f"FOVE observation failed (non-fatal): {fove_exc}",
                                   variant=variant, module="FOVE")
        finally:
            # Batch boundary (2026-08-02): this batch's frozen window
            # (opened inside _fove_before) must close regardless of
            # whether the real selection raises, or reports `ok=False` —
            # a normal, non-exceptional outcome that skips _fove_after()
            # entirely — see environment.py's identical comment and
            # discovery/verification.py's module docstring.
            _t0 = time.perf_counter()
            if capture is not None:
                capture.close()
            logger.timing("variants.fove_close", time.perf_counter() - _t0)
        # --- end FOVE hook ---------------------------------------------------

        result = [{"name": "select_variant", "status": "PASS" if ok else "FAIL"}]
        return self.fold_reconciliation(result, reconciliation_status, component, variant, logger)

    # ── FOVE observation (additive; independent of the real selection
    # above) — off by default (config.json: "functional_outcome.enabled").
    #
    # Scope note (Step 5c, Functional Outcome roadmap): only the
    # "corroborating evidence of a distinct configuration" tier from
    # EXPECTED_OUTCOMES["variants"]'s scalar_equals entry is implemented
    # here — via self_consistency, exactly like environment.py's own
    # before/after pattern — never the exact-identity-match tier
    # (target_match against the variant's own name). A design review
    # surfaced a real false-positive risk in that stronger tier: even when
    # a plausible runtime-API "current variant" getter is discovered, there
    # is no safe way to know its return-value FORMAT (an internal code, ID,
    # or index would look like a permanent mismatch on an otherwise-
    # correctly-working site) matches the variant's own display name
    # without a dedicated discovery-layer effort to correlate the two —
    # out of scope here, and not worth risking a false DEFECT_CONFIRMED
    # over. The n_way_distinctness shape (aggregate, cross-variant) is
    # deferred entirely — it needs captures accumulated across separate
    # run() calls, which this plugin (a shared, process-lifetime singleton
    # reused across variants and, in parallel mode, real concurrent
    # threads) cannot safely hold; that check belongs at a whole-run,
    # post-execution layer (the same shape as engines/functional_outcome/
    # regression.py), not inside this plugin.
    def _fove_before(self, driver, blueprint, logger) -> Tuple[Any, Any]:
        """Returns (capture_or_None, before_state_or_None). Never raises —
        every early-out degrades to (None, None), which _fove_after treats
        as "nothing to reconcile", not an error.

        Delegates to ValidationPlugin.fove_single_capture_before() —
        this shape was duplicated verbatim in environment.py's own
        _fove_before() until both were promoted to the shared base-class
        helper (Phase 8 Medium: FOVE plugin boilerplate duplication,
        2026-08). Kept as a real method here (not inlined at the call
        site in run()) since tests/unit/test_variants_fove_integration.py
        monkeypatches VariantsPlugin._fove_before/_fove_after directly."""
        return self.fove_single_capture_before(driver, blueprint, logger, "variant_select")

    def _fove_after(self, capture, before, variant: str, logger) -> Optional[str]:
        """Called only when the real selection in run() reported success —
        a failed selection has nothing meaningful to compare against.
        Returns the reconciled PASS/WARNING/FAIL/SKIP verdict, or None when
        there's nothing to reconcile (disabled, init failed, or the oracle
        found no evidence at all).

        Delegates to ValidationPlugin.fove_single_capture_after() — see
        _fove_before()'s own docstring for why this stays a thin wrapper
        rather than being inlined away."""
        return self.fove_single_capture_after(
            capture, before, logger, variant, "variant_select",
            "variants", "for this selection",
        )
