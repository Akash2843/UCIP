"""
plugins/validators/slider_capability.py — Universal Discovery Slider
Interaction Milestone: validates a behaviorally-CONFIRMED generic slider
("sliders_generic") by reading its own ground-truth value (aria-valuenow
for a custom [role='slider'] widget, the native .value for
<input type="range">) before and after a real keyboard arrow-key
interaction, via discovery.slider_confirmation.

Deliberately does NOT use discovery.verification.VerificationEngine —
that engine's `aria` channel matches aria-selected/aria-pressed/
aria-checked/aria-current, never aria-valuenow, and a bare native .value
isn't reflected in any DOM attribute the dom_shape/mutations channels
would see either. For a slider with no visible value display elsewhere
on the page, none of that engine's channels would reliably observe a
real value change — see discovery/slider_confirmation.py's own module
docstring for the full reasoning.

Only ever reached for a component already promoted from "sliders" to
"sliders_generic" by discovery.slider_confirmation.confirm() during
classification (discovery/component_classifier.py) — an unconfirmed
slider stays "sliders" and is validated by plugins.validators.
generic_component.GenericComponentPlugin's existing presence-only check
instead, unchanged.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from discovery import slider_confirmation
from discovery.blueprint import Component
from plugins.base import PreconditionResult, ValidationPlugin
from plugins.registry import register_plugin


@register_plugin
class SliderCapabilityPlugin(ValidationPlugin):
    kinds = ["sliders_generic"]
    name = "slider_capability"
    priority = 45

    # Bounded, mirroring GenericCapabilityPlugin's own MAX_ITEMS
    # discipline — a real slider cluster (e.g. a financing calculator
    # with several inputs) rarely exceeds this.
    _MAX_ITEMS = 10

    def precheck(self, driver, component: Component,
                 context: Optional[Dict[str, Any]] = None) -> PreconditionResult:
        css = (component.selectors or {}).get("css")
        if not css:
            return PreconditionResult(False, "no selector to verify")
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

        items = els[: self._MAX_ITEMS]
        checks: List[dict] = []
        for i, el in enumerate(items):
            item_label = f"{label} option {i + 1}/{len(items)}"
            try:
                before = slider_confirmation.read_value(el)
                if before is None:
                    checks.append({
                        "name": item_label, "status": "SKIP",
                        "reason": "no readable ground-truth value (neither "
                                  "aria-valuenow nor a numeric value)",
                    })
                    continue

                changed = slider_confirmation.interact(driver, el, before)
                if changed:
                    checks.append({"name": item_label, "status": "PASS"})
                else:
                    checks.append({
                        "name": item_label, "status": "FAIL",
                        "reason": f"value did not change from {before!r} after a "
                                  "real keyboard interaction in either direction",
                    })
            except Exception as exc:
                checks.append({
                    "name": item_label, "status": "SKIP",
                    "reason": f"interaction error: {exc}",
                })

        if not checks:
            return [{"name": label, "status": "SKIP", "reason": "no items to verify"}]
        return checks
