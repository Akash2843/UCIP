import time
from typing import Any, Callable, Optional

from playwright.sync_api import ElementHandle, Page, TimeoutError as PlaywrightTimeoutError


class SmartWait:
    """Centralised, reusable wait utilities built on Playwright's native waiting."""

    def __init__(
        self, driver: Page, timeout: int = 30,
        should_stop: Optional[Callable[[], bool]] = None,
    ) -> None:
        self._driver = driver
        self._timeout = timeout
        # Stop-button fix (2026-08): optional, caller-supplied — the same
        # stop_event check runner/execution_engine.py's ExecutionEngine
        # already exposes as context["should_stop"]. Every method in this
        # class that polls with its own `while time.time() < deadline: ...;
        # time.sleep(...)` loop was previously deaf to a Stop click for its
        # entire timeout window (commonly 10-60s, several stacked per
        # module via for_full_stable_state()) — this closes that gap
        # without changing behavior for the many callers (every existing
        # page object, via pages/base_page.py's shared constructor) that
        # never pass it: None is the exact prior default, checked nowhere.
        self._should_stop = should_stop

    def _stopped(self) -> bool:
        return bool(self._should_stop and self._should_stop())

    # ------------------------------------------------------------------
    # Presence / Visibility / Clickability
    # ------------------------------------------------------------------
    def for_presence(self, selector: str, timeout: Optional[int] = None) -> ElementHandle:
        t = (timeout if timeout is not None else self._timeout) * 1000
        return self._driver.wait_for_selector(selector, state="attached", timeout=t)

    def for_visibility(self, selector: str, timeout: Optional[int] = None) -> ElementHandle:
        t = (timeout if timeout is not None else self._timeout) * 1000
        return self._driver.wait_for_selector(selector, state="visible", timeout=t)

    def for_clickable(self, selector: str, timeout: Optional[int] = None) -> ElementHandle:
        # Playwright performs its own actionability checks (visible, stable,
        # enabled, receives events) at the moment of .click() rather than as
        # a separate wait condition; "visible" is the closest explicit
        # pre-check available, matching this method's original intent.
        t = (timeout if timeout is not None else self._timeout) * 1000
        return self._driver.wait_for_selector(selector, state="visible", timeout=t)

    def for_text_in_element(self, selector: str, text: str) -> bool:
        deadline = time.time() + self._timeout
        while time.time() < deadline and not self._stopped():
            el = self._driver.query_selector(selector)
            if el is not None:
                content = el.text_content() or ""
                if text in content:
                    return True
            time.sleep(0.2)
        raise PlaywrightTimeoutError(
            f"Timed out waiting for text {text!r} in element {selector!r}"
        )

    def for_attribute(self, selector: str, attribute: str, value: str) -> bool:
        deadline = time.time() + self._timeout
        while time.time() < deadline and not self._stopped():
            el = self._driver.query_selector(selector)
            if el is not None:
                attr_val = el.get_attribute(attribute) or ""
                if value in attr_val:
                    return True
            time.sleep(0.2)
        raise PlaywrightTimeoutError(
            f"Timed out waiting for attribute {attribute!r} of {selector!r} to contain {value!r}"
        )

    def for_class(self, selector: str, css_class: str) -> bool:
        return self.for_attribute(selector, "class", css_class)

    def for_page_ready(self, timeout: Optional[int] = None) -> bool:
        t = (timeout or self._timeout) * 1000
        self._driver.wait_for_load_state("load", timeout=t)
        return True

    def for_element_count(
        self, selector: str, min_count: int, timeout: Optional[int] = None
    ) -> bool:
        # Additive (Multiple-Click/Execution-Flow investigation, 2026-08):
        # every other polling wait here (for_custom, for_visibility,
        # for_clickable, ...) accepts a per-call timeout override; this one
        # didn't, so every caller was stuck with the shared default (30s) —
        # live-reproduced as a genuine, unconditional 30s stall when a
        # caller's condition was never met. timeout=None preserves the
        # exact previous behavior (self._timeout) for every existing
        # caller; only a caller that explicitly opts in gets a different
        # ceiling.
        t = timeout if timeout is not None else self._timeout
        deadline = time.time() + t
        while time.time() < deadline and not self._stopped():
            if len(self._driver.query_selector_all(selector)) >= min_count:
                return True
            time.sleep(0.2)
        raise PlaywrightTimeoutError(
            f"Timed out waiting for at least {min_count} elements matching {selector!r}"
        )

    def for_stable_count(
        self,
        selector: str,
        poll_interval: float = 0.5,
        stable_checks: int = 2,
        timeout: Optional[int] = None,
    ) -> int:
        """
        Wait until the number of elements matching `selector` stops changing
        across `stable_checks` consecutive polls. Useful for React lists that
        mount items incrementally (e.g. variant cards), where a single
        element-count check can fire before every item has rendered.
        Never raises — returns the stable count, or the last observed count
        if the timeout elapses before the count settles.
        """
        t = timeout if timeout is not None else self._timeout
        deadline = time.time() + t
        last_count = -1
        stable_hits = 0
        while time.time() < deadline and not self._stopped():
            count = len(self._driver.query_selector_all(selector))
            if count == last_count and count > 0:
                stable_hits += 1
                if stable_hits >= stable_checks:
                    return count
            else:
                stable_hits = 0
            last_count = count
            time.sleep(poll_interval)
        return max(last_count, 0)

    def for_url_contains(self, fragment: str) -> bool:
        deadline = time.time() + self._timeout
        while time.time() < deadline and not self._stopped():
            if fragment in self._driver.url:
                return True
            time.sleep(0.2)
        raise PlaywrightTimeoutError(f"Timed out waiting for URL to contain {fragment!r}")

    def for_custom(self, condition: Callable, timeout: Optional[int] = None) -> Any:
        t = timeout if timeout is not None else self._timeout
        deadline = time.time() + t
        while time.time() < deadline and not self._stopped():
            result = condition(self._driver)
            if result:
                return result
            time.sleep(0.2)
        raise PlaywrightTimeoutError("Timed out waiting for custom condition")

    # ------------------------------------------------------------------
    # Composed "settle" waits — for the discovery engine's initial
    # "understand before executing" phase, and reusable anywhere a React +
    # WebGL page needs more than a fixed sleep to prove it's actually done
    # moving. These never raise: a signal that can't be read (no canvas,
    # JS error) counts as "nothing left to wait for" rather than blocking.
    # ------------------------------------------------------------------
    def for_react_settle(
        self,
        root_selector: str = "body",
        timeout: Optional[int] = None,
        poll_interval: float = 0.3,
        stable_checks: int = 3,
    ) -> int:
        """
        Wait until the DOM node count under root_selector stops changing
        across stable_checks consecutive polls — a React tree settled after
        mount/route-change/re-render, without assuming any specific
        component shape. Returns the stable count, or the last observed
        count if the timeout elapses first.
        """
        t = timeout if timeout is not None else self._timeout
        deadline = time.time() + t
        last_count = -1
        stable_hits = 0
        script = (
            "(sel) => { const r = document.querySelector(sel);"
            "return r ? r.getElementsByTagName('*').length : 0; }"
        )
        while time.time() < deadline and not self._stopped():
            try:
                count = self._driver.evaluate(script, root_selector)
            except Exception:
                count = last_count
            if not isinstance(count, int):
                # A mid-navigation page can return anything — treat an
                # unreadable poll as "no new information", never crash.
                count = last_count
            if count == last_count and count > 0:
                stable_hits += 1
                if stable_hits >= stable_checks:
                    return count
            else:
                stable_hits = 0
            last_count = count
            time.sleep(poll_interval)
        return max(last_count, 0)

    def for_canvas_stable(
        self,
        timeout: Optional[int] = None,
        poll_interval: float = 0.3,
        stable_checks: int = 2,
    ) -> bool:
        """
        Wait until every <canvas> on the page (the WebGL/3D viewport) stops
        changing frame-to-frame, using toDataURL() length as a cheap
        visual-diff signal. Returns True once stable; returns False (not an
        error) if there's no canvas on this page or it never stabilises —
        callers should treat both as "nothing more to wait for" here.
        """
        t = timeout if timeout is not None else self._timeout
        deadline = time.time() + t
        last_sig = None
        stable_hits = 0
        script = (
            "() => Array.from(document.querySelectorAll('canvas')).map(c => {"
            "  try { return c.toDataURL('image/jpeg', 0.2).length; }"
            "  catch (e) { return -1; }"
            "});"
        )
        while time.time() < deadline and not self._stopped():
            try:
                sig = self._driver.evaluate(script)
            except Exception:
                return False
            if not sig:
                return False  # no canvas on this page — nothing to wait for
            if sig == last_sig:
                stable_hits += 1
                if stable_hits >= stable_checks:
                    return True
            else:
                stable_hits = 0
            last_sig = sig
            time.sleep(poll_interval)
        return False

    def for_network_idle(
        self,
        timeout: Optional[int] = None,
        poll_interval: float = 0.4,
        stable_checks: int = 2,
    ) -> bool:
        """
        Wait until the page's resource-timing entry count stops growing
        across consecutive polls — models/textures/XHRs finished loading.
        Framework-agnostic (Performance API). Returns True once idle;
        False (never an error) if the count keeps growing until timeout or
        the Performance API is unreadable — callers treat both as "nothing
        more to learn from this signal".
        """
        t = timeout if timeout is not None else self._timeout
        deadline = time.time() + t
        script = "() => performance.getEntriesByType('resource').length"
        last = -1
        stable_hits = 0
        while time.time() < deadline and not self._stopped():
            try:
                count = self._driver.evaluate(script)
            except Exception:
                return False
            if not isinstance(count, int):
                return False
            if count == last:
                stable_hits += 1
                if stable_hits >= stable_checks:
                    return True
            else:
                stable_hits = 0
            last = count
            time.sleep(poll_interval)
        return False

    def for_full_stable_state(self, timeout: Optional[int] = None) -> bool:
        """
        Composed "the configurator has actually finished settling" wait:
        document ready -> network idle (models/textures fetched) -> DOM
        node count settled (framework finished mounting) -> WebGL canvas
        frames settled (3D scene finished its first render). This adds
        intelligence on top of the existing animation_wait floor — it
        never replaces or shortens it, callers still apply animation_wait
        after their own interactions.
        """
        t = timeout if timeout is not None else self._timeout
        try:
            self.for_page_ready(t)
        except PlaywrightTimeoutError:
            pass
        self.for_network_idle(timeout=min(t, 10))
        self.for_react_settle(timeout=min(t, 20))
        self.for_canvas_stable(timeout=min(t, 15))
        return True

    # ------------------------------------------------------------------
    # Convenience statics
    # ------------------------------------------------------------------
    @staticmethod
    def pause(seconds: float) -> None:
        time.sleep(seconds)
