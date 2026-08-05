"""Always-run baseline: page-ready + no-JS-errors, via the existing DOMValidator."""
from __future__ import annotations

from typing import Any, Dict, Optional

from discovery.blueprint import Component
from plugins.base import ValidationPlugin
from plugins.registry import register_plugin
from validators.dom_validator import DOMValidator


@register_plugin
class DomBaselinePlugin(ValidationPlugin):
    kinds = ["dom_baseline"]
    name = "dom_baseline"
    priority = 0

    def run(self, driver, logger, component: Component, variant: str = "",
            context: Optional[Dict[str, Any]] = None) -> Any:
        return DOMValidator(driver, logger).run_baseline()
