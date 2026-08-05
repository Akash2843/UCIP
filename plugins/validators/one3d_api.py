"""ONE3D JS API plugin — thin wrapper delegating to the untouched One3DAPIValidator."""
from __future__ import annotations

from typing import Any, Dict, Optional

from discovery.blueprint import Component
from plugins.base import PreconditionResult, ValidationPlugin
from plugins.registry import register_plugin
from validators.one3d_api_validator import One3DAPIValidator


@register_plugin
class One3DApiPlugin(ValidationPlugin):
    kinds = ["one3d_api"]
    name = "one3d_api"
    priority = 90

    def precheck(self, driver, component: Component,
                 context: Optional[Dict[str, Any]] = None) -> PreconditionResult:
        """component_classifier.py no longer emits kind="one3d_api" for a
        fresh discovery run (it emits the vendor-neutral "runtime_api" kind
        instead, handled by RuntimeApiPlugin) — a Component of this legacy
        kind can only reach run() via a restored pre-Phase-3 Learning Mode
        cache. Re-confirm the blueprint still reports a present API before
        delegating, mirroring RuntimeApiPlugin's own precheck, so a stale
        cached component degrades to SKIP instead of running against
        whatever (possibly absent) API the current page actually has."""
        blueprint = (context or {}).get("blueprint")
        info = getattr(blueprint, "one3d", None) if blueprint else None
        if info is None or not info.present:
            return PreconditionResult(False, "no ONE3D API discovered")
        return PreconditionResult(True)

    def run(self, driver, logger, component: Component, variant: str = "",
            context: Optional[Dict[str, Any]] = None) -> Any:
        blueprint = (context or {}).get("blueprint")
        inventory = getattr(blueprint.one3d, "inventory", None) if blueprint else None
        return One3DAPIValidator(driver, logger, variant=variant, inventory=inventory).validate()
