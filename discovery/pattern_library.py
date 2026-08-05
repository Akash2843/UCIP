"""
discovery/pattern_library.py — Known DOM conventions, extracted verbatim from
the selector constants that used to live inside pages/*.py.

These are *candidates*, not assumptions: component_classifier.py verifies
every one of them against the live DOM before trusting it, and anything that
doesn't verify falls through to the generic structural heuristics in
dom_scanner.py. Because every Nexa/Arena configurator observed so far shares
the same component library, this fast path keeps today's known-good sites
running exactly as before while leaving room for a differently-built
configurator to be discovered from scratch by DOM analysis alone.

Adding support for a new recurring convention (a different manufacturer's
component library) means adding an entry here — never touching the
discovery/classification/execution engine code.
"""
from __future__ import annotations

from typing import Any, Dict, List, NamedTuple


class TogglePattern(NamedTuple):
    module_name: str
    selectors: List[str]
    off_tooltip: str
    on_tooltip: str
    hotspot_mode: bool = False


# ── Toggle-style components (doors/windows/orvm/lights/wheels/hotspots) ────
# Selector lists are fallback candidates tried in order, exactly as the
# original DoorsPage/WindowsPage/OrvmPage/etc. class constants had them.
TOGGLE_PATTERNS: Dict[str, TogglePattern] = {
    "doors": TogglePattern(
        module_name="DOORS",
        selectors=[
            "button.interaction__doors-btn",
            "button.interaction__door-btn",
            "button[class*='doors']",
            "button[class*='door']",
            "[data-interaction='doors']",
            "[data-action='toggle-doors']",
            ".doors-toggle",
            ".door-toggle",
        ],
        off_tooltip="Open Door",
        on_tooltip="Close Door",
    ),
    "windows": TogglePattern(
        module_name="WINDOWS",
        selectors=[
            "button.interaction__windows-btn",
            "button.interaction__window-btn",
            "button[class*='windows']",
            "button[class*='window']",
            "[data-interaction='windows']",
            "[data-action='toggle-windows']",
            ".windows-toggle",
            ".window-toggle",
        ],
        off_tooltip="Open Window",
        on_tooltip="Close Window",
    ),
    "orvm": TogglePattern(
        module_name="ORVM",
        selectors=[
            "button.interaction__orvms-btn",
            "button.interaction__orvm-btn",
            "button[class*='orvm']",
            "button[class*='mirror']",
            "[data-interaction='orvms']",
            "[data-action='toggle-orvms']",
            ".orvm-toggle",
        ],
        off_tooltip="Close Orvm",
        on_tooltip="Open Orvm",
    ),
    "lights": TogglePattern(
        module_name="LIGHTS",
        selectors=["button.interaction__lights-btn"],
        off_tooltip="Turn On Lights",
        on_tooltip="Turn Off Lights",
    ),
    "wheels": TogglePattern(
        module_name="WHEELS",
        selectors=["button.interaction__wheels-btn"],
        off_tooltip="Turn Wheel",
        on_tooltip="Align Wheel",
    ),
    "hotspots": TogglePattern(
        module_name="HOTSPOT",
        selectors=["button.interaction__hotspot-btn"],
        off_tooltip="Hotspot ON/OFF",
        on_tooltip="Hotspot ON/OFF",
        hotspot_mode=True,
    ),
}

# ── Colors (from pages/color_page.py) ───────────────────────────────────────
COLOR_PATTERN: Dict[str, Any] = {
    "expand_arrow": ".color__selector .arrow-icon",
    "collapse_btn": "button.down-arrow-btn",
    "color_radio": "label.color-radio",
    "color_input": "input[name='carColor']",
    "selected_name": ".selected-color-name",
    "name_attrs": ["data-color", "value", "aria-label", "title", "id"],
}

# ── Variants (from pages/variant_page.py) ───────────────────────────────────
VARIANT_PATTERN: Dict[str, Any] = {
    "expand_btn": "button.variant__expand-icon",
    "change_btn_xpath": "//button[contains(text(),'Change Variant')]",
    "variant_card": ".variant",
    "chip": ".chip",
    "chip_active": ".chip--success",
    "confirm_xpath": "//button[contains(text(),'Confirm Variant')]",
    "customise_xpath": "//*[text()='Customise']",
    "explore_xpath": "//span[normalize-space()='Explore']",
}

# ── Views (from pages/view_page.py) ─────────────────────────────────────────
VIEW_PATTERN: Dict[str, Any] = {
    "views": [
        {"name": "Front", "css": "button[data-view='front'], button.view-front, [data-camera='front']"},
        {"name": "Rear",  "css": "button[data-view='rear'],  button.view-rear,  [data-camera='rear']"},
        {"name": "Left",  "css": "button[data-view='left'],  button.view-left,  [data-camera='left']"},
        {"name": "Right", "css": "button[data-view='right'], button.view-right, [data-camera='right']"},
        {"name": "Top",   "css": "button[data-view='top'],   button.view-top,   [data-camera='top']"},
    ],
}

# ── Environment / background (from pages/environment_page.py) ──────────────
ENVIRONMENT_PATTERN: Dict[str, Any] = {
    "panel_btn": "button.interaction__picture-btn",
    "card_css": "div.card[data-card='{env}']",
    "active_class": "active",
    "loading_screen": ".loading-screen",
    "environments": ["day", "night", "studio"],
}

# ── Accessories (from pages/accessories_page.py) ────────────────────────────
ACCESSORIES_PATTERN: Dict[str, Any] = {
    "expand_btn": "button.accessories__expand-icon",
    "item": ".accessory-item",
    "heading": ".accessory-heading",
    "price": ".accessory-price",
    "add_btn": "button.accessory-action",
    "count_minus": "button.count-action",
    "load_more": "button.load-more-button",
}

# ── Interior (from pages/interior_page.py) ──────────────────────────────────
INTERIOR_PATTERN: Dict[str, Any] = {
    "tab": "button.interaction__int-btn",
    "seat_switch": ".switch-btn",
}

# ── Compare (from pages/compare_page.py) ────────────────────────────────────
COMPARE_PATTERN: Dict[str, Any] = {
    "table_selectors": [
        ".video-compare-container",
        ".compare-table",
        ".comparison-table",
        ".comparator",
        ".compare-content",
        ".compare-wrapper",
        ".variant-compare",
        "[class*='compare']",
    ],
    "col_selectors": [
        ".compare-variant",
        ".comparison-variant",
        ".compare-item",
        ".variant-column",
        ".compare-col",
        "[class*='compare-variant']",
    ],
}

# ── Launch / ready detection (from pages/launch_page.py) ────────────────────
LAUNCH_PATTERN: Dict[str, Any] = {
    "ready_css": "button.variant__expand-icon",
}

# ── ONE3D JS API aliases (from validators/one3d_api_validator.py) ───────────
ONE3D_ALIASES: List[str] = ["t", "one3d", "One3D"]

# Canonical kind ordering used to build the execution plan when the
# corresponding component is discovered. "dom_baseline" always runs first.
KIND_ORDER: List[str] = [
    "dom_baseline",
    "variants",
    "colors",
    "colors_generic",
    "views",
    "views_generic",
    "environment",
    "environment_generic",
    "doors",
    "windows",
    "orvm",
    "lights",
    "wheels",
    "toggle_generic",
    "accessories",
    "interior",
    "interior_generic",
    "feature_cluster",
    "interactive_cluster",
    "tabs",
    "tabs_generic",
    "hotspots",
    "galleries",
    "galleries_generic",
    "sliders_generic",
    "videos",
    "modals",
    "runtime_api",
    "one3d_api",
    "compare",
]
