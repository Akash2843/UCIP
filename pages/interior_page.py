from typing import Callable, Dict, Optional

from playwright.sync_api import (
    Error as PlaywrightError,
    Page,
    TimeoutError as PlaywrightTimeoutError,
)

from pages.base_page import BasePage
from utils.logger import AutoLogger


class InteriorPage(BasePage):
    """Validates interior tab — opens interior view, front seat, rear seat."""

    # NOT a generic contains(text(),'Interior') XPath: the page has a hidden
    # <p> elsewhere containing that same text ahead of the real button in
    # document order, so element_to_be_clickable always resolved to the
    # hidden node and timed out — this is the precise, real toggle button.
    _INTERIOR_TAB_CSS = "button.interaction__int-btn"

    # The seat-row camera switch is a single element (div.switch-btn) whose
    # label toggles between "Front Seat" and "Rear Seat" — it names the
    # view you'll jump TO, not the one you're currently in. It is not a
    # <button>, and — critically — it only responds to a real WebDriver
    # click; the site's handler is bound in a way that a plain JS
    # arguments[0].click() (used everywhere else via js_click) never
    # triggers, which is why this control looked "not working".
    _SEAT_SWITCH_CSS = ".switch-btn"

    # Sibling of _INTERIOR_TAB_CSS in the same view-controller tab group
    # (button.interaction__ext-btn / button.interaction__int-btn). Interior
    # validation must click this when it's done, otherwise the 3D camera is
    # left stuck in interior view for every check that runs afterwards
    # (hotspots, toggles, tabs, etc. all expect the exterior view).
    _EXTERIOR_TAB_CSS = "button.interaction__ext-btn"

    def __init__(self, driver: Page, logger: AutoLogger) -> None:
        super().__init__(driver, logger)

    def open_interior(self, variant: str = "") -> bool:
        try:
            btn = self._wait.for_clickable(self._INTERIOR_TAB_CSS)
            self.js_click(btn)
            # Event-driven wait (Remaining-modules optimization, 2026-08):
            # a blind sleep(2) used to sit here regardless of how fast the
            # camera actually swung into interior view. Live measurement
            # found the real readiness signal — the seat-switch control
            # becoming visible, the same selector _click_seat_switch()
            # already waits on below — settles in ~15ms on the real site.
            # Polling for it here (same 2s ceiling as the sleep it
            # replaces, so a genuinely slow/absent case waits no longer
            # than before) lets the fast case return immediately; a
            # variant with no seat-switch control at all (nothing to poll
            # for) degrades to exactly today's fixed 2s, never more.
            try:
                self._wait.for_visibility(self._SEAT_SWITCH_CSS, timeout=2)
            except PlaywrightTimeoutError:
                pass
            self._logger.pass_("Interior opened", variant=variant, module="INTERIOR")
            return True
        except PlaywrightTimeoutError:
            self._logger.warning("Interior tab not found — may not be available for this variant", variant=variant, module="INTERIOR")
            return False

    def close_interior(self, variant: str = "") -> bool:
        """Switch the camera back to Exterior after interior validation."""
        try:
            btn = self._wait.for_clickable(self._EXTERIOR_TAB_CSS)
            self.js_click(btn)
            # Event-driven wait (Remaining-modules optimization, 2026-08):
            # real signal is the seat-switch control disappearing (the
            # interior-only control going away confirms the camera left
            # interior view) — measured ~2ms on the real site. Same 2s
            # ceiling as the removed sleep(2), so a slow/absent case is
            # never worse off than before.
            def _seat_switch_gone(driver) -> bool:
                try:
                    el = driver.query_selector(self._SEAT_SWITCH_CSS)
                    return el is None or not el.is_visible()
                except PlaywrightError:
                    return False

            try:
                self._wait.for_custom(_seat_switch_gone, timeout=2)
            except PlaywrightTimeoutError:
                pass
            self._logger.pass_("Switched back to Exterior", variant=variant, module="INTERIOR")
            return True
        except PlaywrightTimeoutError:
            self._logger.warning("Exterior tab not found — camera may remain in interior view", variant=variant, module="INTERIOR")
            return False

    def _click_seat_switch(self, variant: str = "") -> Optional[str]:
        """Click the seat-row switch once and return the label it now shows
        (i.e. the row it just switched to), or None if the control isn't present.
        """
        try:
            btn = self._wait.for_clickable(self._SEAT_SWITCH_CSS, timeout=10)
            before = (btn.inner_text() or "").strip()
            btn.click()   # must be a real click — see _SEAT_SWITCH_CSS note above

            # Event-driven wait (Remaining-modules optimization, 2026-08):
            # pause_animation() (a blind cfg.animation_wait, default 2.5s)
            # used to sit here regardless of how fast the label actually
            # flipped. Live measurement found the real signal — this same
            # label's own text changing — settles in ~12ms on the real
            # site. Polling for it (same 2.5s ceiling as the animation
            # wait it replaces, so a genuinely slow site waits no longer
            # than before) lets the fast case return immediately; the
            # fallback re-read below on timeout is unchanged.
            def _label_changed(driver):
                try:
                    el = driver.query_selector(self._SEAT_SWITCH_CSS)
                    if el is None:
                        return False
                    text = (el.inner_text() or "").strip()
                    return text if (text and text != before) else False
                except PlaywrightError:
                    return False

            try:
                self._wait.for_custom(_label_changed, timeout=self._cfg.animation_wait)
            except PlaywrightTimeoutError:
                pass

            btn = self._wait.for_clickable(self._SEAT_SWITCH_CSS, timeout=5)
            after = (btn.inner_text() or "").strip()
            if after and after != before:
                self._logger.pass_(f"Seat view switched → {after}", variant=variant, module="INTERIOR")
                return after
            self._logger.fail(
                "Seat view switch", f"label unchanged ('{before}')",
                variant=variant, module="INTERIOR",
            )
            # Must be None here, not `after` (a non-empty, therefore truthy,
            # string even when the label didn't move) -- validate() treats
            # any non-None return as a successful switch, so returning the
            # unchanged label was a false-PASS: a logged FAIL was reported
            # as a passing front_seat/rear_seat result.
            return None
        except PlaywrightTimeoutError:
            self._logger.warning("Seat switch button not found", variant=variant, module="INTERIOR")
            return None

    def validate(self, variant: str = "",
                 on_seat_switch: Optional[Callable[[str], None]] = None,
                 ) -> Dict[str, Optional[bool]]:
        """`on_seat_switch`, when given, is called with the label the seat
        view just switched TO, once after each of the two clicks below —
        never on a failed/not-found click, since there's nothing real to
        report then. This is the only anchor point between the two clicks
        that exists at all: this method performs the full front->rear->
        (camera restored) round trip internally, so a caller capturing
        only before/after the whole call would see two near-identical
        exterior-view snapshots, never the front-vs-rear difference. A
        callback exception is swallowed here (mirrors AccessoriesPage.
        validate_all()'s on_progress) so a broken observer can never break
        real seat-view validation. Default None: zero behavior change for
        every existing caller."""
        opened = self.open_interior(variant)
        if not opened:
            return {"interior_open": False, "front_seat": None, "rear_seat": None}
        # Two real clicks on the same toggle exercises both directions
        # (Front→Rear, Rear→Front) regardless of which row it starts on.
        first_label = self._click_seat_switch(variant)
        first = first_label is not None
        if on_seat_switch and first_label:
            try:
                on_seat_switch(first_label)
            except Exception:
                pass
        second_label = self._click_seat_switch(variant)
        second = second_label is not None
        if on_seat_switch and second_label:
            try:
                on_seat_switch(second_label)
            except Exception:
                pass
        # Always leave the camera back in exterior view for whatever runs next.
        exterior_restored = self.close_interior(variant)
        return {
            "interior_open": True,
            "front_seat": first,
            "rear_seat": second,
            "exterior_restored": exterior_restored,
        }
