"""Regression tests — "Is Closing the Variant Panel Actually Required?"
investigation (2026-08), pages/variant_page.py::close_panel()'s best-effort
behavior.

Supersedes this file's earlier escape-retry-fallback tests: that fallback
(try Escape, then poll a second full ceiling) was proven live to never
help — real Playwright clicks, Escape, click-outside, and re-collapsing
the accordion header were all confirmed unable to dismiss the site's
forced-expanded accordion state. A follow-up investigation then proved
the leftover panel never interferes with any subsequent module (Colors,
Environment, Doors, Interior all ran correctly with it left open), and
that no production caller has ever read close_panel()'s return value.

close_panel() therefore makes exactly one real close attempt (the
expand-button re-click, unchanged) and always returns True — a timeout
is reported at INFO level and accepted, never retried, never treated as
a failure.
"""
from __future__ import annotations

import time as real_time_module

from pages.variant_page import VariantPage

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage, FakeLogger

_XPATH_KEY = f"xpath={VariantPage._CHANGE_BTN_XPATH}"


def test_close_panel_fast_path_unchanged_when_the_click_closes_it():
    """The common case (expand-button click closes it) must be completely
    unaffected by the best-effort change: same True, same speed, no INFO
    log about a leftover state (there isn't one)."""
    driver = FakePlaywrightPage(elements={
        _XPATH_KEY: [FakePlaywrightElement()],
        VariantPage._VARIANT_CARD: [FakePlaywrightElement(text="LXI")],
        VariantPage._EXPAND_BTN: [FakePlaywrightElement()],
    })

    def _click_closes(script, arg=None):
        if "el.click()" in script:
            driver.elements[_XPATH_KEY] = []
            driver.elements[VariantPage._VARIANT_CARD] = []
        return None

    driver.script_router = _click_closes
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.close_panel(variant="LXI")
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert elapsed < 0.5
    assert page._logger.messages("INFO") == []


def test_close_panel_is_best_effort_never_retries_and_returns_true(monkeypatch):
    """The confirmed non-dismissible sub-state: the expand-button click has
    no effect. close_panel() must NOT retry with a second strategy/poll
    (proven pointless — no extra time spent) and must still return True,
    logging the leftover state at INFO rather than WARNING."""
    monkeypatch.setattr(VariantPage, "_CLOSE_CONFIRM_TIMEOUT", 0.2)

    escape_calls = []
    monkeypatch.setattr(
        "discovery.overlay_guard.press_escape",
        lambda driver: escape_calls.append(driver),
    )

    driver = FakePlaywrightPage(elements={
        _XPATH_KEY: [],
        VariantPage._VARIANT_CARD: [FakePlaywrightElement(text="LXI")],
        VariantPage._EXPAND_BTN: [FakePlaywrightElement()],
    })
    # script_router deliberately does nothing on "el.click()" -- the
    # documented no-op in the confirmed-stuck sub-state.
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.close_panel(variant="LXI")
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert page._logger.messages("WARNING") == []
    assert any("remained open" in m for m in page._logger.messages("INFO"))
    # Exactly ONE _CLOSE_CONFIRM_TIMEOUT ceiling (not two) -- no retry poll.
    assert elapsed < 0.5, (
        f"close_panel() took {elapsed:.2f}s -- expected a single ~0.2s "
        f"ceiling, not a retried second wait"
    )
    # A real button was found (_EXPAND_BTN present), so the primary click
    # branch runs, not the "no button found" escape branch -- Escape must
    # never be attempted at all in this scenario.
    assert escape_calls == []


def test_close_panel_never_returns_false():
    """Best-effort means best-effort: there is no longer any code path
    that reports failure to the caller."""
    driver = FakePlaywrightPage(elements={
        _XPATH_KEY: [],
        VariantPage._VARIANT_CARD: [FakePlaywrightElement(text="LXI")],
        VariantPage._EXPAND_BTN: [],  # no button found -> escape branch, also a no-op here
    })
    page = VariantPage(driver, FakeLogger())

    assert page.close_panel(variant="LXI") is True


def test_close_panel_still_a_noop_when_nothing_is_open():
    """Scope discipline: the untouched idempotency short-circuit is
    unaffected by the best-effort change."""
    driver = FakePlaywrightPage(elements={})
    page = VariantPage(driver, FakeLogger())

    assert page.close_panel() is True
    assert driver.script_calls == []
