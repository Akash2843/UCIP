"""
discovery/generic_variant_page.py — DOM-agnostic fallback variant picker.

Used only when pages/variant_page.py's Nexa/Arena pattern (".variant"
cards behind "button.variant__expand-icon") finds nothing on the live DOM
— never in place of it when the pattern works. Implements the same
minimal interface ExecutionEngine and the variants/compare/accessories
plugins already call on "vp" (open_panel, open_change_variant_dialog,
reset_filters, discover_variants, select_and_confirm, click_customise,
click_explore, add_to_compare) so it can be swapped in as a drop-in
replacement without any engine or plugin code changing.

Discovery relies on discovery/generic_variant_scanner.py to find and tag
a card-group or <select> that looks like a variant/trim picker. A picker
that requires a real change-variant *dialog* to be opened first (a
Nexa-only concept) has no generic equivalent — open_panel /
open_change_variant_dialog / reset_filters are no-ops here on purpose,
not failures, since whatever was found is assumed to already be visible.
"""
from __future__ import annotations

import time
from typing import List, Optional

from playwright.sync_api import Page

from adapters.base import VariantPicker
from discovery import generic_variant_scanner as scanner
from discovery.webgl import bridge as webgl_bridge
from utils.logger import AutoLogger
from utils.waits import SmartWait


class GenericVariantPage(VariantPicker):
    """Heuristic variant picker discovered purely from DOM structure.

    Implements the universal VariantPicker protocol (Phase 2): a generic
    picker declares NO optional capabilities — compare trays and customise
    tabs are adapter conventions it never has to pretend to understand.
    The legacy method surface is retained for transitional callers."""

    _CARD_CSS = "[data-mcap-variant-card]"
    _SELECT_CSS = "[data-mcap-variant-select]"
    _RADIO_CSS = "[data-mcap-variant-radio]"
    _TAB_CSS = "[data-mcap-variant-tab]"

    # Medium 11 (Fixed sleeps in generic variant picker, 2026-08): bounded
    # timeout for the additive post-click settle confirmation below —
    # small and specific to what a variant swap actually needs (a 3D-render
    # change and/or an asset fetch), not SmartWait.for_full_stable_state()'s
    # much broader, DOM-remount-inclusive composed wait.
    _POST_CLICK_SETTLE_TIMEOUT_S = 5.0

    # Declared capabilities: none — a generically-discovered picker has no
    # verified compare tray, customise tab, or panel flow.
    capabilities = frozenset()

    # Legacy flag kept for transitional callers; the protocol answer is
    # supports("compare").
    supports_compare = False

    def __init__(self, driver: Page, logger: AutoLogger) -> None:
        self._driver = driver
        self._logger = logger
        self._kind: Optional[str] = None  # "cards" | "select" | "radio" | "tabs"
        self._score: Optional[int] = None
        self._recipe: Optional[dict] = None  # durable re-tag recipe (Phase 5)

    @property
    def kind(self) -> Optional[str]:
        return self._kind

    @property
    def score(self) -> Optional[int]:
        return self._score

    # ------------------------------------------------------------------
    # Universal VariantPicker protocol
    # ------------------------------------------------------------------
    def list_options(self) -> List[str]:
        return self.discover_variants()

    def select(self, name: str) -> bool:
        return self.select_and_confirm(name)

    def reset(self) -> None:
        # Whatever the scanner tagged stays visible — nothing to reopen.
        return None

    # ------------------------------------------------------------------
    # Legacy surface (transitional) — panel/dialog/filters are concepts a
    # card-or-select picker doesn't have; report success rather than
    # failing callers written against the Nexa panel-driven flow.
    # ------------------------------------------------------------------
    def open_panel(self) -> bool:
        return True

    def open_change_variant_dialog(self) -> bool:
        return True

    def reset_filters(self) -> None:
        return None

    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------
    def discover_variants(self) -> List[str]:
        result = scanner.scan(webgl_bridge.make_js_exec(self._driver))
        if not result:
            self._logger.error(
                "Generic variant scan found no candidate picker", module="VARIANT"
            )
            return []

        self._kind = result["kind"]
        self._score = result.get("score")
        self._recipe = result.get("recipe")
        names: List[str] = []
        seen = set()
        for raw in result["texts"]:
            name = raw.strip()
            if name and name not in seen:
                seen.add(name)
                names.append(name)

        self._logger.info(
            f"Generic discovery found {len(names)} variant-like option(s) via "
            f"'{self._kind}' heuristic (score={result['score']}): {names}",
            module="VARIANT",
        )
        return names

    # ------------------------------------------------------------------
    # Selection
    # ------------------------------------------------------------------
    _RADIO_LABEL_JS = r"""
        (input) => {
        if (input.id) {
            const byFor = document.querySelector(`label[for="${CSS.escape(input.id)}"]`);
            if (byFor) return (byFor.innerText || byFor.textContent || '').trim();
        }
        const parentLabel = input.closest('label');
        if (parentLabel) return (parentLabel.innerText || parentLabel.textContent || '').trim();
        return (input.value || '').trim();
        }
    """

    def select_and_confirm(self, target_name: str) -> bool:
        if self._kind == "select":
            return self._select_option(target_name)
        if self._kind == "radio":
            return self._click_radio(target_name)
        if self._kind == "tabs":
            return self._click_tagged(self._TAB_CSS, target_name)
        return self._click_tagged(self._CARD_CSS, target_name)

    def _find_tagged(self, css: str):
        """Self-healing lookup (Phase 5): the data-mcap tags are wiped by
        framework re-renders — when the tagged elements are gone, re-find
        and re-tag them from the durable recipe before giving up."""
        els = self._driver.query_selector_all(css)
        if els or not self._recipe:
            return els
        from discovery import selector_recipe
        restored = selector_recipe.re_resolve(self._driver.evaluate, self._recipe)
        if restored:
            self._logger.info(
                f"Re-tagged {restored} variant element(s) from the selector "
                "recipe after a page re-render",
                module="VARIANT",
            )
        return self._driver.query_selector_all(css)

    def _confirm_settle(self) -> None:
        """Additive, bounded settle confirmation for GenericVariantPage
        only (Medium 11: Fixed sleeps in generic variant picker, 2026-08).
        Runs AFTER the existing fixed post-click sleep in each selection
        method below, never replacing or shortening it — mirrors
        SmartWait.for_full_stable_state()'s own explicit design note
        ("adds intelligence on top of the existing floor, never replaces
        or shortens it"), just narrower in scope.

        This is the fallback tier used only on an unknown, differently-
        built configurator — unlike pages/variant_page.py's fixed timings
        (tuned against one known, live-tested site family), a fixed sleep
        here has no site to have been validated against, so a genuinely
        slower unknown site can silently be read mid-transition once the
        fixed floor elapses. for_canvas_stable()/for_network_idle() give
        it a little more, evidence-driven patience when signals show it's
        still changing; a page that's already settled (or has neither
        signal to observe) returns in roughly one poll cycle. Never
        raises — both primitives already treat "nothing to observe" (no
        canvas, no readable Performance API) as an immediate, harmless
        return, matching their own documented contracts."""
        wait = SmartWait(self._driver, timeout=self._POST_CLICK_SETTLE_TIMEOUT_S)
        wait.for_canvas_stable()
        wait.for_network_idle()

    def _click_tagged(self, css: str, target_name: str) -> bool:
        for el in self._find_tagged(css):
            # el.innerText is a live rendered-text property, not a static
            # HTML attribute — get_attribute("innerText") would only ever
            # return None (Playwright, unlike Selenium, never special-cases
            # this), so a direct property read is required here.
            text = (el.evaluate("el => el.innerText") or "").strip()
            if text != target_name:
                continue
            try:
                self._driver.evaluate(
                    "(el) => el.scrollIntoView({block:'center'})", el
                )
                time.sleep(0.3)
                self._driver.evaluate("(el) => el.click()", el)
                time.sleep(1.5)
                self._confirm_settle()
                self._logger.info(
                    f"Clicked variant (generic): {target_name}", module="VARIANT"
                )
                return True
            except Exception as exc:
                self._logger.error(
                    f"Generic variant click failed: {exc}", module="VARIANT"
                )
                return False
        self._logger.error(
            f"Generic variant element not found: {target_name}", module="VARIANT"
        )
        return False

    def _click_radio(self, target_name: str) -> bool:
        for el in self._find_tagged(self._RADIO_CSS):
            try:
                text = (self._driver.evaluate(self._RADIO_LABEL_JS, el) or "").strip()
            except Exception:
                continue
            if text != target_name:
                continue
            try:
                self._driver.evaluate(
                    "(el) => el.scrollIntoView({block:'center'})", el
                )
                time.sleep(0.3)
                self._driver.evaluate("(el) => el.click()", el)
                time.sleep(1.5)
                self._confirm_settle()
                self._logger.info(
                    f"Selected variant radio (generic): {target_name}", module="VARIANT"
                )
                return True
            except Exception as exc:
                self._logger.error(
                    f"Generic radio click failed: {exc}", module="VARIANT"
                )
                return False
        self._logger.error(
            f"Generic variant radio not found: {target_name}", module="VARIANT"
        )
        return False

    def _select_option(self, target_name: str) -> bool:
        try:
            el = self._driver.query_selector(self._SELECT_CSS)
            el.select_option(label=target_name)
            time.sleep(1.5)
            self._confirm_settle()
            self._logger.info(
                f"Selected variant option (generic): {target_name}", module="VARIANT"
            )
            return True
        except Exception as exc:
            self._logger.error(
                f"Generic option select failed: {exc}", module="VARIANT"
            )
            return False

    # ------------------------------------------------------------------
    # Capabilities with no generic equivalent — a dedicated "Customise"
    # tab and an "Add to Compare" control are Nexa-specific concepts.
    # Returning False (not raising) lets accessories/compare plugins
    # degrade to a clean SKIP/FAIL instead of crashing the run.
    # ------------------------------------------------------------------
    def click_customise(self, variant: str = "") -> bool:
        return False

    def click_explore(self, variant: str = "") -> bool:
        return False

    def add_to_compare(self, variant_name: str, variant: str = "") -> bool:
        return False
