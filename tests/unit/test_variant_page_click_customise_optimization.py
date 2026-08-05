"""Regression tests — Multiple-Click/Execution-Flow investigation (2026-08),
pages/variant_page.py::click_customise().

Investigation finding (report "Issue 1"): click_customise() carried a blind
post-click sleep(2). Live diagnostic against the real production site
(clicking the real Customise tab and polling every 100ms) showed the
Explore-view's own variant expand button (_EXPAND_BTN) is already gone
from the DOM by the very first poll tick — the site swaps views
synchronously. Replaced with a for_custom() poll for that disappearance,
capped at the same 2s ceiling the removed sleep(2) always cost.
"""
from __future__ import annotations

import time as real_time_module

from pages.variant_page import VariantPage

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage, FakeLogger

_XPATH_KEY = f"xpath={VariantPage._CUSTOMISE_XPATH}"


def test_click_customise_completes_without_real_sleep_when_explore_view_gone():
    driver = FakePlaywrightPage(elements={
        _XPATH_KEY: [FakePlaywrightElement()],
        VariantPage._EXPAND_BTN: [FakePlaywrightElement()],
    })

    def _click_swaps_view(script, arg=None):
        if "el.click()" in script:
            driver.elements[VariantPage._EXPAND_BTN] = []
        return None

    driver.script_router = _click_swaps_view
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.click_customise(variant="Zeta PRO")
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert elapsed < 0.5, (
        f"click_customise() took {elapsed:.2f}s — a fixed sleep appears "
        f"to have regressed back in (removed sleep was 2.0s)"
    )
    assert any("Customise opened" in m for m in page._logger.messages("PASS"))


def test_click_customise_degrades_to_the_same_2s_ceiling_when_explore_view_never_disappears():
    """A variant where the expand button (for whatever reason) never
    disappears must still return True, capped at the SAME 2s the removed
    sleep(2) always cost — never longer, never a hard failure."""
    driver = FakePlaywrightPage(elements={
        _XPATH_KEY: [FakePlaywrightElement()],
        VariantPage._EXPAND_BTN: [FakePlaywrightElement()],
    })
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.click_customise(variant="Zeta PRO")
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert 1.9 <= elapsed <= 2.5, (
        f"click_customise() took {elapsed:.2f}s with the expand button "
        f"never disappearing — expected to cap at the same ~2s ceiling"
    )


def test_click_customise_button_not_found_path_is_untouched():
    driver = FakePlaywrightPage(elements={})
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.click_customise(variant="Zeta PRO")
    elapsed = real_time_module.perf_counter() - t0

    assert result is False
    assert elapsed < 0.5
    assert any("not found" in m for m in page._logger.messages("FAIL"))


def test_click_customise_clicks_exactly_once():
    driver = FakePlaywrightPage(elements={
        _XPATH_KEY: [FakePlaywrightElement()],
        VariantPage._EXPAND_BTN: [FakePlaywrightElement()],
    })

    def _click_swaps_view(script, arg=None):
        if "el.click()" in script:
            driver.elements[VariantPage._EXPAND_BTN] = []
        return None

    driver.script_router = _click_swaps_view
    page = VariantPage(driver, FakeLogger())

    page.click_customise(variant="Zeta PRO")

    click_calls = [c for c in driver.script_calls if "el.click()" in c[0]]
    assert len(click_calls) == 1
