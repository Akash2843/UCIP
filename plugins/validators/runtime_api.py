"""Runtime API plugin (Phase 3) — validation generated from the discovered
API's own inventory, executed with multi-channel verification.

Handles the vendor-neutral "runtime_api" component kind the classifier now
emits. The legacy One3DApiPlugin (kind "one3d_api") remains registered for
blueprints restored from pre-Phase-3 Learning Mode caches and as the
optimized fixed checklist adapters may prefer.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from discovery.blueprint import Component
from discovery.runtime_api import test_generator
from plugins.base import PreconditionResult, ValidationPlugin
from plugins.registry import register_plugin


def _page_env_values(blueprint) -> List[str]:
    """Environment argument values the page itself yielded during
    discovery (e.g. a DOM-verified environment picker component) — used
    only as discovered vocabulary, never as an assumption."""
    if blueprint is None:
        return []
    for comp in blueprint.components_of("environment"):
        values = (comp.selectors or {}).get("environments")
        if isinstance(values, list) and values:
            return [str(v) for v in values]
    return []


@register_plugin
class RuntimeApiPlugin(ValidationPlugin):
    kinds = ["runtime_api"]
    name = "runtime_api"
    priority = 90

    def precheck(self, driver, component: Component,
                 context: Optional[Dict[str, Any]] = None) -> PreconditionResult:
        blueprint = (context or {}).get("blueprint")
        info = getattr(blueprint, "runtime_api", None) if blueprint else None
        if info is None or not info.present:
            return PreconditionResult(False, "no runtime API discovered")
        if info.inventory is None:
            return PreconditionResult(False, "runtime API inventory unavailable")
        return PreconditionResult(True)

    def run(self, driver, logger, component: Component, variant: str = "",
            context: Optional[Dict[str, Any]] = None) -> Any:
        blueprint = (context or {}).get("blueprint")
        info = getattr(blueprint, "runtime_api", None) if blueprint else None
        if info is None or not info.present:
            return [{"name": "runtime_api", "status": "SKIP",
                     "reason": "no runtime API discovered"}]
        return test_generator.execute(
            driver, logger, info,
            env_values_from_page=_page_env_values(blueprint),
        )
