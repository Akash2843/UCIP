from typing import Callable, Dict, List, Optional, Union

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError


_STATE_CONFIRM_TIMEOUT = 4  # seconds — extra poll window (on top of the normal
                            # animation_wait settle) for the tooltip/class to
                            # reflect the post-click state. Covers slower door /
                            # wheel / ORVM animations and 3D re-renders that a
                            # fixed sleep can finish reading before completion.


class ToggleMixin:
    """
    Reusable ON/OFF toggle validation logic shared across Doors, Lights,
    Wheels, ORVM, Windows, and Hotspot page objects.

    Host class must already extend BasePage (provides self._driver, self._wait,
    self._logger, self._cfg, self.js, self.js_scroll_to, self.js_click,
    self._screenshot).
    """

    @staticmethod
    def _toggle_state_condition(selector: str, hotspot_mode: bool, want_active: bool, expected_tooltip: str):
        """
        SmartWait.for_custom() condition that re-locates the button on every
        poll and returns its (tooltip, classes) once they reflect the
        expected post-click state, so the caller can evaluate pass/fail
        directly off the same read instead of re-querying the DOM afterward
        — a second, later read can land on a different render frame if the
        animation is still settling and falsely report the previous state.
        Safe against the element vanishing or detaching mid-poll (React
        re-renders).
        """
        def _condition(driver):
            try:
                el = driver.query_selector(selector)
                if el is None:
                    return False
                classes = el.get_attribute("class") or ""
                is_active = "active" in classes
                if is_active != want_active:
                    return False
                if hotspot_mode:
                    return (None, classes)
                tooltip = el.get_attribute("tooltip-target") or ""
                if tooltip != expected_tooltip:
                    return False
                return (tooltip, classes)
            except PlaywrightError:
                return False
        return _condition

    def _resolve_selector(
        self,
        selectors: Union[str, List[str]],
        module_name: str,
        variant: str,
    ):
        """
        Try each CSS selector in order; return (matched_selector, element) or
        (None, None) if none matched within the configured timeout.
        """
        candidates = [selectors] if isinstance(selectors, str) else selectors
        for css in candidates:
            el = self.wait_for(css, timeout=5)
            if el is not None:
                self._logger.info(
                    f"{module_name} button found with selector: {css}",
                    variant=variant, module=module_name,
                )
                return css, el
        return None, None

    def validate_toggle(
        self,
        module_name: str,
        selector: Union[str, List[str]],
        off_tooltip: str,
        on_tooltip: str,
        variant: str = "",
        hotspot_mode: bool = False,
        on_active: Optional[Callable[[], None]] = None,
    ) -> Dict[str, bool]:
        """
        Click the toggle button twice (ON then OFF) and verify tooltip/class state.
        selector may be a single CSS string or a list of fallback candidates.

        `on_active`, when given, is called once, synchronously, immediately
        after the ON state is confirmed below — never on a failed/not-found
        ON, since there's nothing real to observe then. This is the only
        anchor point that exists between the two clicks: this method
        performs the full ON->OFF round trip internally, so a caller
        capturing only before/after the whole call would see two
        near-identical resting-state snapshots, never the genuinely
        different open state. A callback exception is swallowed here
        (mirrors InteriorPage.validate()'s own on_seat_switch guard) so a
        broken observer can never break real toggle validation. Default
        None: zero behavior change for every existing caller.

        Returns {"on": bool, "off": bool}.
        """
        results = {"on": False, "off": False}
        self._logger.info(f"Starting {module_name} toggle validation", variant=variant, module=module_name)

        matched_css, btn = self._resolve_selector(selector, module_name, variant)
        if matched_css is None:
            tried = [selector] if isinstance(selector, str) else selector
            self._logger.fail(
                f"{module_name} button not found",
                f"tried: {tried}",
                variant=variant, module=module_name,
            )
            return results

        selector = matched_css

        # ── TURN ON ──────────────────────────────────────────────
        try:
            btn = self.find(selector)
            if btn is None:
                raise LookupError(f"{module_name} button vanished before it could be clicked")
            self.js_scroll_to(btn)
            self.js_click(btn)

            # Event-driven wait (Phase 1 toggle-family optimization,
            # 2026-08): the fixed scroll-settle/animation-wait sleeps that
            # used to sit here were pure dead time on every real site
            # measured — scrollIntoView() on this button (always inside the
            # persistent, already-in-viewport bottom toolbar) is a no-op,
            # and the ON/OFF class+tooltip state was measured flipping in
            # single-digit-to-double-digit milliseconds, several orders of
            # magnitude under the 3.3s these two sleeps used to burn
            # unconditionally before the poll below even got to look. The
            # poll itself, its condition, and its _STATE_CONFIRM_TIMEOUT
            # ceiling are unchanged — a genuinely slow site still gets the
            # exact same 4s of patience to settle; only the guaranteed dead
            # time in front of it is gone. Evaluate pass/fail directly off
            # the same poll read — re-querying the DOM separately after the
            # poll succeeds risks landing on a later frame where a
            # still-settling animation has reverted, which is what produced
            # false "Close Orvm" mismatches despite the animation playing.
            try:
                tooltip, classes = self._wait.for_custom(
                    self._toggle_state_condition(selector, hotspot_mode, True, on_tooltip),
                    timeout=_STATE_CONFIRM_TIMEOUT,
                )
            except PlaywrightTimeoutError:
                btn = self.find(selector)
                if btn is None:
                    raise LookupError(f"{module_name} button vanished after the ON click")
                tooltip = btn.get_attribute("tooltip-target") or ""
                classes = btn.get_attribute("class") or ""

            if hotspot_mode:
                pass_on = "active" in classes
            else:
                pass_on = (tooltip == on_tooltip) and ("active" in classes)

            results["on"] = pass_on
            if pass_on:
                self._logger.pass_(f"{module_name} ON", variant=variant, module=module_name)
                if on_active is not None:
                    try:
                        on_active()
                    except Exception:
                        pass
            else:
                self._logger.fail(
                    f"{module_name} ON",
                    f"expected tooltip='{on_tooltip}' class~='active' | got tooltip='{tooltip}' class='{classes}'",
                    variant=variant, module=module_name,
                )
        except Exception as exc:
            self._logger.error(f"{module_name} ON error: {exc}", variant=variant, module=module_name)

        # ── TURN OFF ─────────────────────────────────────────────
        try:
            btn = self.find(selector)
            if btn is None:
                raise LookupError(f"{module_name} button vanished before it could be clicked")
            self.js_scroll_to(btn)
            self.js_click(btn)

            # Same reasoning as the ON branch above (Phase 1 toggle-family
            # optimization, 2026-08) — the poll below still gets the full
            # _STATE_CONFIRM_TIMEOUT to reach the OFF state; only the fixed
            # dead-time sleeps that used to precede it are gone. Evaluate
            # off the same poll read rather than re-querying after.
            try:
                tooltip, classes = self._wait.for_custom(
                    self._toggle_state_condition(selector, hotspot_mode, False, off_tooltip),
                    timeout=_STATE_CONFIRM_TIMEOUT,
                )
            except PlaywrightTimeoutError:
                btn = self.find(selector)
                if btn is None:
                    raise LookupError(f"{module_name} button vanished after the OFF click")
                tooltip = btn.get_attribute("tooltip-target") or ""
                classes = btn.get_attribute("class") or ""

            if hotspot_mode:
                pass_off = "active" not in classes
            else:
                pass_off = (tooltip == off_tooltip) and ("active" not in classes)

            results["off"] = pass_off
            if pass_off:
                self._logger.pass_(f"{module_name} OFF", variant=variant, module=module_name)
            else:
                self._logger.fail(
                    f"{module_name} OFF",
                    f"expected tooltip='{off_tooltip}' class not 'active' | got tooltip='{tooltip}' class='{classes}'",
                    variant=variant, module=module_name,
                )
        except Exception as exc:
            self._logger.error(f"{module_name} OFF error: {exc}", variant=variant, module=module_name)

        return results
