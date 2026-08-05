"""
plugins/validators/generic_capability.py — Universal Discovery
Increment 2b (colors_generic/environment_generic/interior_generic) and
Increment 4 (views_generic/tabs_generic/galleries_generic): validates a
behaviorally-CONFIRMED generic cluster by clicking through its discovered
candidate elements and confirming each produces a real, independently
observable state change via discovery.verification.VerificationEngine —
never assuming the internal DOM shape a dedicated, pattern-matched page
class (frozen, never imported here) would require.

Only ever reached for a component already promoted — from "feature_cluster"
(colors/environment/interior/views) or from its own bare structural kind
(tabs/galleries) — by discovery.generic_capability_confirmation.confirm()
during classification (discovery/component_classifier.py). An unconfirmed
cluster stays "feature_cluster"/"tabs"/"galleries" and is validated by
plugins.validators.generic_component.GenericComponentPlugin's existing
presence-only check instead, unchanged. The two never compete for the
same kind string (plugins.registry.PluginRegistry.plugins_for() only
ever runs the single highest-priority match for a kind), so this plugin
is registered under its own distinct kinds rather than sharing them.

Deliberately does NOT cover carousels/sliders/dropdowns/modals/videos —
each needs an interaction primitive other than "click and multi-channel-
verify" (see discovery.generic_capability_confirmation.CONFIRMABLE_KINDS's
own comment for the reasoning per kind).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from discovery.blueprint import Component
from discovery.verification import VerificationEngine
from plugins.base import PreconditionResult, ValidationPlugin
from plugins.registry import register_plugin


@register_plugin
class GenericCapabilityPlugin(ValidationPlugin):
    kinds = ["colors_generic", "environment_generic", "interior_generic",
             "views_generic", "tabs_generic", "galleries_generic"]
    name = "generic_capability"
    priority = 45

    # Bounded — every item costs one full VerificationEngine.verify()
    # round-trip (calibration is cached after the first, but the
    # adaptive poll per click is not); a real trim/color row rarely
    # exceeds this, and an unbounded loop on a heuristically-discovered
    # cluster is exactly the kind of runaway cost this cap exists to
    # prevent. Mirrors discovery.generic_variant_scanner's own
    # MAX_CLUSTER discipline, capped tighter here.
    _MAX_ITEMS = 10

    def precheck(self, driver, component: Component,
                 context: Optional[Dict[str, Any]] = None) -> PreconditionResult:
        css = (component.selectors or {}).get("css")
        if not css:
            return PreconditionResult(False, "no selector to verify")
        if css.startswith("[data-mcap-"):
            # Self-healing (Phase 5): scanner tags are wiped by re-renders
            # and never exist after a Learning Mode cache restore.
            from discovery import selector_recipe
            selector_recipe.ensure_component_tagged(driver, component)
        if not driver.query_selector_all(css):
            return PreconditionResult(False, "control not present")
        return PreconditionResult(True)

    def run(self, driver, logger, component: Component, variant: str = "",
            context: Optional[Dict[str, Any]] = None) -> Any:
        css = (component.selectors or {}).get("css")
        label = component.label or component.kind
        if not css:
            return [{"name": label, "status": "SKIP", "reason": "no selector to verify"}]

        els = driver.query_selector_all(css)
        if not els:
            return [{"name": label, "status": "SKIP", "reason": "control not present"}]

        engine = VerificationEngine(driver, logger=logger)
        items = els[: self._MAX_ITEMS]
        checks: List[dict] = []

        for i in range(len(items)):
            item_label = f"{label} option {i + 1}/{len(items)}"

            def _click(idx: int = i) -> bool:
                live = driver.query_selector_all(css)
                if idx >= len(live):
                    return False
                live[idx].click()
                return True

            try:
                result = engine.verify(_click)
            except Exception as exc:
                checks.append({
                    "name": item_label, "status": "SKIP",
                    "reason": f"verification error: {exc}",
                })
                continue

            if result.confirmed:
                checks.append({"name": item_label, "status": "PASS"})
            else:
                checks.append({
                    "name": item_label, "status": "FAIL",
                    "reason": "no independently observable change on click "
                              f"({result.failure_reason or result.reason or result.verdict})",
                })

        if not checks:
            return [{"name": label, "status": "SKIP", "reason": "no items to verify"}]

        # Best-effort return to the first option — never fatal, and never
        # itself re-verified: this is tidiness for whatever runs next in
        # the per-variant loop, not part of the reported result.
        if len(items) > 1:
            try:
                restore_els = driver.query_selector_all(css)
                if restore_els:
                    restore_els[0].click()
            except Exception as exc:
                logger.warning(
                    f"Could not restore {label} to its first option "
                    f"(non-fatal): {exc}", variant=variant, module="DISCOVERY",
                )

        return checks
