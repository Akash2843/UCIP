"""
diagnostics/capture/element_state_capture.py — detailed state of the
specific element involved in the failing check, IF the trigger event
happens to carry a selector. Never guesses a selector; if none was
supplied, this capturer reports itself as skipped rather than fabricating
a target — consistent with the "never assume DOM/CSS selectors" rule.
"""
from __future__ import annotations

from typing import Any, Dict, Optional
from pathlib import Path

_SCRIPT = """
([selector]) => {
const el = document.querySelector(selector);
if (!el) return null;
const style = getComputedStyle(el);
const rect = el.getBoundingClientRect();
const attrs = {};
for (const a of el.attributes) attrs[a.name] = a.value;
return {
    tag: el.tagName.toLowerCase(),
    attributes: attrs,
    class_list: Array.from(el.classList),
    tooltip_target: el.getAttribute('tooltip-target'),
    displayed: el.offsetParent !== null,
    bounding_rect: { x: rect.x, y: rect.y, width: rect.width, height: rect.height },
    transition: style.transition,
    animation: style.animationName === 'none' ? null : style.animationName,
    opacity: style.opacity,
    visibility: style.visibility
};
}
"""


def capture(driver: Any, out_dir: Path, event: Any) -> Optional[Dict[str, Any]]:
    selector = getattr(event, "selector", None)
    if not selector:
        return {"skipped": "no selector supplied in trigger event"}
    result = driver.evaluate(_SCRIPT, [selector])
    if result is None:
        return {"skipped": f"selector '{selector}' matched no element at capture time"}
    return result
