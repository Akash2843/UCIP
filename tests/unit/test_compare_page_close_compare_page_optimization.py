"""Regression tests — Multiple-Click/Execution-Flow investigation (2026-08),
pages/compare_page.py::close_compare_page().

Investigation finding (report "Issue 2"): close_compare_page() carried a
blind sleep(1) between firing the close JS and re-checking
'.video-compare-container'. Live diagnostic against the real production
site (adding 2 variants to compare, opening compare, then firing the close
JS and polling every 100ms) showed the overlay is already absent from the
DOM by the very first poll tick — the same "blind sleep before re-check"
pattern already proven unnecessary and fixed in
EnvironmentPage._close_panel() and VariantPage.close_panel(). Replaced
with a for_custom() poll for that disappearance, capped at the same 1s
ceiling the removed sleep(1) always cost.
"""
from __future__ import annotations

import time as real_time_module

from pages.compare_page import ComparePage

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage, FakeLogger

_OVERLAY_SEL = ".video-compare-container"


def _make_driver(overlay_present_after_close=False):
    overlay = FakePlaywrightElement(displayed=True)
    driver = FakePlaywrightPage(elements={_OVERLAY_SEL: [overlay]})

    def _router(script, arg=None):
        if "video-compare-container" in script and "querySelector" in script:
            if not overlay_present_after_close:
                driver.elements[_OVERLAY_SEL] = []
            return "close-control"
        return None

    driver.script_router = _router
    return driver


def test_close_compare_page_completes_without_real_sleep_when_overlay_gone():
    driver = _make_driver(overlay_present_after_close=False)
    page = ComparePage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.close_compare_page(variant="V1")
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert elapsed < 0.5, (
        f"close_compare_page() took {elapsed:.2f}s — a fixed sleep appears "
        f"to have regressed back in (removed sleep was 1.0s)"
    )
    assert any("Compare page closed" in m for m in page._logger.messages("INFO"))


def test_close_compare_page_degrades_to_the_same_1s_ceiling_when_overlay_never_disappears():
    """An overlay that (for whatever reason) never disappears must still
    fall through to the overlay_guard fallback, capped at the SAME 1s the
    removed sleep(1) always cost before that fallback ran — never longer."""
    driver = _make_driver(overlay_present_after_close=True)
    page = ComparePage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    page.close_compare_page(variant="V1")
    elapsed = real_time_module.perf_counter() - t0

    assert 0.9 <= elapsed <= 2.0, (
        f"close_compare_page() took {elapsed:.2f}s with the overlay never "
        f"disappearing — expected the poll itself to cap at ~1s before "
        f"falling through to the overlay_guard fallback"
    )


def test_compare_page_still_imports_time_for_untouched_sleeps():
    """Video-playback sleeps and retry backoff elsewhere in this file
    remain untouched by this fix."""
    from pages import compare_page as compare_page_module
    assert hasattr(compare_page_module, "time")
