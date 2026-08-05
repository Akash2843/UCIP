"""Regression tests — Multiple-Click/Execution-Flow investigation (2026-08),
pages/variant_page.py::confirm_selection().

Investigation finding (report "Issue 1"): confirm_selection() carried a
blind post-click sleep(2). Live diagnostic against the real production site
(clicking the real Confirm Variant button and polling its presence every
100ms) showed the button is removed from the DOM within the very first poll
tick after the click (<100ms) — the site re-renders synchronously once the
highlighted variant becomes the active one. Replaced with a for_custom()
poll for that same disappearance, capped at the same 2s ceiling the removed
sleep(2) always cost.
"""
from __future__ import annotations

import time as real_time_module

from pages.variant_page import VariantPage

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage, FakeLogger

_XPATH_KEY = f"xpath={VariantPage._CONFIRM_XPATH}"


def test_confirm_selection_completes_without_real_sleep_when_button_disappears():
    driver = FakePlaywrightPage(elements={_XPATH_KEY: [FakePlaywrightElement()]})

    def _click_confirms(script, arg=None):
        if "el.click()" in script:
            driver.elements[_XPATH_KEY] = []
        return None

    driver.script_router = _click_confirms
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.confirm_selection(variant="Zeta PRO")
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert elapsed < 0.5, (
        f"confirm_selection() took {elapsed:.2f}s — a fixed sleep appears "
        f"to have regressed back in (removed sleep was 2.0s)"
    )
    assert any("Variant confirmed" in m for m in page._logger.messages("PASS"))


def test_confirm_selection_degrades_to_the_same_2s_ceiling_when_button_never_disappears():
    """A button that (for whatever reason) never disappears must still
    return True, capped at the SAME 2s the removed sleep(2) always cost —
    never longer, never a hard failure."""
    driver = FakePlaywrightPage(elements={_XPATH_KEY: [FakePlaywrightElement()]})
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.confirm_selection(variant="Zeta PRO")
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert 1.9 <= elapsed <= 2.5, (
        f"confirm_selection() took {elapsed:.2f}s with the button never "
        f"disappearing — expected to cap at the same ~2s ceiling as before"
    )


def test_confirm_selection_already_active_path_is_untouched():
    """No Confirm button at all (variant already active) must stay
    instant — this branch never touched time.sleep(2) even before this
    change and must not gain one now."""
    driver = FakePlaywrightPage(elements={})
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.confirm_selection(variant="Zeta PRO")
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert elapsed < 0.5
    assert any(
        "already active" in m for m in page._logger.messages("PASS")
    )


def test_confirm_selection_clicks_exactly_once():
    driver = FakePlaywrightPage(elements={_XPATH_KEY: [FakePlaywrightElement()]})

    def _click_confirms(script, arg=None):
        if "el.click()" in script:
            driver.elements[_XPATH_KEY] = []
        return None

    driver.script_router = _click_confirms
    page = VariantPage(driver, FakeLogger())

    page.confirm_selection(variant="Zeta PRO")

    click_calls = [c for c in driver.script_calls if "el.click()" in c[0]]
    assert len(click_calls) == 1
