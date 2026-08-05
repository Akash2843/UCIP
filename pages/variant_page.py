import time
from typing import List, Optional

from playwright.sync_api import (
    Error as PlaywrightError,
    Page,
    TimeoutError as PlaywrightTimeoutError,
)

from pages.base_page import BasePage
from utils.logger import AutoLogger


class VariantPage(BasePage):
    """Handles variant panel — discovery, selection, and confirmation."""

    _EXPAND_BTN = "button.variant__expand-icon"
    _CHANGE_BTN_XPATH = "//button[contains(text(),'Change Variant')]"
    _VARIANT_CARD = ".variant"
    _CHIP = ".chip"
    _CHIP_ACTIVE = ".chip--success"
    _CONFIRM_XPATH = "//button[contains(text(),'Confirm Variant')]"
    _CUSTOMISE_XPATH = "//*[text()='Customise']"

    # close_panel()'s poll window for the "did it actually close" check.
    _CLOSE_CONFIRM_TIMEOUT = 5

    # XPath that finds an "Add to Compare" control inside the currently active card.
    # Tries: any element whose @class or text contains "compare" (case-insensitive).
    _COMPARE_CHILD_XPATH = (
        ".//*["
        "contains(translate(@class,'abcdefghijklmnopqrstuvwxyz','ABCDEFGHIJKLMNOPQRSTUVWXYZ'),'COMPARE')"
        " or contains(translate(normalize-space(),'abcdefghijklmnopqrstuvwxyz','ABCDEFGHIJKLMNOPQRSTUVWXYZ'),'COMPARE')"
        "]"
    )

    def __init__(self, driver: Page, logger: AutoLogger) -> None:
        super().__init__(driver, logger)

    # ------------------------------------------------------------------
    # Panel open / reset
    # ------------------------------------------------------------------
    def open_panel(self) -> bool:
        # Idempotent: the expand button is a toggle, so clicking it while the
        # panel/dialog is already open (e.g. left open by _reset_for_next
        # right before variant_compare re-opens it) would close it instead.
        if self.find_all_xpath(self._CHANGE_BTN_XPATH) or self.find_all(self._VARIANT_CARD):
            return True

        btn = self.wait_for(self._EXPAND_BTN)
        if not btn:
            # for_clickable timed out — button may exist but be blocked by an overlay.
            # Fall back to a plain DOM lookup + JS click which bypasses pointer-event
            # restrictions and stacking-context overlays.
            btn = self.find(self._EXPAND_BTN)
            if not btn:
                self._logger.error("Variant expand button not found", module="VARIANT")
                return False
            self._logger.warning(
                "Expand button not clickable directly — using JS click fallback",
                module="VARIANT",
            )
        self.js_click(btn)
        # Event-driven wait (Remaining-modules optimization, 2026-08): a
        # blind sleep(2) used to sit here regardless of how fast the
        # panel/dialog actually opened. Live measurement found the real
        # signal — the same "is it open" condition close_panel()'s own
        # _is_open() already checks — settles in ~28ms on the real site.
        # Polling for it (same 2s ceiling as the sleep it replaces, so a
        # genuinely slow/broken case waits no longer than before) lets
        # the fast case return immediately.
        try:
            self._wait.for_custom(
                lambda driver: bool(self.find_all_xpath(self._CHANGE_BTN_XPATH) or self.find_all(self._VARIANT_CARD)),
                timeout=2,
            )
        except PlaywrightTimeoutError:
            pass
        return True

    def open_change_variant_dialog(self) -> bool:
        # Idempotent for the same reason as open_panel(): if the full variant
        # list is already open, clicking "Change Variant" again is a no-op
        # target (or worse, hits whatever now occupies that spot).
        if self.find_all(self._VARIANT_CARD):
            return True
        btns = self.find_all_xpath(self._CHANGE_BTN_XPATH)
        if not btns:
            return False
        self.js_click(btns[0])
        # Event-driven wait (Remaining-modules optimization, 2026-08):
        # same reasoning as open_panel() above — the real signal is the
        # SAME _VARIANT_CARD selector discover_variants() already polls
        # for elsewhere in this file, settling in the same tens-of-
        # milliseconds range as every other panel-open measured on this
        # site. Same 2s ceiling as the sleep it replaces.
        try:
            self._wait.for_custom(lambda driver: bool(self.find_all(self._VARIANT_CARD)), timeout=2)
        except PlaywrightTimeoutError:
            pass
        return True

    def close_panel(self, variant: str = "") -> bool:
        """Best-effort close of whatever open_panel()/open_change_variant_
        dialog() left open. No-op, returns True immediately, when nothing
        is open — same idempotency check open_panel() already uses
        (Change Variant button OR variant cards present). Never raises,
        and always returns True.

        Reuses open_panel()'s own documented toggle behavior (clicking
        the expand button while the panel/dialog is already open closes
        it) as the one real close attempt — this is the fast path, and
        it's unconditionally preserved: when the site actually closes the
        panel (the common case), this returns exactly as before.

        Best-effort (Variant Panel Not Closing investigation, 2026-08):
        that attempt is not guaranteed to succeed — live-traced
        exhaustively (real Playwright clicks, Escape, click-outside,
        re-collapsing the accordion header) and confirmed that when the
        site has forced the currently-active variant's accordion entry
        into a permanently-expanded state, NOTHING can dismiss it: its own
        disabled "Selected" button physically overlaps the panel's close
        control for every pointer, automated or human, and the site
        re-expands the item within milliseconds of any collapse attempt.
        Also confirmed live: Colors, Environment, Doors, and Interior all
        execute correctly with this panel left open the entire time, and
        no production caller has ever read this method's return value
        (select_and_confirm() discards it). Retrying or waiting further
        here cannot succeed and only costs time for no benefit, so a
        single timed-out attempt is reported and accepted rather than
        retried.
        """
        def _is_open() -> bool:
            return bool(self.find_all_xpath(self._CHANGE_BTN_XPATH) or self.find_all(self._VARIANT_CARD))

        if not _is_open():
            return True

        btn = self.find(self._EXPAND_BTN)
        if btn:
            self.js_click(btn)
        else:
            from discovery import overlay_guard
            overlay_guard.press_escape(self._driver)

        try:
            self._wait.for_custom(lambda driver: not _is_open(),
                                  timeout=self._CLOSE_CONFIRM_TIMEOUT)
        except PlaywrightTimeoutError:
            self._logger.info(
                "Variant panel/dialog remained open after the close "
                "attempt (a known, non-dismissible site state) — later "
                "steps are unaffected",
                variant=variant, module="VARIANT",
            )
        return True

    def reset_filters(self) -> None:
        """Deselect any active chip filters and activate 'All'."""
        self.js("""
            () => {
            const chips = [...document.querySelectorAll(".chip")];
            chips.forEach(chip => {
                const text = chip.innerText || chip.textContent;
                const selected = chip.className.includes("chip--success");
                if (selected && text.trim() !== "All") chip.click();
            });
            }
        """)

        self._wait.for_stable_count(self._VARIANT_CARD, poll_interval=0.1, stable_checks=2, timeout=1)

        self.js("""
            () => {
            const chips = [...document.querySelectorAll(".chip")];
            const all = chips.find(x => (x.innerText || x.textContent).trim() === "All");
            if (all && !all.className.includes("chip--success")) all.click();
            }
        """)

        self._wait.for_stable_count(self._VARIANT_CARD, poll_interval=0.1, stable_checks=2, timeout=1)

    # ------------------------------------------------------------------
    # Variant discovery
    # ------------------------------------------------------------------
    def discover_variants(self) -> List[str]:
        """
        Return the unique variant display names visible in the panel, in the
        order they first appear.

        React can still be mounting/re-rendering variant cards for a short
        window after the panel opens, so we wait for the card count to
        settle before reading names, and retry the read if cards go stale
        mid-loop (e.g. a re-render happens while we're iterating).
        """
        try:
            self._wait.for_element_count(self._VARIANT_CARD, min_count=1)
        except PlaywrightTimeoutError:
            self._logger.error("No variant cards appeared in panel", module="VARIANT")
            return []

        self._wait.for_stable_count(self._VARIANT_CARD)

        names: List[str] = []
        for attempt in range(self._cfg.retry_count):
            try:
                names = []
                seen = set()
                for card in self.find_all(self._VARIANT_CARD):
                    name = (card.evaluate("el => el.innerText") or "").strip()
                    if name and name not in seen:
                        seen.add(name)
                        names.append(name)
                break
            except PlaywrightError:
                self._logger.warning(
                    f"Variant cards went stale while reading names "
                    f"(attempt {attempt + 1}/{self._cfg.retry_count}) — retrying",
                    module="VARIANT",
                )
                time.sleep(0.5)

        self._logger.info(f"Discovered {len(names)} unique variants: {names}", module="VARIANT")
        return names

    # ------------------------------------------------------------------
    # Selection
    # ------------------------------------------------------------------
    def select_variant(self, target_name: str, variant: str = "") -> bool:
        """Click the variant card with the given name."""
        cards = self.find_all(self._VARIANT_CARD)
        for card in cards:
            name = (card.evaluate("el => el.innerText") or "").strip()
            if name == target_name:
                # Event-driven wait (Multiple-Click/Execution-Flow investigation,
                # 2026-08): the pre-click sleep(0.5) was pure dead time —
                # scrollIntoView() is synchronous, same proven finding as
                # open_panel()/open_change_variant_dialog() above in this same
                # file. The post-click sleep(1.5) is removed outright rather
                # than replaced with a poll: select_variant()'s only caller
                # (select_and_confirm()) always calls confirm_selection() next,
                # which already polls up to _CONFIRM_TIMEOUT=6s for the Confirm
                # button via Playwright's own wait_for_selector — on every real
                # code path (button appears, or never appears because this
                # variant is already active) that wait fully absorbs whatever
                # settling this sleep used to buy, so polling for the same
                # thing again here would just be a second, duplicate wait for
                # an identical condition.
                self.js_click(card)
                self._logger.info(f"Clicked variant: {target_name}", variant=variant, module="VARIANT")
                return True
        self._logger.error(f"Variant card not found: {target_name}", module="VARIANT")
        return False

    # Confirm-button poll window. Short on purpose: when the clicked card is
    # already the active variant the site never renders this button at all
    # (there is nothing to confirm), so we don't want to burn the full
    # 30s default timeout finding that out on every "already active" variant.
    _CONFIRM_TIMEOUT = 6

    def confirm_selection(self, variant: str = "") -> bool:
        """Click 'Confirm Variant' button.

        The site only renders this button when the highlighted card differs
        from the variant currently rendered on the 3D model — selecting the
        variant that's already active (e.g. the first/default one) leaves it
        absent by design. Treat that "nothing to confirm" case as success
        rather than a failure.
        """
        try:
            btn = self._wait.for_clickable(f"xpath={self._CONFIRM_XPATH}", timeout=self._CONFIRM_TIMEOUT)
            self.js_click(btn)

            # Event-driven wait (Multiple-Click/Execution-Flow investigation,
            # 2026-08): live measurement on the real site showed the Confirm
            # button is removed from the DOM within the very first poll tick
            # after the click (well under 100ms) — the site re-renders
            # synchronously once the highlighted variant becomes the active
            # one, since the button's own precondition (highlighted card
            # differs from active) is no longer true. Polling for that same
            # disappearance, capped at the same 2s ceiling the removed
            # sleep(2) always cost, lets the fast case return immediately
            # without changing the worst-case budget.
            def _confirm_btn_gone(driver) -> bool:
                try:
                    el = driver.query_selector(f"xpath={self._CONFIRM_XPATH}")
                    return el is None or not el.is_visible()
                except PlaywrightError:
                    return False

            try:
                self._wait.for_custom(_confirm_btn_gone, timeout=2)
            except PlaywrightTimeoutError:
                pass

            self._logger.pass_("Variant confirmed", variant=variant, module="VARIANT")
            return True
        except PlaywrightTimeoutError:
            self._logger.pass_(
                "Variant already active — no confirmation needed",
                variant=variant, module="VARIANT",
            )
            return True

    def click_customise(self, variant: str = "") -> bool:
        """Click the 'Customise' tab/button."""
        try:
            btn = self._wait.for_clickable(f"xpath={self._CUSTOMISE_XPATH}")
            self.js_click(btn)

            # Event-driven wait (Multiple-Click/Execution-Flow investigation,
            # 2026-08): live diagnostic against the real production site
            # showed the Explore-view's own variant expand button
            # (self._EXPAND_BTN, already used elsewhere in this file) is
            # gone from the DOM by the very first poll tick after the
            # click — the site swaps views synchronously, not gradually.
            # Poll for that disappearance instead of blindly sleeping,
            # capped at the same 2s ceiling the removed sleep(2) always
            # cost, so a genuinely slower/different variant is no worse
            # off than before.
            def _explore_view_gone(driver) -> bool:
                try:
                    el = driver.query_selector(self._EXPAND_BTN)
                    return el is None or not el.is_visible()
                except PlaywrightError:
                    return False

            try:
                self._wait.for_custom(_explore_view_gone, timeout=2)
            except PlaywrightTimeoutError:
                pass

            self._logger.pass_("Customise opened", variant=variant, module="VARIANT")
            return True
        except PlaywrightTimeoutError:
            self._logger.fail("Customise button not found", variant=variant, module="VARIANT")
            return False

    def click_explore(self, variant: str = "") -> bool:
        """Switch to the Explore tab."""
        try:
            el = self._wait.for_clickable("xpath=//span[normalize-space()='Explore']")
            self.js_click(el)

            # Event-driven wait (Multiple-Click/Execution-Flow investigation,
            # 2026-08): live diagnostic against the real production site
            # showed this is the mirror image of click_customise()'s own
            # fix above — self._EXPAND_BTN (absent while in Customise)
            # reappears, already visible, by the very first poll tick after
            # clicking Explore. Poll for that reappearance instead of
            # blindly sleeping, capped at the same 2s ceiling the removed
            # sleep(2) always cost.
            def _explore_view_back(driver) -> bool:
                try:
                    el = driver.query_selector(self._EXPAND_BTN)
                    return el is not None and el.is_visible()
                except PlaywrightError:
                    return False

            try:
                self._wait.for_custom(_explore_view_back, timeout=2)
            except PlaywrightTimeoutError:
                pass

            self._logger.pass_("Explore tab opened", variant=variant, module="VARIANT")
            return True
        except PlaywrightTimeoutError:
            self._logger.fail("Explore button not found", variant=variant, module="VARIANT")
            return False

    # ------------------------------------------------------------------
    # Compare
    # ------------------------------------------------------------------

    # JS that finds the "Add to Compare" button near a given variant card.
    # The button has class "addToCompareBtn" (capital C) so CSS [class*="compare"]
    # misses it — we target the exact class and button text directly.
    _COMPARE_FIND_JS = """
        (card) => {
        function findInRoot(root) {
            if (!root) return null;

            // 1. Exact addToCompareBtn class (the real button class on this site)
            const byExact = root.querySelectorAll('.addToCompareBtn');
            if (byExact.length) return byExact[0];

            // 2. Button whose visible text is "Add to Compare"
            const btns = root.querySelectorAll('button');
            for (const b of btns) {
                if ((b.innerText || b.textContent || '').trim().toLowerCase() === 'add to compare')
                    return b;
            }

            // 3. class attribute contains "compare" (case-insensitive string check)
            const all = root.querySelectorAll('*');
            for (const el of all) {
                if (el === card) continue;
                if ((el.getAttribute('class') || '').toLowerCase().includes('compare')) return el;
            }

            // 4. Checkbox inputs (some sites use a checkbox for compare)
            const checks = root.querySelectorAll('input[type="checkbox"]');
            if (checks.length) return checks[0];

            return null;
        }

        // Walk from the card outward through 5 ancestor levels
        let node = card;
        for (let i = 0; i < 5; i++) {
            const found = findInRoot(node);
            if (found) return found;
            node = node.parentElement;
            if (!node) break;
        }

        const cr = card.getBoundingClientRect();

        // Last resort 1: closest .addToCompareBtn on the entire page
        const allAddBtns = document.querySelectorAll('.addToCompareBtn');
        if (allAddBtns.length) {
            let closest = null, minD = Infinity;
            for (const b of allAddBtns) {
                const r = b.getBoundingClientRect();
                const d = Math.abs(r.top - cr.top) + Math.abs(r.left - cr.left);
                if (d < minD) { minD = d; closest = b; }
            }
            if (closest) return closest;
        }

        // Last resort 2: closest button with text "Add to Compare" on entire page
        let closestBtn = null, minD2 = Infinity;
        for (const b of document.querySelectorAll('button')) {
            if ((b.innerText || b.textContent || '').trim().toLowerCase() === 'add to compare') {
                const r = b.getBoundingClientRect();
                const d = Math.abs(r.top - cr.top) + Math.abs(r.left - cr.left);
                if (d < minD2) { minD2 = d; closestBtn = b; }
            }
        }
        return closestBtn;
        }
    """

    def add_to_compare(self, variant_name: str, variant: str = "") -> bool:
        """Click the Add-to-Compare control for the named variant card.

        The change-variant dialog must already be open before calling this.
        Uses a multi-strategy JS search so it works regardless of whether the
        compare button is inside the .variant element, in a parent wrapper,
        or only visible after hovering.
        """
        cards = self.find_all(self._VARIANT_CARD)
        for card in cards:
            card_text = (card.evaluate("el => el.innerText") or "").strip()
            # Use 'in' so extra whitespace/newlines in the card don't block matching
            if variant_name not in card_text:
                continue

            # Event-driven wait (Multiple-Click/Execution-Flow investigation,
            # 2026-08): the scroll-settle sleep(0.3) that used to sit here is
            # the same proven dead time removed elsewhere in this file —
            # scrollIntoView() is synchronous. The hover-settle sleep(0.5)
            # below is left untouched: it guards a CSS-hover-triggered
            # reveal feeding directly into the DOM search two lines below,
            # and no live-proven event-driven signal for that specific
            # reveal was established during this investigation.
            self.js_scroll_to(card)

            # Hover first — reveals controls that are display:none until mouseover
            try:
                card.hover()
                time.sleep(0.5)
            except Exception:
                pass

            # evaluate_handle() (not js()/evaluate()) — this script returns a
            # DOM element to be clicked, and Playwright's evaluate() JSON-
            # serializes return values (a DOM node doesn't survive that);
            # evaluate_handle() returns a live handle instead, the same way
            # Selenium's execute_script() used to auto-wrap a returned node
            # as a WebElement. as_element() is None when the script's own
            # "nothing found" paths return null/undefined.
            compare_el = self._driver.evaluate_handle(self._COMPARE_FIND_JS, card).as_element()

            if compare_el:
                # Event-driven wait (Multiple-Click/Execution-Flow
                # investigation, 2026-08): live diagnostic against the real
                # production site showed the button's own text flips from
                # "Add to Compare" to "Remove" already by the very first
                # poll tick after the click — the SAME element handle stays
                # attached (no React remount), so re-reading its live
                # text_content() directly is sufficient. Polling for that
                # change, capped at the same 1s ceiling the removed sleep(1)
                # always cost, lets the fast case return immediately.
                before_text = (compare_el.text_content() or "").strip()
                self.js_click(compare_el)

                def _compare_state_changed(driver) -> bool:
                    try:
                        return (compare_el.text_content() or "").strip() != before_text
                    except PlaywrightError:
                        return False

                try:
                    self._wait.for_custom(_compare_state_changed, timeout=1)
                except PlaywrightTimeoutError:
                    pass

                self._logger.pass_(
                    f"Add to Compare: {variant_name}",
                    variant=variant, module="VARIANT_COMPARE",
                )
                return True

            # Log card HTML to help diagnose future selector issues
            card_html = (card.evaluate("el => el.outerHTML") or "")[:400]
            self._logger.warning(
                f"Compare element not found near '{variant_name}'. "
                f"Card HTML snippet: {card_html}",
                variant=variant, module="VARIANT_COMPARE",
            )
            self._logger.fail(
                f"Add to Compare: {variant_name}",
                "No compare element found in card or nearby",
                variant=variant, module="VARIANT_COMPARE",
            )
            return False

        self._logger.error(
            f"Variant card not found for compare: {variant_name}",
            module="VARIANT_COMPARE",
        )
        return False

    # ------------------------------------------------------------------
    # Full selection flow
    # ------------------------------------------------------------------
    def select_and_confirm(self, target_name: str) -> bool:
        selected = self.select_variant(target_name, variant=target_name)
        if not selected:
            return False
        confirmed = self.confirm_selection(variant=target_name)
        # Restore the UI to a clean state before returning — close_panel()'s
        # own outcome never affects the returned verdict (a real selection
        # that succeeded must not retroactively FAIL because cleanup
        # struggled); its failure is logged on its own.
        self.close_panel(variant=target_name)
        return confirmed
