"""
runner/precondition_gate.py — Phase 9 "verify before executing" gate.

Sits between discovery.capability_engine's ExecutionPlan and
execution_engine's per-step plugin dispatch: before a plugin is allowed to
run against a discovered Component, confirm — cheapest first,
short-circuiting on the first failure — that the component still exists
live, is interactive, the plugin itself agrees it's compatible, and page
state is stable. Any failure degrades to a silent SKIP, never a FAIL: a
missing/stale/incompatible component is a "this doesn't apply right now"
signal, not a broken test.

Never raises: an exception during any check is itself grounds to skip.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional, Union

from discovery.blueprint import Component
from plugins.base import PreconditionResult, ValidationPlugin
from utils.waits import SmartWait

# Optional, off-by-default observability (docs/FLIGHT_RECORDER_DESIGN.md).
# No-op that costs one dict lookup when disabled.
from diagnostics.hooks import on_unsupported_component

# Selector keys, in priority order, that different discovery sources use to
# record the single "entry control" for a component — the element whose
# live presence/interactivity is worth re-checking before a plugin runs.
# "entry_css"/"entry_xpath" (explicit declarations by the classifier) win
# over the convention-derived keys: a component may carry inner selectors
# (e.g. a panel's expand button) that only exist AFTER its entry control
# opens the panel — checking those at rest produced guaranteed false
# skips. Kinds with no single-selector convention have nothing generic to
# re-check here and fall straight through to the plugin-precheck/
# state-stability steps instead.
_ENTRY_KEYS = (
    ("entry_css", "css"),
    ("entry_xpath", "xpath"),
    ("matched", "css"),
    ("css", "css"),
    ("expand_btn", "css"),
    ("expand_arrow", "css"),
    ("panel_btn", "css"),
    ("tab", "css"),
    ("customise_xpath", "xpath"),
)

_Element = Any  # Playwright ElementHandle, kept loosely typed to avoid import noise


def _find_entry_element(driver, component: Component) -> Union[_Element, None, str]:
    """Returns the live element, None if a declared selector is confirmed
    absent, or the sentinel "indeterminate" if this kind has no single
    checkable selector at all."""
    sel = component.selectors or {}
    for key, engine in _ENTRY_KEYS:
        selector = sel.get(key)
        if not (isinstance(selector, str) and selector):
            continue
        query = f"xpath={selector}" if engine == "xpath" else selector
        els = driver.query_selector_all(query)
        if not els and selector.startswith("[data-mcap-"):
            # Self-healing (Phase 5): scanner tags don't survive
            # re-renders/cache restores — re-tag from the durable
            # recipe before concluding the component is gone.
            from discovery import selector_recipe
            if selector_recipe.ensure_component_tagged(driver, component):
                els = driver.query_selector_all(query)
        return els[0] if els else None
    return "indeterminate"


def check(
    driver,
    plugin: ValidationPlugin,
    component: Component,
    context: Optional[Dict[str, Any]] = None,
    wait_timeout: int = 5,
) -> PreconditionResult:
    # 1. Component exists — re-query the live DOM; the plan was built once,
    #    the page may have moved on by the time this step actually runs.
    try:
        element = _find_entry_element(driver, component)
    except Exception as exc:
        return PreconditionResult(False, f"exists-check raised: {exc}")

    if element is None:
        return PreconditionResult(False, "component no longer present in the live DOM")

    # 2. Component is interactive.
    if element != "indeterminate":
        try:
            if not (element.is_visible() and element.is_enabled()):
                return PreconditionResult(False, "component not interactive (hidden/disabled)")
        except Exception as exc:
            return PreconditionResult(False, f"interactive-check raised: {exc}")

    # 3. Plugin-declared capability requirements (Phase 4) — every
    #    required kind must have been DISCOVERED with enough confidence.
    requirements = getattr(plugin, "requires", None) or []
    if requirements:
        blueprint = (context or {}).get("blueprint")
        if blueprint is None:
            return PreconditionResult(
                False, "plugin declares capability requirements but no "
                       "blueprint is available to check them against")
        for req in requirements:
            comps = blueprint.components_of(req.kind)
            if not comps:
                reason = f"required capability '{req.kind}' was not discovered"
                on_unsupported_component(component.kind, reason=reason, module=component.kind,
                                          driver=driver)
                return PreconditionResult(False, reason)
            best = max(c.confidence for c in comps)
            if best < req.min_confidence:
                reason = (f"required capability '{req.kind}' confidence "
                          f"{best:.2f} below required {req.min_confidence:.2f}")
                on_unsupported_component(component.kind, reason=reason, module=component.kind,
                                          driver=driver)
                return PreconditionResult(False, reason)

    # 4. Plugin declares itself compatible.
    try:
        plugin_result = plugin.precheck(driver, component, context)
    except Exception as exc:
        return PreconditionResult(False, f"plugin precheck raised: {exc}")
    if not plugin_result.ok:
        return plugin_result

    # 5. State stable — best-effort only, never a reason to skip on its own.
    try:
        SmartWait(driver, wait_timeout).for_react_settle(timeout=wait_timeout)
    except Exception:
        pass

    return PreconditionResult(True)
