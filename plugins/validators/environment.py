"""Environment/background plugin — thin adapter over the existing EnvironmentPage."""
from __future__ import annotations

from typing import Any, Dict, Optional

from discovery.blueprint import Component
from pages.environment_page import EnvironmentPage
from plugins.base import PreconditionResult, ValidationPlugin
from plugins.registry import register_plugin


@register_plugin
class EnvironmentPlugin(ValidationPlugin):
    kinds = ["environment"]
    name = "environment"
    priority = 25

    def precheck(self, driver, component: Component,
                 context: Optional[Dict[str, Any]] = None) -> PreconditionResult:
        """validate_all_environments() unconditionally re-opens the panel via
        _PANEL_BTN_CSS before every single environment it tests — when that
        button is missing it currently calls logger.fail() once per
        environment (a real, repeated false FAIL, not a graceful skip).
        Confirming the button is live before run() turns that into one
        clean SKIP instead."""
        sel = component.selectors or {}
        css = sel.get("panel_btn", EnvironmentPage._PANEL_BTN_CSS)
        if not css:
            return PreconditionResult(False, "no environment panel button configured")
        try:
            if driver.query_selector_all(css):
                return PreconditionResult(True)
        except Exception as exc:
            return PreconditionResult(False, f"environment panel-button check raised: {exc}")
        return PreconditionResult(False, "environment panel button not present")

    def run(self, driver, logger, component: Component, variant: str = "",
            context: Optional[Dict[str, Any]] = None) -> Any:
        page = EnvironmentPage(driver, logger)
        sel = component.selectors or {}
        page._ENVIRONMENTS = sel.get("environments", page._ENVIRONMENTS)
        page._PANEL_BTN_CSS = sel.get("panel_btn", page._PANEL_BTN_CSS)
        page._CARD_CSS = sel.get("card_css", page._CARD_CSS)
        page._ACTIVE_CLASS = sel.get("active_class", page._ACTIVE_CLASS)
        page._LOADING_SCREEN_CSS = sel.get("loading_screen", page._LOADING_SCREEN_CSS)

        blueprint = (context or {}).get("blueprint")

        # --- FOVE hook (additive, independent) ----------------------
        # Split across two call sites (before the real validation, after
        # it) since the "before" state must be captured before
        # validate_all_environments() runs — unlike toggles.py's single
        # post-hoc probe, this can't be one call wrapped in one
        # try/except. Each half gets its own guard so a crash on either
        # side can never propagate out of run() or replace `result` —
        # at most, when reconciliation is explicitly enabled (off by
        # default), the second half ADDS one extra check entry alongside
        # whatever validate_all_environments() already decided.
        capture, before = None, None
        try:
            capture, before = self._fove_before(driver, blueprint, logger)
        except Exception as fove_exc:
            logger.warning(f"FOVE observation failed (non-fatal): {fove_exc}",
                           variant=variant, module="FOVE")

        try:
            result = page.validate_all_environments(variant=variant)   # UNCHANGED — the only thing that decides PASS/FAIL

            reconciliation_status = None
            try:
                reconciliation_status = self._fove_after(capture, before, logger, variant)
            except Exception as fove_exc:
                logger.warning(f"FOVE observation failed (non-fatal): {fove_exc}",
                               variant=variant, module="FOVE")
        finally:
            # Batch boundary (2026-08-02): this batch's frozen window
            # (opened inside _fove_before) must close regardless of
            # whether validate_all_environments() or _fove_after() itself
            # raises — see discovery/verification.py's module docstring
            # and StateCapture's own for why an unclosed batch means a
            # getter this run proved slow never reaches the shared
            # registry. Deliberately NOT inside _fove_after() itself: this
            # method is skipped in variants.py's analogous hook when its
            # real action reports failure, so closing must live here,
            # unconditionally, not inside a method that isn't always called.
            if capture is not None:
                capture.close()
        # --- end FOVE hook -------------------------------------------

        return self.fold_reconciliation(result, reconciliation_status, component, variant, logger)

    # ── FOVE observation (additive; independent of the DOM validation
    # above) ─────────────────────────────────────────────────────────────
    # Off by default (config.json: "functional_outcome.enabled").
    #
    # EnvironmentPage exposes exactly one public entry point —
    # validate_all_environments() — with panel-open/select/verify all
    # private, frozen internals (unlike ColorPage, which exposes a public
    # expand_panel/discover_colors/select_color/validate_color/
    # collapse_panel step interface that plugins/validators/colors.py
    # re-orchestrates from outside). Reaching into EnvironmentPage's
    # private methods to build the same per-option capture loop colors.py
    # uses would mean touching page-object internals in a way colors.py's
    # public-methods-only approach never needed to. Given that structural
    # constraint, this captures ONE state before the whole environments
    # pass and ONE after, scored via self_consistency.check_pair() rather
    # than check_capability() — a coarser signal than colors.py's true
    # per-option distinctness check (it answers "did testing environments
    # have ANY observable effect at all", not "are Day/Night/Studio
    # individually distinguishable from each other"), but the closest one
    # available without touching what's declared frozen.
    def _fove_before(self, driver, blueprint, logger):
        """Returns (capture_or_None, before_state_or_None). Never raises —
        every early-out degrades to (None, None), which _fove_after treats
        as "nothing to reconcile", not an error.

        Delegates to ValidationPlugin.fove_single_capture_before() —
        this shape was duplicated verbatim from variants.py's own
        _fove_before() until both were promoted to the shared base-class
        helper (Phase 8 Medium: FOVE plugin boilerplate duplication,
        2026-08). Kept as a real method here (not inlined at the call
        site in run()) since tests/unit/test_environment_fove_
        integration.py monkeypatches EnvironmentPlugin._fove_before/
        _fove_after directly."""
        return self.fove_single_capture_before(driver, blueprint, logger, "environment_test")

    def _fove_after(self, capture, before, logger, variant: str) -> Optional[str]:
        """Returns the reconciled PASS/WARNING/FAIL/SKIP verdict, or None
        when there's nothing to reconcile (disabled, init failed, or the
        oracle found no evidence at all).

        Delegates to ValidationPlugin.fove_single_capture_after() — see
        _fove_before()'s own docstring for why this stays a thin wrapper
        rather than being inlined away."""
        return self.fove_single_capture_after(
            capture, before, logger, variant, "environment_test",
            "environment", "across the environment-testing pass",
        )
