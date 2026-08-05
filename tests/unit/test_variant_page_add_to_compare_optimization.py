"""Regression tests — Multiple-Click/Execution-Flow investigation (2026-08),
pages/variant_page.py::add_to_compare().

Investigation finding (report "Issue 1"): add_to_compare() carried a
pre-click scroll-settle sleep(0.3) and a post-click sleep(1). The
scroll-settle sleep is the same proven dead-scroll-settle pattern already
removed elsewhere in this file (scrollIntoView() is synchronous). The
post-click sleep is replaced with a poll: live diagnostic against the real
production site showed the compare button's own text flips from "Add to
Compare" to "Remove" already by the very first poll tick after the click,
with the same element handle staying attached (no React remount).

The hover-settle sleep(0.5) is deliberately left untouched — no
event-driven signal for that specific CSS-hover-triggered reveal was
proven during this investigation, so per the established rule ("if no
equivalent readiness signal exists, keep the existing wait") it stays.
"""
from __future__ import annotations

import time as real_time_module

from pages.variant_page import VariantPage

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage, FakeLogger


class _FakeCardElement:
    """Minimal Playwright ElementHandle stand-in supporting el.evaluate()
    (add_to_compare()'s card-text read) and deliberately NOT supporting
    .hover() — matches every real ElementHandle except for the one method
    this file's own try/except already tolerates the absence of."""

    def __init__(self, text=""):
        self._text = text

    def evaluate(self, script):
        if "innerText" in script:
            return self._text
        if "outerHTML" in script:
            return "<div></div>"
        return None


def _make_driver(card_text="Zeta PRO", compare_btn_text="Add to Compare"):
    card = _FakeCardElement(text=card_text)
    compare_btn = FakePlaywrightElement(text=compare_btn_text)
    driver = FakePlaywrightPage(elements={VariantPage._VARIANT_CARD: [card]})

    def _script_router(script, arg=None):
        if "findInRoot" in script:
            return compare_btn
        if "el.click()" in script:
            compare_btn._text = "Remove"
            return None
        return None

    driver.script_router = _script_router
    return driver, card, compare_btn


def test_add_to_compare_completes_without_real_sleep_when_button_text_changes():
    driver, card, compare_btn = _make_driver()
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.add_to_compare("Zeta PRO", variant="PROBE")
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert elapsed < 0.5, (
        f"add_to_compare() took {elapsed:.2f}s — a fixed sleep appears to "
        f"have regressed back in (removed sleeps totalled 1.3s pre-hover)"
    )
    assert any("Add to Compare: Zeta PRO" in m for m in page._logger.messages("PASS"))


def test_add_to_compare_degrades_to_the_same_1s_ceiling_when_text_never_changes():
    """A button whose text (for whatever reason) never changes must still
    return True, capped at the SAME 1s the removed sleep(1) always cost —
    never longer, never a hard failure."""
    driver, card, compare_btn = _make_driver()

    # Override the router so the click does NOT change the button's text,
    # isolating the post-click poll's own ceiling behavior.
    def _script_router_no_change(script, arg=None):
        if "findInRoot" in script:
            return compare_btn
        return None

    driver.script_router = _script_router_no_change
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.add_to_compare("Zeta PRO", variant="PROBE")
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert 0.9 <= elapsed <= 1.5, (
        f"add_to_compare() took {elapsed:.2f}s with the button text never "
        f"changing — expected to cap at the same ~1s ceiling as before"
    )


def test_add_to_compare_clicks_exactly_once():
    driver, card, compare_btn = _make_driver()
    page = VariantPage(driver, FakeLogger())

    page.add_to_compare("Zeta PRO", variant="PROBE")

    click_calls = [c for c in driver.script_calls if "el.click()" in c[0]]
    assert len(click_calls) == 1


def test_add_to_compare_returns_false_when_no_compare_element_found():
    card = _FakeCardElement(text="Zeta PRO")
    driver = FakePlaywrightPage(elements={VariantPage._VARIANT_CARD: [card]})
    driver.script_router = lambda script, arg=None: None  # nothing ever found
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.add_to_compare("Zeta PRO", variant="PROBE")
    elapsed = real_time_module.perf_counter() - t0

    assert result is False
    assert elapsed < 0.5
