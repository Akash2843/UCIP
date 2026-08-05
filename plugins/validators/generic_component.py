"""
Generic fallback plugin — lightweight coverage for structurally-discovered
components that don't match any dedicated validator (tabs, carousels,
sliders, dropdowns, an unclaimed radio group). A generic scan can't know
what a tab or slider is *for*, so this only confirms the component is
really there (via the existing DOMValidator.element_count) rather than
guessing at semantics — enough for it to show up in reports as a real,
counted discovery instead of being silently dropped.

Anything with genuinely no matching plugin at all is reported by
capability_engine.py as "New Component Detected" and skipped — this
plugin exists precisely to shrink that set for the common structural
cases, per "any future component" in the discovery spec.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from discovery.blueprint import Component
from plugins.base import PreconditionResult, ValidationPlugin
from plugins.registry import register_plugin
from validators.dom_validator import DOMValidator


@register_plugin
class GenericComponentPlugin(ValidationPlugin):
    kinds = ["radio_group", "tabs", "carousels", "sliders", "dropdowns",
              "galleries", "videos", "modals", "feature_cluster",
              "interactive_cluster"]
    name = "generic_component"
    priority = 80

    def precheck(self, driver, component: Component,
                 context: Optional[Dict[str, Any]] = None) -> PreconditionResult:
        """Mirrors run()'s own top-of-function guard — a structurally-
        discovered component with no css selector at all has nothing this
        plugin can count — moved into precheck() for a proper gate-level
        SKIP instead of a wasted run() call. run()'s own guard is left in
        place unchanged for direct/legacy callers."""
        if not (component.selectors or {}).get("css"):
            return PreconditionResult(False, "no selector to verify")
        return PreconditionResult(True)

    def run(self, driver, logger, component: Component, variant: str = "",
            context: Optional[Dict[str, Any]] = None) -> Any:
        css = (component.selectors or {}).get("css")
        label = component.label or component.kind
        if not css:
            return [{"name": label, "status": "SKIP", "reason": "no selector to verify"}]
        if css.startswith("[data-mcap-"):
            # Self-healing (Phase 5): scanner tags are wiped by re-renders
            # and never exist after a Learning Mode cache restore — re-tag
            # from the durable recipe before counting.
            from discovery import selector_recipe
            selector_recipe.ensure_component_tagged(driver, component)
        check = DOMValidator(driver, logger).element_count(css, expected_min=1, name=label)
        return [check.to_dict()]
