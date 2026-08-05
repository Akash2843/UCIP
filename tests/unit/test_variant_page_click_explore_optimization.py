"""Regression tests — Multiple-Click/Execution-Flow investigation (2026-08),
pages/variant_page.py::click_explore().

Investigation finding (report "Issue 1"): click_explore() carried a blind
post-click sleep(2). Live diagnostic against the real production site
(switching from Customise back to Explore, polling every 150ms) showed
this is the mirror image of click_customise()'s own fix: self._EXPAND_BTN
(absent while in Customise) reappears, already visible, by the very first
poll tick after the click. Replaced with a for_custom() poll for that
reappearance, capped at the same 2s ceiling the removed sleep(2) always
cost.
"""
from __future__ import annotations

import time as real_time_module

from pages.variant_page import VariantPage

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage, FakeLogger

_XPATH_KEY = "xpath=//span[normalize-space()='Explore']"


def test_click_explore_completes_without_real_sleep_when_explore_view_back():
    driver = FakePlaywrightPage(elements={_XPATH_KEY: [FakePlaywrightElement()]})

    def _click_restores_view(script, arg=None):
        if "el.click()" in script:
            driver.elements[VariantPage._EXPAND_BTN] = [FakePlaywrightElement()]
        return None

    driver.script_router = _click_restores_view
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.click_explore(variant="Zeta PRO")
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert elapsed < 0.5, (
        f"click_explore() took {elapsed:.2f}s — a fixed sleep appears to "
        f"have regressed back in (removed sleep was 2.0s)"
    )
    assert any("Explore tab opened" in m for m in page._logger.messages("PASS"))


def test_click_explore_degrades_to_the_same_2s_ceiling_when_explore_view_never_reappears():
    """A case where the expand button (for whatever reason) never
    reappears must still return True, capped at the SAME 2s the removed
    sleep(2) always cost — never longer, never a hard failure."""
    driver = FakePlaywrightPage(elements={_XPATH_KEY: [FakePlaywrightElement()]})
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.click_explore(variant="Zeta PRO")
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert 1.9 <= elapsed <= 2.5, (
        f"click_explore() took {elapsed:.2f}s with the expand button never "
        f"reappearing — expected to cap at the same ~2s ceiling"
    )


def test_click_explore_button_not_found_path_is_untouched():
    driver = FakePlaywrightPage(elements={})
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.click_explore(variant="Zeta PRO")
    elapsed = real_time_module.perf_counter() - t0

    assert result is False
    assert elapsed < 0.5
    assert any("not found" in m for m in page._logger.messages("FAIL"))


def test_click_explore_clicks_exactly_once():
    driver = FakePlaywrightPage(elements={_XPATH_KEY: [FakePlaywrightElement()]})

    def _click_restores_view(script, arg=None):
        if "el.click()" in script:
            driver.elements[VariantPage._EXPAND_BTN] = [FakePlaywrightElement()]
        return None

    driver.script_router = _click_restores_view
    page = VariantPage(driver, FakeLogger())

    page.click_explore(variant="Zeta PRO")

    click_calls = [c for c in driver.script_calls if "el.click()" in c[0]]
    assert len(click_calls) == 1
