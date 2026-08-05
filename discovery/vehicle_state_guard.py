"""
discovery/vehicle_state_guard.py — universal, OEM-agnostic toggle-runtime
reset.

Problem this closes: a discovered toggle-kind component (doors/windows/
orvm/lights/wheels/hotspots/toggle_generic) can be left in its non-default
"active" (open/on) state when a module finishes — a failed close-click, a
validator that exits mid-loop, or some other module's own side effect on
the same live element. Nothing in the lifecycle previously checked for or
corrected this: overlay_guard.py is scoped to DOM overlays/panels/blockers,
and the between-variant reset only drives the variant-picker UI. In a
single shared browser session that leftover state persists in the live DOM
across module and variant boundaries, since nothing ever navigates away;
a fresh browser/page load per variant reinitializes the runtime from
scratch and never shows the symptom, which is what isolates this as a
runtime-state-persistence issue rather than a validation-logic bug.

This module is the generic fix: given the ALREADY-DISCOVERED component
list (a blueprint's `components` — nothing here re-discovers or guesses a
selector), sweep every toggle-kind component still live in the DOM, read
its current state via the SAME structural "active" class-token convention
pages/_toggle_mixin.py and the toggle_generic path already both
independently rely on as this codebase's own established, universal
signal for toggle state — and, if active, click it back to default and
confirm the class clears.

Purely structural and OEM-agnostic: nothing here reads a manufacturer
name, tooltip vocabulary, or kind-specific rule beyond the "active" token
itself. Never touches page objects or plugins — this is a read+click+
confirm cycle against the live DOM only, invoked from the orchestration
layer (runner/execution_engine.py) at module and variant boundaries.
Never raises: a failure to reset one component is logged (when a logger is
given) and the sweep continues with the rest — a cleanup pass must never
itself become a new source of failure.

Scope boundary (deliberate): this restores DOM-observable toggle state
only. It does not attempt to reset camera framing or an internal runtime
flag that has no DOM signal at all — there is no OEM-agnostic way to
detect or correct those without hardcoding a manufacturer-specific runtime
API call into this universal layer, which this project's own engineering
rules forbid.
"""
from __future__ import annotations

import time
from typing import Any, List, Optional

from discovery import pattern_library

# The same kind vocabulary the toggle plugin dispatches dedicated page
# classes on, plus toggle_generic (heuristically discovered, no dedicated
# page class) — sourced from pattern_library.TOGGLE_PATTERNS rather than
# redefined here, so a future pattern added there is automatically covered.
TOGGLE_KINDS = frozenset(pattern_library.TOGGLE_PATTERNS.keys()) | {"toggle_generic"}

_FLIP_TIMEOUT_S = 4.0
_FLIP_POLL_S = 0.25


def _candidate_selectors(component: Any) -> List[str]:
    """Resolve this component's live entry-control candidates: the
    discovered selector list, a single discovered match, or (for the
    known dedicated kinds) the pattern-library default — the same
    three-tier fallback the toggle plugin already applies, kept in
    lockstep by reading the same pattern_library source of truth rather
    than importing across the discovery->plugins boundary."""
    sel = component.selectors or {}
    if component.kind == "toggle_generic":
        css = sel.get("css")
        return [css] if css else []
    candidates = sel.get("selectors")
    if not candidates:
        matched = sel.get("matched")
        candidates = [matched] if matched else None
    if not candidates:
        pattern = pattern_library.TOGGLE_PATTERNS.get(component.kind)
        candidates = list(pattern.selectors) if pattern else []
    if isinstance(candidates, str):
        candidates = [candidates]
    return [c for c in candidates if c]


def _is_active(driver, css: str) -> Optional[bool]:
    """True if ANY live element matching css is currently active, False
    if at least one resolves and none are active, None when the selector
    doesn't currently match anything at all — or no matching element's
    state could be read — nothing to reset either way, not an error.

    Checks every matching element, not just the first (Medium — first-
    element reset, 2026-08): a selector can resolve to more than one live
    element — a genuinely multi-instance toggle, or an incidental DOM
    duplicate on an unknown site (e.g. a hidden mobile/desktop variant of
    the same control) — and a single active element among several would
    previously stay invisible to this check. A stale/unreadable
    individual element never aborts the check of the rest — it's simply
    treated as unreadable and skipped, matching this module's own "never
    becomes a new source of failure" contract."""
    try:
        els = driver.query_selector_all(css)
    except Exception:
        return None
    if not els:
        return None
    any_active = False
    any_readable = False
    for el in els:
        try:
            classes = el.get_attribute("class") or ""
        except Exception:
            continue
        any_readable = True
        if "active" in classes:
            any_active = True
    if not any_readable:
        return None
    return any_active


def _click_and_wait_inactive(driver, css: str) -> bool:
    """Click every currently-active element matching css, then wait for
    _is_active(driver, css) to confirm none remain active.

    Clicks only the elements that are actually active (Medium — first-
    element reset, 2026-08): with more than one match, an inactive
    sibling must never be clicked just because it shares the selector —
    doing so would toggle it ON, the opposite of what a reset is for.
    For the single-match case this reduces to exactly the original
    behavior, since reset_active_toggles() only ever calls this after
    already confirming that match is active."""
    try:
        els = driver.query_selector_all(css)
        if not els:
            return False
        clicked_any = False
        for el in els:
            try:
                if "active" in (el.get_attribute("class") or ""):
                    driver.evaluate("(el) => el.click()", el)
                    clicked_any = True
            except Exception:
                continue
        if not clicked_any:
            return False
    except Exception:
        return False

    deadline = time.monotonic() + _FLIP_TIMEOUT_S
    while time.monotonic() < deadline:
        state = _is_active(driver, css)
        if state is False:
            return True
        if state is None:
            return False
        time.sleep(_FLIP_POLL_S)
    return False


def reset_active_toggles(driver, blueprint: Any, logger: Any = None) -> List[dict]:
    """Sweep every discovered toggle-kind component and restore any that
    are currently 'active' back to default. Returns one
    {"kind", "label", "restored": bool} row per component that needed
    resetting — empty when nothing did, or when no blueprint/components
    are available yet. Safe to call unconditionally at any lifecycle
    boundary; never raises."""
    results: List[dict] = []
    components = getattr(blueprint, "components", None) or []
    for component in components:
        if component.kind not in TOGGLE_KINDS:
            continue
        candidates = _candidate_selectors(component)
        if not candidates:
            continue
        css = next((c for c in candidates if _is_active(driver, c) is not None), None)
        if css is None:
            continue
        if _is_active(driver, css) is not True:
            continue
        restored = _click_and_wait_inactive(driver, css)
        results.append({
            "kind": component.kind,
            "label": component.label or component.kind,
            "restored": restored,
        })
        if logger:
            log_fn = logger.info if restored else logger.warning
            log_fn(
                f"Vehicle runtime reset: {component.kind} was left active "
                f"— {'restored to default' if restored else 'restore click did not confirm'}",
                module="RUNTIME_RESET",
            )
    return results
