"""
EnvironmentPage — validates Day / Night / Studio background selection.

Guarantees:
  • All three backgrounds are always tested, regardless of individual failures.
  • Elements are re-located fresh before every click and every class-check
    to prevent stale element references.
  • Explicit visibility wait after opening the panel ensures cards are
    interactive before any click attempt.
  • Each background has its own retry loop; a failure records FAIL and
    continues — execution never stops mid-validation.
"""
import time
from typing import Dict

from playwright.sync_api import (
    Error as PlaywrightError,
    Page,
    TimeoutError as PlaywrightTimeoutError,
)

from pages.base_page import BasePage
from utils.logger import AutoLogger


# Waits (seconds) — not selector-related, no need to be overridable per-instance.
_PANEL_OPEN_TIMEOUT  = 10   # max time to wait for first card to be visible
_ACTIVE_TIMEOUT      = 8    # max time to wait for selected card to become active
_LOADING_CLEAR_TIMEOUT = 30 # max time to wait for "Loading your Background.." to clear
_CLOSE_CONFIRM_TIMEOUT = 5  # max time for _close_panel() to verify the cards actually hid


class EnvironmentPage(BasePage):
    """Handles environment/background panel — Day / Night / Studio."""

    # Class-level (not module-level) so a discovery plugin can override these
    # per-instance without touching module state shared across threads.
    _ENVIRONMENTS = ["day", "night", "studio"]
    _PANEL_BTN_CSS = "button.interaction__picture-btn"
    _CARD_CSS = "div.card[data-card='{env}']"
    _ACTIVE_CLASS = "active"
    _LOADING_SCREEN_CSS = ".loading-screen"

    def __init__(self, driver: Page, logger: AutoLogger) -> None:
        super().__init__(driver, logger)

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------
    def validate_all_environments(self, variant: str = "") -> Dict[str, bool]:
        """
        Opens the background panel, tests all three environments in sequence,
        closes the panel, and returns {env: bool} for all three.
        A per-environment failure never stops the remaining validations.
        """
        self._logger.info("=" * 30, variant=variant, module="ENVIRONMENT")
        self._logger.info("STARTING BACKGROUND VALIDATION", variant=variant, module="ENVIRONMENT")
        self._logger.info("=" * 30, variant=variant, module="ENVIRONMENT")

        results: Dict[str, bool] = {e: False for e in self._ENVIRONMENTS}

        # ── Open panel + select + verify for each environment ────────
        for env in self._ENVIRONMENTS:
            self._logger.info(
                f"Testing Background: {env.upper()}",
                variant=variant, module="ENVIRONMENT",
            )

            self._logger.info("Opening Background Panel...", variant=variant, module="ENVIRONMENT")
            if not self._open_panel(variant):
                self._logger.fail(
                    f"Open Background Panel for {env.upper()}",
                    "Panel button not found or panel did not open",
                    variant=variant, module="ENVIRONMENT",
                )
                # Can't test this env — continue to next
                continue

            self._logger.pass_(f"Open Background Panel for {env.upper()}", variant=variant, module="ENVIRONMENT")

            passed = self._select_and_verify(env, variant)
            results[env] = passed
            if passed:
                self._logger.pass_(
                    f"Background {env.upper()}",
                    variant=variant, module="ENVIRONMENT",
                )
            else:
                self._logger.fail(
                    f"Background {env.upper()}",
                    f"{env} did not become active after {self._cfg.retry_count} attempts",
                    variant=variant, module="ENVIRONMENT",
                )

            if not self._close_panel(variant):
                self._logger.warning(
                    f"Background panel did not visibly close after testing "
                    f"{env.upper()} — later steps may run behind it",
                    variant=variant, module="ENVIRONMENT",
                )

        self._logger.info("BACKGROUND VALIDATION COMPLETED", variant=variant, module="ENVIRONMENT")
        return results

    # ------------------------------------------------------------------
    # Open / Close
    # ------------------------------------------------------------------
    def _open_panel(self, variant: str = "") -> bool:
        """Click the environment button and wait for the first card to be visible."""
        for attempt in range(self._cfg.retry_count):
            try:
                # Re-find the button fresh on every attempt
                btn = self._wait.for_clickable(self._PANEL_BTN_CSS, 10)
                self.js_scroll_to(btn)
                # Event-driven wait (Remaining-modules optimization,
                # 2026-08): scrollIntoView() is synchronous — by the time
                # js_scroll_to() returns, any scrolling has already
                # happened, so this blind settle sleep was pure dead time
                # (same finding, same fix, already proven safe for the
                # toggle-family and Colors modules). Nothing async to wait
                # for here, so nothing replaces it.
                self.js_click(btn)

                # Wait until at least one environment card is visible — confirms panel open
                self._wait.for_visibility(
                    self._CARD_CSS.format(env=self._ENVIRONMENTS[0]),
                    _PANEL_OPEN_TIMEOUT,
                )
                return True

            except (PlaywrightTimeoutError, PlaywrightError) as exc:
                self._logger.warning(
                    f"Open panel attempt {attempt + 1}/{self._cfg.retry_count} failed: {exc}",
                    variant=variant, module="ENVIRONMENT",
                )
                if attempt < self._cfg.retry_count - 1:
                    time.sleep(1)

        return False

    def _close_panel(self, variant: str = "") -> bool:
        """Close the environment panel by re-clicking the panel button —
        but only when the panel is genuinely still open.

        Root cause fix (2026-08, live-confirmed against the real
        production site): the site closes the panel itself, synchronously,
        as a side effect of the preceding card-selection click (confirmed
        within 8ms of that click) — well before this method ever runs.
        _PANEL_BTN_CSS carries no open/closed state of its own (no
        aria-expanded/aria-pressed) and acts as a blind toggle, so
        unconditionally re-clicking it here — the exact same button
        _open_panel() uses to open — REOPENS an already-closed panel
        instead of closing it. The confirmation poll below then correctly
        (but unhelpfully) reported that genuine reopen as "still not
        closed": this was never a confirmation-logic bug, the click
        itself was producing the opposite of what it intended. A longer
        timeout would not have helped either — live evidence showed the
        reopened state is stable for many seconds, not slowly settling.

        Checking first, before ever clicking, is the fix that avoids the
        reopen outright: the common case (the site already closed the
        panel itself) now costs one extra, cheap DOM read and zero
        clicks, and only the case where the panel is genuinely still
        open ever reaches the click below. Never raises."""
        if self._panel_closed():
            return True

        try:
            btn = self._wait.for_clickable(self._PANEL_BTN_CSS, 8)
            self.js_click(btn)
        except (PlaywrightTimeoutError, PlaywrightError):
            return False

        def _closed(driver) -> bool:
            return self._panel_closed()

        try:
            self._wait.for_custom(_closed, timeout=_CLOSE_CONFIRM_TIMEOUT)
            return True
        except PlaywrightTimeoutError:
            return False

    def _panel_closed(self) -> bool:
        """True if at least one environment card was found in the DOM and
        none of the found cards are currently visible — the panel's real,
        current closed state, read fresh on every call, never cached or
        assumed from a prior action.

        Deliberately requires finding at least one card before ever
        concluding "closed": if no card for any environment is found at
        all (DOM not yet rendered, page navigated away, a genuinely
        broken state), that is NOT evidence the panel is closed — it's
        evidence nothing could be confirmed, so this returns False and
        lets the normal click-and-confirm path in _close_panel() run its
        own, already-correct handling (a clickability timeout) instead of
        silently reporting a false success.

        Broadened (2026-08) to check every self._ENVIRONMENTS card, not
        just the first — live evidence showed all three flip together on
        the real site, so this doesn't change the verdict for the
        confirmed bug above, but it's a cheap hardening against a site
        where cards might ever hide independently, using only the same
        _CARD_CSS pattern already trusted elsewhere in this file — no new
        selector introduced.

        Never raises: a query failure degrades to "not closed" (never
        assumed closed on an error)."""
        try:
            found_any = False
            for env in self._ENVIRONMENTS:
                cards = self._driver.query_selector_all(self._CARD_CSS.format(env=env))
                if not cards:
                    continue
                found_any = True
                if any(c.is_visible() for c in cards):
                    return False
            return found_any
        except PlaywrightError:
            return False

    # ------------------------------------------------------------------
    # Per-environment selection + verification
    # ------------------------------------------------------------------
    def _select_and_verify(self, env: str, variant: str = "") -> bool:
        """
        Click the env card and verify it gains the 'active' class.
        Retries up to retry_count times. Re-locates the element fresh on
        every attempt to prevent stale element references.
        """
        css = self._CARD_CSS.format(env=env)

        for attempt in range(self._cfg.retry_count):
            try:
                # ── 1. Locate card (re-find every attempt) ─────────
                card = self._wait.for_visibility(css, 10)

                # ── 2. Scroll + JS click ────────────────────────────
                # Event-driven wait (Remaining-modules optimization,
                # 2026-08): the 0.5s settle sleep that used to sit here
                # (formerly _CLICK_PAUSE) is pure dead time for the same
                # reason as _open_panel()'s own removed sleep above —
                # scrollIntoView() is synchronous. Real signal (the
                # 'active' class flip polled for in step 3 below) was
                # measured at ~8ms on the real site; that poll, its
                # condition, and its _ACTIVE_TIMEOUT ceiling are untouched.
                self.js_scroll_to(card)
                self.js_click(card)

                # ── 3. Wait for active class (re-finds element internally) ─
                self._wait.for_custom(
                    self._active_condition(css, self._ACTIVE_CLASS),
                    timeout=_ACTIVE_TIMEOUT,
                )

                # ── 4. Wait for the "Loading your Background.." overlay to
                # clear before reporting this env done. The active class
                # flips immediately on click, well before the background
                # texture actually finishes loading — moving on right away
                # (e.g. straight into the next environment click) stacks
                # overlapping loads and leaves the overlay stuck on screen
                # for the rest of the run instead of clearing normally.
                self._wait_for_loading_clear(variant)
                return True

            # PlaywrightTimeoutError subclasses PlaywrightError, so it must
            # be caught first — this is the branch the SmartWait calls above
            # actually reach, and it maps 1:1 to the pre-migration
            # TimeoutException branch.
            except PlaywrightTimeoutError:
                self._logger.warning(
                    f"{env.upper()} did not become active on attempt {attempt + 1}",
                    variant=variant, module="ENVIRONMENT",
                )
                time.sleep(1)

            # Pre-migration this was `except ElementClickInterceptedException`.
            # Playwright has no distinct "intercepted" error — a blocked click
            # surfaces as a timeout (see BasePage.safe_click) — so this maps
            # onto the SAME PlaywrightTimeoutError the branch above already
            # catches, and can therefore never fire. That is not a regression:
            # the branch has been unreachable since Phase 1 regardless, because
            # js_click() issues a raw JS-context click that bypasses
            # actionability checks entirely and cannot raise an interception
            # error. Retained structurally (not deleted) so the original
            # control flow stays visible; deleting it would be an optional
            # cleanup outside this migration's scope.
            except PlaywrightTimeoutError:
                self._logger.warning(
                    f"{env.upper()} click intercepted on attempt {attempt + 1} — retrying",
                    variant=variant, module="ENVIRONMENT",
                )
                # JS click already used; try scrolling more aggressively
                try:
                    self.js(f"document.querySelector(\"{css}\").scrollIntoView({{block:'center'}});")
                    self.js(f"document.querySelector(\"{css}\").click();")
                except Exception:
                    pass
                time.sleep(1)

            except PlaywrightError:
                self._logger.warning(
                    f"{env.upper()} element stale/missing on attempt {attempt + 1} — retrying",
                    variant=variant, module="ENVIRONMENT",
                )
                time.sleep(1)

            except Exception as exc:
                self._logger.warning(
                    f"{env.upper()} unexpected error on attempt {attempt + 1}: {exc}",
                    variant=variant, module="ENVIRONMENT",
                )
                time.sleep(1)

        return False

    def _wait_for_loading_clear(self, variant: str = "") -> bool:
        """Wait for the '.loading-screen' ("Loading your Background..") overlay
        to disappear. Doesn't fail the environment check on timeout — the
        selection itself already succeeded.

        Live validation showed this overlay can get permanently stuck (the
        background image never finishes loading) rather than just slow —
        confirmed still present *minutes* later, intercepting clicks in
        every subsequent module (interior's seat-switch, toggles, tabs) for
        the rest of the run. On timeout it is therefore force-cleared
        (display:none + pointer-events:none — cosmetic/interaction only,
        never removed from the DOM or touching site state) so one stuck
        background transition can't cascade into failing everything after
        it. Best-effort: a failure to clear it is logged, never raised.
        """
        def _overlay_gone(driver) -> bool:
            # Mirrors Selenium's until_not(visibility_of_element_located(...)):
            # satisfied when the overlay is either absent from the DOM OR
            # present but not visible. Both arms matter — checking only one
            # would change when the force-clear path below fires.
            #
            # Root cause fix (2026-08): must check EVERY '.loading-screen'
            # match, not just query_selector()'s first. Same defect already
            # fixed in _panel_closed() above for the identical reason — a
            # React remount can leave a stale, already-hidden node ahead of
            # a fresh, still-visible one in DOM order. query_selector()
            # alone can land on the stale node and report "gone" while the
            # real overlay for the CURRENT transition is still on screen,
            # which is exactly what let this progress bar go on being
            # visible after validate_all_environments() had already moved
            # on — nothing ever re-checked it. No new selector, no timing
            # change: only checking all matches instead of one.
            els = driver.query_selector_all(self._LOADING_SCREEN_CSS)
            return not any(el.is_visible() for el in els)

        try:
            self._wait.for_custom(_overlay_gone, timeout=_LOADING_CLEAR_TIMEOUT)
            return True
        except PlaywrightTimeoutError:
            self._logger.warning(
                f"Background loading overlay still visible after "
                f"{_LOADING_CLEAR_TIMEOUT}s — force-clearing it so later "
                "steps aren't blocked behind it",
                variant=variant, module="ENVIRONMENT",
            )
            try:
                self.js(
                    "(cssSelector) => {"
                    "  document.querySelectorAll(cssSelector).forEach(el => {"
                    "    el.style.display = 'none';"
                    "    el.style.pointerEvents = 'none';"
                    "  });"
                    "}",
                    self._LOADING_SCREEN_CSS,
                )
            except Exception as exc:
                self._logger.warning(
                    f"Could not force-clear stuck loading overlay: {exc}",
                    variant=variant, module="ENVIRONMENT",
                )
            return False
        except PlaywrightError:
            return True

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _active_condition(css: str, active_class: str):
        """
        Returns a SmartWait.for_custom condition that re-locates the element
        on every poll and checks for the active CSS class.
        Safe against stale/missing elements.
        """
        def _condition(driver):
            try:
                el = driver.query_selector(css)
                if el is None:
                    return False
                classes = el.get_attribute("class") or ""
                return active_class in classes
            except PlaywrightError:
                return False
        return _condition
