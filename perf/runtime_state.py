"""
perf/runtime_state.py — shared, read-only runtime-state reader (UCIP
Performance Monitor V1).

Captures Color, Environment, Doors, Windows, ORVM, Lights, Wheels,
Hotspots, Interior, and Accessories state via exactly ONE batched
page.evaluate() call. Read-only: no DOM mutations, no clicks, no JS side
effects beyond reading state the application already maintains, no
validation-stack imports. Reusable by both
runner.execution_engine.ExecutionEngine and perf.engine.PerformanceEngine.

"Variant" has no independent DOM-derived signal on the reference site: the
site renders no stable "active" class on variant cards (confirmed by this
project's own investigation of pages/variant_page.py — the site only ever
exposes a transient "Confirm Variant" button when the highlighted card
DIFFERS from the active one, which is a click-intent signal, not a
steady-state one). Every caller that needs this already knows the current
variant name — it drives selection itself — so it is passed through
`variant` and echoed back unchanged, never scraped.

Selector constants are imported from the existing page-object modules
(ColorPage, EnvironmentPage, DoorsPage, WindowsPage, ORVMPage,
InteriorPage) rather than duplicated here, so this reader can never drift
out of sync with the selectors those pages already maintain as the single
source of truth. LightsPage/WheelsPage/HotspotsPage pass a single literal
selector string (not a class attribute) to ToggleMixin.validate_toggle(),
so their selectors are mirrored here as short local constants instead.
"""
from __future__ import annotations

from typing import Any, Dict

from playwright.sync_api import Error as PlaywrightError, Page

from pages.color_page import ColorPage
from pages.doors_page import DoorsPage
from pages.environment_page import EnvironmentPage
from pages.interior_page import InteriorPage
from pages.orvm_page import ORVMPage
from pages.windows_page import WindowsPage

# Mirrors the single literal selector each page passes to
# ToggleMixin.validate_toggle() (pages/lights_page.py, pages/wheels_page.py,
# pages/hotspots_page.py) — those pages have no list-valued class attribute
# to import, unlike Doors/Windows/ORVM.
_LIGHTS_SELECTORS = ["button.interaction__lights-btn"]
_WHEELS_SELECTORS = ["button.interaction__wheels-btn"]
_HOTSPOTS_SELECTORS = ["button.interaction__hotspot-btn"]

_SNAPSHOT_JS = """
([colorInputSel, nameAttrs, envCardTpl, environments, activeClass,
  doorsSel, windowsSel, orvmSel, lightsSel, wheelsSel, hotspotsSel,
  selectedColorNameSel, seatSwitchSel]) => {
    function toggleActive(selectors) {
        for (const sel of selectors) {
            const el = document.querySelector(sel);
            if (el) return el.className.includes(activeClass);
        }
        return null;
    }

    const out = {};

    const nameEl = document.querySelector(selectedColorNameSel);
    let activeAttr = null;
    const radio = document.querySelector(colorInputSel + ':checked');
    if (radio) {
        for (const attr of nameAttrs) {
            const v = radio.getAttribute(attr);
            if (v && v.trim()) { activeAttr = v.trim(); break; }
        }
    }
    out.color = {
        selected_name: nameEl ? nameEl.textContent.trim() : null,
        active_attr: activeAttr,
    };

    out.environment = null;
    for (const env of environments) {
        const card = document.querySelector(envCardTpl.replace('{env}', env));
        if (card && card.className.includes(activeClass)) { out.environment = env; break; }
    }

    out.doors = toggleActive(doorsSel);
    out.windows = toggleActive(windowsSel);
    out.orvm = toggleActive(orvmSel);
    out.lights = toggleActive(lightsSel);
    out.wheels = toggleActive(wheelsSel);
    out.hotspots = toggleActive(hotspotsSel);

    const seatSwitch = document.querySelector(seatSwitchSel);
    out.interior_active = !!seatSwitch;

    out.accessories = (typeof ONE3D !== 'undefined' && typeof ONE3D.getAddedAccList === 'function')
        ? ONE3D.getAddedAccList()
        : null;

    return out;
}
"""


def capture_runtime_state(driver: Page, variant: str = "") -> Dict[str, Any]:
    """One batched page.evaluate() snapshot of current vehicle-configuration
    state. Never raises; returns a dict with `variant` echoed through plus
    whatever the single evaluate() call could read (an unavailable signal
    comes back None, never guessed — False Pass Prevention applies to
    observational data too)."""
    args = [
        ColorPage._COLOR_INPUT, ColorPage._NAME_ATTRS,
        EnvironmentPage._CARD_CSS, EnvironmentPage._ENVIRONMENTS, EnvironmentPage._ACTIVE_CLASS,
        DoorsPage._SELECTORS, WindowsPage._SELECTORS, ORVMPage._SELECTORS,
        _LIGHTS_SELECTORS, _WHEELS_SELECTORS, _HOTSPOTS_SELECTORS,
        ColorPage._SELECTED_NAME, InteriorPage._SEAT_SWITCH_CSS,
    ]
    try:
        result = driver.evaluate(_SNAPSHOT_JS, args)
    except PlaywrightError:
        result = None

    state: Dict[str, Any] = dict(result) if isinstance(result, dict) else {}
    state["variant"] = variant
    return state
