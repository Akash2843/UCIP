"""Regression tests — Remaining-modules event-driven wait optimization
(2026-08), pages/environment_page.py.

Two pre-click settle sleeps removed — both for the same reason already
proven safe for the toggle-family and Colors modules: scrollIntoView() is
synchronous, so a settle sleep after it is pure dead time, not a wait for
any real signal:

  - _open_panel(): a 0.3s sleep between scroll and click.
  - _select_and_verify(): a 0.5s sleep (formerly _CLICK_PAUSE) between
    scroll and click.

Neither is replaced with anything — there is no async operation to poll
for at those two points. The REAL readiness signals in this module (the
'active' class flip, ~8ms measured; the loading-overlay clear, ~2s
measured, genuinely content-bound) already had their own SmartWait polls
before this change and remain byte-for-byte untouched — _ACTIVE_TIMEOUT,
_LOADING_CLEAR_TIMEOUT, and every condition function are unmodified.
"""
from __future__ import annotations

import time as real_time_module

import pages.environment_page as environment_page_module
from pages.environment_page import EnvironmentPage

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage, FakeLogger

_MAX_EXPECTED_WALL_CLOCK_S = 0.5


# ── _open_panel() ─────────────────────────────────────────────────────────
def test_open_panel_completes_without_real_sleep():
    """Tighter threshold than the module default: the removed sleep here
    was only 0.3s, a smaller signal than other tests' larger sleeps —
    comfortably above realistic fake-driver overhead (sub-millisecond)
    and comfortably below the removed 0.3s."""
    first_card_css = EnvironmentPage._CARD_CSS.format(env=EnvironmentPage._ENVIRONMENTS[0])
    driver = FakePlaywrightPage(elements={
        EnvironmentPage._PANEL_BTN_CSS: [FakePlaywrightElement()],
        first_card_css: [FakePlaywrightElement(displayed=True)],
    })
    page = EnvironmentPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page._open_panel(variant="V1")
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert elapsed < 0.1, (
        f"_open_panel() took {elapsed:.3f}s — a fixed sleep appears to "
        f"have regressed back in"
    )


# ── _select_and_verify() ─────────────────────────────────────────────────
def test_select_and_verify_completes_without_real_sleep_when_active_class_appears():
    card = FakePlaywrightElement(displayed=True, attrs={"class": "card"})
    css = EnvironmentPage._CARD_CSS.format(env="day")

    def _click_activates(script, arg=None):
        if "el.click()" in script:
            card.attrs["class"] = "card active"
        return None

    driver = FakePlaywrightPage(elements={css: [card]}, script_router=_click_activates)
    page = EnvironmentPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page._select_and_verify("day", variant="V1")
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert elapsed < _MAX_EXPECTED_WALL_CLOCK_S, (
        f"_select_and_verify() took {elapsed:.2f}s — a fixed sleep appears "
        f"to have regressed back in"
    )


# ── Scope discipline ──────────────────────────────────────────────────────
def test_environment_page_still_imports_time_for_retry_sleeps():
    """The retry-loop backoff sleeps (attempt failure recovery) and the
    genuinely content-bound _LOADING_CLEAR_TIMEOUT poll are out of scope
    for this optimization — only the two pre-click settle sleeps were
    removed."""
    assert hasattr(environment_page_module, "time"), (
        "pages/environment_page.py must keep its time import — retry-loop "
        "backoff sleeps are untouched"
    )


def test_click_pause_constant_no_longer_defined():
    """_CLICK_PAUSE is now genuinely dead (its one call site is gone) —
    confirms it was removed rather than merely orphaned."""
    assert not hasattr(environment_page_module, "_CLICK_PAUSE")
