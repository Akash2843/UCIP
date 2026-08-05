"""
discovery/slider_confirmation.py — Universal Discovery Slider Interaction
Milestone: behavioral confirmation for a generically-discovered "sliders"
candidate (input[type=range] or [role='slider']), promoting it from the
existence-only "sliders" fallback to its own dedicated "sliders_generic"
capability kind.

Deliberately does NOT reuse discovery.generic_capability_confirmation's
click-and-multi-channel-verify mechanism — a slider is the one control
in this family with a directly readable, standards-based ground-truth
value (aria-valuenow for a custom ARIA slider widget; the native .value
for <input type="range">), so this reads that value before and after a
real interaction instead of inferring change from broad page signals.
That inference would likely fail anyway: discovery.verification's `aria`
channel matches aria-selected/aria-pressed/aria-checked/aria-current,
never aria-valuenow, and a bare native .value isn't reflected in any DOM
attribute the dom_shape/mutations channels would see either — for a
slider with no visible value display elsewhere on the page, none of the
existing multi-channel engine's channels would reliably observe a real
value change at all.

Interaction is real keyboard arrow keys ("ArrowRight", falling back
to "ArrowLeft" for a slider already at its maximum), not a synthetic
`el.value = X` assignment — deliberately, to sidestep a well-known
framework-compatibility gap: React (and similar libraries) override the
native <input> value setter for controlled inputs, so a plain property
assignment plus a synthetic 'input' event can silently fail to update
framework state even though the raw DOM property changed. A real
keypress produces a genuine native 'input' event no framework's real
listener can miss. The one exception is a fallback JS "nudge" used ONLY
for native <input type=range> elements when a real keypress itself cannot
be dispatched (e.g. the element's own actionability check fails on a
heuristically discovered candidate) — never attempted for a custom [role='slider']
widget, since aria-valuenow is a REFLECTION of that widget's own internal
state, written by its own JS after a real interaction; forcibly setting
it would fabricate the exact appearance of a working control without any
real interaction ever happening, exactly the false-PASS this module must
never create.
"""
from __future__ import annotations

from typing import Any, Optional

_JS_NUDGE_JS = r"""
(el) => {
if (!el || el.tagName !== 'INPUT') return false;
var min = parseFloat(el.min !== '' ? el.min : '0');
var max = parseFloat(el.max !== '' ? el.max : '100');
var step = parseFloat(el.step) || 1;
if (isNaN(min)) min = 0;
if (isNaN(max)) max = 100;
var cur = parseFloat(el.value);
if (isNaN(cur)) return false;
var next = cur + step;
if (next > max) next = cur - step;
if (next < min) return false;
el.value = String(next);
el.dispatchEvent(new Event('input', {bubbles: true}));
el.dispatchEvent(new Event('change', {bubbles: true}));
return true;
}
"""


def read_value(el) -> Optional[Any]:
    """The control's own ground-truth value: aria-valuenow when present
    (authoritative for a [role='slider'] widget, and for any element
    that carries it regardless of tag), else the native .value for an
    <input> element. Numeric when parseable, the raw string otherwise
    (still a valid before/after equality comparison either way). None
    when neither is present or readable — never guessed at. Never
    raises; a broken element degrades to None like a genuinely absent
    value would."""
    try:
        aria_val = el.get_attribute("aria-valuenow")
        if aria_val not in (None, ""):
            return _to_number_or_str(aria_val)
        if (el.evaluate("el => el.tagName") or "").lower() == "input":
            # el.value is a live DOM property, not a static HTML attribute —
            # get_attribute("value") would only ever return the page's
            # initial markup value (Selenium's get_attribute special-cased
            # "value" to read the live property; Playwright's does not), so
            # a before/after comparison needs the property read directly.
            val = el.evaluate("el => el.value")
            if val not in (None, ""):
                return _to_number_or_str(val)
        return None
    except Exception:
        return None


def _to_number_or_str(raw: str):
    try:
        return float(raw)
    except (TypeError, ValueError):
        return raw


def _attempt_key(el, key: str) -> bool:
    try:
        el.press(key)
        return True
    except Exception:
        return False


def _attempt_js_fallback(driver, el) -> bool:
    try:
        return bool(driver.evaluate(_JS_NUDGE_JS, el))
    except Exception:
        return False


def _attempt_direction(driver, el, key: str, before: Any, is_native: bool) -> bool:
    """One direction: real key press, falling back to the JS nudge only
    for a native <input> (never for [role='slider'] — see module
    docstring). Returns True only when the interaction was actually
    dispatched AND the re-read value differs from `before`."""
    dispatched = _attempt_key(el, key)
    if not dispatched and is_native:
        dispatched = _attempt_js_fallback(driver, el)
    if not dispatched:
        return False
    after = read_value(el)
    return after is not None and after != before


def interact(driver, el, before: Any) -> bool:
    """Try ARROW_RIGHT, then ARROW_LEFT if the slider was already at its
    maximum (or the first attempt otherwise produced no change) —
    mirrors discovery.variant_discovery's own names[0]/names[1]
    two-candidate retry discipline. Returns True only on a confirmed
    value change in either direction. Never raises."""
    try:
        is_native = (el.evaluate("el => el.tagName") or "").lower() == "input"
        if _attempt_direction(driver, el, "ArrowRight", before, is_native):
            return True
        return _attempt_direction(driver, el, "ArrowLeft", before, is_native)
    except Exception:
        return False


def confirm(driver, logger, css: str) -> bool:
    """Discovery-time confirmation: the first element matching `css`,
    confirmed via read_value()/interact() above. Returns True only when
    a readable ground-truth value existed AND changed after a real
    interaction, AND the interaction did not navigate to a different URL
    (site navigation, not a slider — mirrors discovery.generic_capability
    _confirmation's own navigation guard). Never raises."""
    try:
        elements = driver.query_selector_all(css)
        if not elements:
            return False
        el = elements[0]
        before_url = driver.url

        before = read_value(el)
        if before is None:
            if logger:
                logger.info(
                    "Slider confirmation: no readable ground-truth value "
                    "(neither aria-valuenow nor a numeric value) — skipped",
                    module="DISCOVERY",
                )
            return False

        changed = interact(driver, el, before)

        if driver.url != before_url:
            if logger:
                logger.warning(
                    "Slider candidate rejected — interaction navigated to a "
                    "different URL; that's site navigation, not a slider",
                    module="DISCOVERY",
                )
            return False

        if logger:
            logger.info(
                f"Slider confirmation: {'CONFIRMED' if changed else 'REJECTED'} "
                f"(before={before!r})",
                module="DISCOVERY",
            )
        return changed
    except Exception as exc:
        if logger:
            logger.warning(
                f"Slider confirmation failed (non-fatal — falls back to "
                f"'sliders'): {exc}", module="DISCOVERY",
            )
        return False
