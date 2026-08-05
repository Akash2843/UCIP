"""Views plugin — thin adapter over the existing ViewPage.

ViewPage's internal logic is untouched; only the view config (name+selector
pairs) is overridden from whatever discovery found, defaulting to ViewPage's
own class constant when discovery found nothing better — the same pattern
ColorsPlugin/EnvironmentPlugin already use.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from discovery.blueprint import Component
from pages.view_page import ViewPage
from plugins.base import ValidationPlugin
from plugins.registry import register_plugin


@register_plugin
class ViewsPlugin(ValidationPlugin):
    kinds = ["views"]
    name = "views"
    priority = 30

    def run(self, driver, logger, component: Component, variant: str = "",
            context: Optional[Dict[str, Any]] = None) -> Any:
        page = ViewPage(driver, logger)
        sel = component.selectors or {}
        page._VIEW_CONFIGS = sel.get("views", page._VIEW_CONFIGS)

        blueprint = (context or {}).get("blueprint")
        # `fove_out` is a fresh dict per call — ViewsPlugin, like every
        # registered plugin, is a shared singleton instance reused across
        # variants and (in parallel mode) across browser threads, so
        # nothing transient can be stashed on self. See
        # plugins/validators/colors.py's run() for the identical pattern.
        fove_out: Dict[str, Any] = {}
        result = self._validate_with_capture(driver, logger, page, variant, blueprint, fove_out)
        return self.fold_reconciliation(result, fove_out.get("status"), component, variant, logger)

    def _validate_with_capture(self, driver, logger, page: ViewPage, variant: str,
                               blueprint, fove_out: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
        """Re-implements ViewPage.validate_all_views()'s loop from the
        outside, calling only its existing PUBLIC methods (find /
        switch_to_view — the same public-interface-only discipline
        plugins/validators/colors.py already applies to ColorPage), so a
        labeled FOVE capture can run after each view switch.
        validate_all_views() itself is never called by this method and
        stays completely unused, untouched, frozen; every log message and
        every branch below reproduces its exact behavior byte-for-byte
        when fove_out is None (or functional_outcome.enabled is off), so
        no existing caller-visible outcome changes.

        `fove_out`: see colors.py's `_validate_with_state_guard` — an
        optional dict a caller supplies to receive the reconciled
        PASS/WARNING/FAIL/SKIP verdict; None (default) means the FOVE
        block below is skipped entirely, not merely disabled.
        """
        results: Dict[str, str] = {}
        any_present = any(page.find(view["css"]) for view in page._VIEW_CONFIGS)

        if not any_present:
            logger.skip(
                "VIEWS",
                "No discrete Front/Rear/Left/Right/Top controls on this configurator "
                "(camera is orbit-drag only)",
                variant=variant, module="VIEW",
            )
            return {view["name"]: "SKIP" for view in page._VIEW_CONFIGS}

        # FOVE observation (additive; off unless a caller opted in via
        # fove_out AND functional_outcome.enabled) — mirrors colors.py's
        # per-option capture exactly: one labeled state per successfully-
        # switched view, no extra synthetic clicks needed since every
        # switch this loop performs is already a real, distinct action.
        # Delegates to ValidationPlugin.fove_capture_loop_open() — this
        # init block was duplicated verbatim from colors.py's own
        # equivalent block until both were promoted to the shared
        # base-class helper (Phase 8 Medium: FOVE plugin boilerplate
        # duplication, 2026-08).
        capture = None
        captures = []
        if fove_out is not None:
            capture = self.fove_capture_loop_open(driver, blueprint, logger, variant)

        try:
            for view in page._VIEW_CONFIGS:
                outcome = page.switch_to_view(view["name"], view["css"], variant)
                if outcome:
                    results[view["name"]] = "PASS"
                else:
                    logger.fail(f"View={view['name']}", "Button not found", variant=variant, module="VIEW")
                    results[view["name"]] = "FAIL"

                # Captured only on a real switch (outcome truthy) — a missing/
                # not-displayed button (outcome is None) never attempted a
                # transition at all, so there is no state change to observe,
                # only a repeat of whatever came before it.
                if capture is not None and outcome:
                    try:
                        captures.append(capture.capture(view["name"]))
                    except Exception as exc:
                        logger.warning(
                            f"FOVE state capture failed for view={view['name']} (non-fatal): {exc}",
                            variant=variant, module="FOVE",
                        )
        finally:
            # Batch boundary (2026-08-02) — see colors.py's identical comment
            # and discovery/verification.py's module docstring.
            if capture is not None:
                capture.close()

        # Delegates to ValidationPlugin.fove_capture_loop_close() — this
        # closing block was duplicated verbatim from colors.py's own
        # equivalent block until both were promoted to the shared
        # base-class helper (Phase 8 Medium: FOVE plugin boilerplate
        # duplication, 2026-08).
        self.fove_capture_loop_close(
            capture, captures, logger, variant, "views", "view selection", fove_out,
        )

        return results
