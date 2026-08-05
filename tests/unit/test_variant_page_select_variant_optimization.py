"""Regression tests — Multiple-Click/Execution-Flow investigation (2026-08),
pages/variant_page.py::select_variant().

Investigation finding (report "Issue 1", live-measured against the real
production site): select_variant() carried a pre-click sleep(0.5) and a
post-click sleep(1.5), 2.0s total. The pre-click sleep is the same proven
dead-scroll-settle pattern already removed elsewhere in this file
(scrollIntoView() is synchronous). The post-click sleep is removed
outright rather than replaced with a poll: select_variant()'s only caller
(select_and_confirm()) always calls confirm_selection() immediately
afterward, which already polls up to _CONFIRM_TIMEOUT=6s (via Playwright's
own wait_for_selector) for the Confirm button on every real code path —
so the settling this sleep used to buy is already fully absorbed
downstream regardless of outcome.
"""
from __future__ import annotations

import time as real_time_module

from pages.variant_page import VariantPage

from tests.conftest import FakePlaywrightPage, FakeLogger


class _FakeCardElement:
    """Minimal Playwright ElementHandle stand-in supporting el.evaluate()
    (select_variant()'s live rendered-text read) — mirrors
    tests/unit/test_variant_page.py's own _FakeCardElement."""

    def __init__(self, text=""):
        self._text = text
        self.clicks = 0

    def evaluate(self, script):
        if "innerText" in script:
            return self._text
        return None


def test_select_variant_completes_without_real_sleep_when_card_found():
    card = _FakeCardElement(text="Zeta PRO")
    driver = FakePlaywrightPage(elements={VariantPage._VARIANT_CARD: [card]})
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.select_variant("Zeta PRO")
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert elapsed < 0.5, (
        f"select_variant() took {elapsed:.2f}s — a fixed sleep appears to "
        f"have regressed back in (removed sleeps totalled 2.0s)"
    )


def test_select_variant_clicks_exactly_once():
    """Directly answers the investigation's Q1 (no multiple-click dispatch):
    exactly one el.click() evaluate() call must fire for one selection."""
    card = _FakeCardElement(text="Zeta PRO")
    driver = FakePlaywrightPage(elements={VariantPage._VARIANT_CARD: [card]})
    page = VariantPage(driver, FakeLogger())

    page.select_variant("Zeta PRO")

    click_calls = [c for c in driver.script_calls if "el.click()" in c[0]]
    assert len(click_calls) == 1


def test_select_variant_returns_false_without_sleeping_when_card_not_found():
    driver = FakePlaywrightPage(elements={VariantPage._VARIANT_CARD: []})
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.select_variant("Nonexistent")
    elapsed = real_time_module.perf_counter() - t0

    assert result is False
    assert elapsed < 0.5


def test_variant_page_still_imports_time_for_other_sleeps():
    """Scope discipline: confirm_selection/click_customise/click_explore/
    add_to_compare/reset_filters/discover_variants' retry backoff are
    separate investigation issues, each requiring its own fix + proof —
    not touched by this change."""
    from pages import variant_page as variant_page_module
    assert hasattr(variant_page_module, "time")
