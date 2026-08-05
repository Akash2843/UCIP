import time
from typing import Callable, Optional

from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError

from pages.base_page import BasePage
from utils.logger import AutoLogger


class LaunchPage(BasePage):
    """Handles site launch, page load verification, and initial state checks.

    Phase 2: readiness detection is generic-first and manufacturer-free.
    Adapters may supply optional `ready_hints` (CSS selectors) that are
    probed briefly to SHORTEN readiness on a matching site — a hint that
    isn't found within the short budget costs seconds, never the tens of
    seconds the old hardcoded fast path charged every unfamiliar site.
    """

    _CONFIGURATOR_BODY = "body"

    # Short combined probe budget for all adapter ready-hints together.
    _HINT_BUDGET_S = 5.0
    _HINT_POLL_S = 0.25
    _HINT_SETTLE_S = 3.0   # post-ready settle the fast path always had

    def __init__(self, driver: Page, logger: AutoLogger) -> None:
        super().__init__(driver, logger)

    def open(
        self, url: str, ready_hints: Optional[list] = None,
        should_stop: Optional[Callable[[], bool]] = None,
    ) -> bool:
        """Navigate to URL and verify the configurator is fully loaded.

        Still returns True (proceed to discovery) even when readiness
        could not be fully confirmed — see _wait_for_configurator's
        docstring — the platform never aborts a run just because one
        heuristic (the preloader-video pattern) didn't clear in time.
        Only the log verdict changes: an unconfirmed preloader is reported
        as a WARNING, never as a confident PASS (False Pass Prevention —
        confidence insufficient to claim "ready" must not read as if it
        were).

        `should_stop` (Stop-button fix, 2026-08), when given, lets the up
        to ~45s stable-state wait and up to 60s preloader-video wait below
        — the single largest fixed-timeout waits in the whole run, hit
        once per session right at the very start, before any module/phase
        boundary is ever reached — return early instead of running their
        full budget regardless of a Stop click. None (every pre-existing
        caller) preserves exact prior behavior."""
        self._logger.info(f"Navigating to {url}", module="LAUNCH")
        try:
            self._driver.goto(url)
            self.wait_page_ready(60)
            confirmed_ready = self._wait_for_configurator(
                ready_hints, should_stop=should_stop)
            if confirmed_ready:
                self._logger.pass_("Website loaded and configurator ready", module="LAUNCH")
            else:
                self._logger.warning(
                    "Website loaded but readiness could not be fully "
                    "confirmed (preloader still present after the wait "
                    "budget) — proceeding with discovery anyway; treat "
                    "this run's findings with reduced confidence",
                    module="LAUNCH",
                )
            return True
        except PlaywrightTimeoutError:
            self._logger.fail("Website load timeout", module="LAUNCH")
            self._screenshot.capture("launch_timeout", module="LAUNCH")
            return False
        except Exception as exc:
            self._logger.error(f"Launch failed: {exc}", module="LAUNCH")
            return False

    # Ceiling for a genuine loading-screen preloader video (CDN 3D assets
    # can legitimately take a while) — generous but never infinite; the
    # platform proceeds anyway past this point per the never-abort policy.
    _PRELOADER_TIMEOUT_S = 60.0

    def _wait_for_configurator(
        self, ready_hints: Optional[list] = None,
        should_stop: Optional[Callable[[], bool]] = None,
    ) -> bool:
        """Wait until the configurator is actually ready to interact with.

        1. Adapter ready-hints (optional, short budget): if any registered
           adapter declared a readiness selector and one becomes visible
           within a few seconds, the site matches a known convention and is
           ready — the fast path, without the universal layer knowing any
           selector itself.
        2. Generic stable-state signal: page ready, DOM node count stable,
           WebGL canvas frames stable — works on any technology and is the
           path every unfamiliar configurator takes immediately.
        3. Preloader video (universal muted+looping decorative-clip
           convention): a real canvas/DOM can already look "stable" while
           the site's own loading video is still covering it — wait for
           that to clear too before declaring the page ready.

        Returns whether readiness was actually confirmed — False when the
        preloader was still present when its wait budget ran out. This
        never gates whether discovery proceeds (open() always returns True
        regardless — never abort a run over one unresolved heuristic on an
        unfamiliar site); it only tells the caller whether it's honest to
        report a confirmed-ready PASS or an unconfirmed-readiness WARNING.
        """
        hints = [h for h in (ready_hints or []) if h]
        if hints and self._probe_ready_hints(hints):
            time.sleep(self._HINT_SETTLE_S)
        else:
            # self._wait is BasePage's own SmartWait, constructed without a
            # should_stop (BasePage.__init__ is shared by every page object,
            # MSIL included, and never takes one) — set it just for this
            # call rather than widening that shared constructor's contract.
            self._wait._should_stop = should_stop
            self._wait.for_full_stable_state(timeout=45)

        from discovery import overlay_guard
        preloader_cleared = overlay_guard.wait_for_preloader_clear(
            self._driver, timeout=self._PRELOADER_TIMEOUT_S, logger=self._logger,
            should_stop=should_stop)

        # A first-visit welcome/onboarding tour is a distinct pattern from
        # the preloader video above: it renders once stable-state is
        # already reached (not a loading gate) and nothing else in the
        # pipeline ever sweeps for it — every reactive clear_blockers()
        # call elsewhere only fires from inside a later step that's
        # already trying to interact with something specific. Left alone,
        # this stays open for the rest of the run, silently running every
        # later step "behind" it. Escape first (works regardless of the
        # tour panel's size, unlike clear_blockers()'s viewport-coverage
        # heuristic below, which only catches a full-screen layer).
        overlay_guard.press_escape(self._driver)
        overlay_guard.clear_blockers(self._driver, self._logger)
        return preloader_cleared

    def _probe_ready_hints(self, hints: list) -> bool:
        combined = ", ".join(hints)
        deadline = time.monotonic() + self._HINT_BUDGET_S
        while time.monotonic() < deadline:
            try:
                for el in self.find_all(combined):
                    if el.is_visible() and el.is_enabled():
                        self._logger.info(
                            "Adapter ready-hint matched — configurator ready",
                            module="LAUNCH",
                        )
                        return True
            except Exception:
                pass
            time.sleep(self._HINT_POLL_S)
        self._logger.info(
            "No adapter ready-hint matched within budget — using generic "
            "stable-state detection",
            module="LAUNCH",
        )
        return False

    def is_ready(self) -> bool:
        """Generic readiness check: document complete (legacy helper)."""
        try:
            return bool(self.js("() => document.readyState === 'complete'"))
        except Exception:
            return False

    def get_page_title(self) -> str:
        return self.get_title()

    def get_current_url(self) -> str:
        return self.get_url()

    def check_js_errors_on_load(self) -> list:
        errors = self.get_js_errors()
        if errors:
            self._logger.warning(f"JS errors on page load: {len(errors)} errors", module="LAUNCH")
        return errors
