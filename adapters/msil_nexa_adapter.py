"""
adapters/msil_nexa_adapter.py — the MSIL/NEXA configurator convention as
an adapter.

Wraps pages.variant_page.VariantPage (button.variant__expand-icon expand
control, .variant cards, .chip/.chip--success filters, "Change Variant"/
"Confirm Variant" dialog) — today's trusted fast path, reached through the
adapter registry.

Phase 2: everything Nexa-shaped that used to leak into the universal
engine now lives here —
  * sniff() gates the adapter on one cheap DOM query (milliseconds), so a
    non-Nexa site never pays VariantPage.open_panel()'s 30 s timeout.
  * ready_hint lets the launch sequence shorten readiness detection on
    Nexa sites without the universal path ever knowing the selector.
  * NexaVariantPicker implements the universal VariantPicker protocol,
    DECLARES the compare/customise/explore capabilities this convention
    actually has, and owns the between-variant reset choreography
    (explore tab → panel → change-variant dialog → filters) that used to
    be hardcoded inside ExecutionEngine._reset_for_next. Legacy methods
    (add_to_compare, click_customise, open_panel, …) pass through to the
    wrapped VariantPage for the plugins that drive them.
"""
from __future__ import annotations

import time
from typing import List, Tuple

from adapters.base import ConfiguratorAdapter, SniffContext, VariantPicker
from adapters.registry import register_adapter
from pages.variant_page import VariantPage

_NEXA_EXPAND_BTN = "button.variant__expand-icon"

# Evidence-backed (Performance/Evidence-Quality Investigation, 2026-08-03):
# both proven, via direct live measurement against the real production
# site, to never produce a comparable value for FOVE. getModel()'s
# JSON.stringify() throws "Converting circular structure to JSON" after
# ~46s (a cameraControl -> webglRoot cycle in the engine's internal model
# graph); getScene()'s throws "RangeError: Invalid string length" after
# ~6s (the scene graph is too large to serialize). Both fall back to the
# fixed, information-free constant "[object Object]" every time regardless
# of the actual variant/color selected (discovery/verification.py's
# _API_SNAPSHOT_JS). Declaring them here — never in the universal engine
# itself — is what lets FOVE skip them from the very first capture of a
# session; see ConfiguratorAdapter.known_unserializable_getters. Purely
# additive: no existing selector, flow, or validation behavior changes.
_KNOWN_UNSERIALIZABLE_GETTERS = frozenset({"getModel", "getScene"})


class NexaVariantPicker(VariantPicker):
    """VariantPicker protocol over the Nexa panel-driven VariantPage."""

    capabilities = frozenset({"compare", "customise", "explore"})

    def __init__(self, vp: VariantPage) -> None:
        self._vp = vp

    # ── Universal protocol ─────────────────────────────────────────────
    def list_options(self) -> List[str]:
        return self._vp.discover_variants()

    def select(self, name: str) -> bool:
        return self._vp.select_and_confirm(name)

    def reset(self) -> None:
        """Between-variant reset — the Nexa choreography, verbatim from
        the engine it moved out of: back to the Explore tab, reopen the
        variant panel and change-variant dialog, clear chip filters."""
        self._vp.click_explore()
        time.sleep(2)
        self._vp.open_panel()
        self._vp.open_change_variant_dialog()
        self._vp.reset_filters()

    # ── Legacy passthrough (compare/accessories plugins drive these) ──
    def __getattr__(self, item):
        return getattr(self._vp, item)


@register_adapter
class MSILNexaAdapter(ConfiguratorAdapter):
    name = "msil_nexa"
    ready_hint = _NEXA_EXPAND_BTN
    known_unserializable_getters = _KNOWN_UNSERIALIZABLE_GETTERS

    def sniff(self, ctx: SniffContext) -> bool:
        """One DOM query: the Nexa expand control either exists or this
        isn't a Nexa-convention page — never spend a page-object timeout
        finding that out."""
        return ctx.css_count(_NEXA_EXPAND_BTN) > 0

    def discover_variants(self, driver, logger) -> Tuple[object, List[str]]:
        vp = VariantPage(driver, logger)
        if vp.open_panel() and vp.open_change_variant_dialog():
            vp.reset_filters()
            names = vp.discover_variants()
            if names:
                return NexaVariantPicker(vp), names
        return NexaVariantPicker(vp), []
