"""
MCAP v2
pages/locators/configurator_locators.py — Centralised selector constants.

All CSS selectors and XPath expressions are organised by page / module.
Page Object classes import from here — no raw strings in page files.

Selector style guide:
  • Prefer CSS over XPath for speed.
  • Prefer data-* attributes over positional selectors for stability.
  • XPath used ONLY when CSS cannot express the relationship.

Full implementation: Phase 5 — Page Object Model (Base Page & Locators).
"""


class ConfiguratorLocators:
    """Namespace of selector strings for every module."""

    # ── Launch / Page Load ────────────────────────────────────────────────
    class Launch:
        EXPLORE_TAB         = ""   # Phase 5
        VARIANT_EXPAND_BTN  = ""   # Phase 5
        CANVAS_3D           = ""   # Phase 5

    # ── Variants ──────────────────────────────────────────────────────────
    class Variants:
        PANEL_OPEN_BTN      = ""   # Phase 5
        VARIANT_ITEMS       = ""   # Phase 5
        SELECTED_LABEL      = ""   # Phase 5

    # ── Colors ────────────────────────────────────────────────────────────
    class Colors:
        COLOR_RADIOS        = ""   # Phase 5
        SELECTED_COLOR_TEXT = ""   # Phase 5

    # ── Views ─────────────────────────────────────────────────────────────
    class Views:
        FRONT   = ""   # Phase 5
        REAR    = ""   # Phase 5
        LEFT    = ""   # Phase 5
        RIGHT   = ""   # Phase 5
        TOP     = ""   # Phase 5

    # ── Environment ───────────────────────────────────────────────────────
    class Environment:
        DAY     = ""   # Phase 5
        NIGHT   = ""   # Phase 5
        STUDIO  = ""   # Phase 5

    # ── Doors ─────────────────────────────────────────────────────────────
    class Doors:
        TOGGLE  = ""   # Phase 5

    # ── Windows ───────────────────────────────────────────────────────────
    class Windows:
        TOGGLE  = ""   # Phase 5

    # ── ORVM ──────────────────────────────────────────────────────────────
    class ORVM:
        TOGGLE  = ""   # Phase 5

    # ── Lights ────────────────────────────────────────────────────────────
    class Lights:
        TOGGLE  = ""   # Phase 5

    # ── Wheels ────────────────────────────────────────────────────────────
    class Wheels:
        OPTIONS = ""   # Phase 5

    # ── Accessories ───────────────────────────────────────────────────────
    class Accessories:
        PANEL_BTN   = ""   # Phase 5
        LOAD_MORE   = ""   # Phase 5
        ITEMS       = ""   # Phase 5
        ADD_BTN     = ""   # Phase 5
        REMOVE_BTN  = ""   # Phase 5
        PRICE_TOTAL = ""   # Phase 5

    # ── Interior ──────────────────────────────────────────────────────────
    class Interior:
        INTERIOR_TAB    = ""   # Phase 5
        FRONT_SEAT_BTN  = ""   # Phase 5
        REAR_SEAT_BTN   = ""   # Phase 5

    # ── Hotspots ──────────────────────────────────────────────────────────
    class Hotspots:
        TOGGLE      = ""   # Phase 5
        INFO_PANEL  = ""   # Phase 5
