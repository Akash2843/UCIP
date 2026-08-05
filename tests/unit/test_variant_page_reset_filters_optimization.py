"""Regression tests — Multiple-Click/Execution-Flow investigation (2026-08),
pages/variant_page.py::reset_filters().

Investigation finding (report "Issue 1"): reset_filters() carried two
blind sleep(1) calls (after deselecting filter chips, and after activating
"All"). Live diagnostic against the real production site (deselecting
active Petrol/Manual filters, polling the variant card count every 150ms)
showed the card count settles from 2 to its final value of 4 within
~0.24s. Replaced both sleeps with the SAME for_stable_count() primitive
discover_variants() already uses on this exact selector elsewhere in this
file, tightened to poll_interval=0.1s and capped at the same 1s ceiling
each removed sleep(1) always cost.
"""
from __future__ import annotations

import time as real_time_module

from pages.variant_page import VariantPage

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage, FakeLogger


def test_reset_filters_completes_quickly_when_card_count_is_already_stable():
    cards = [FakePlaywrightElement() for _ in range(4)]
    driver = FakePlaywrightPage(elements={VariantPage._VARIANT_CARD: cards})
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    page.reset_filters()
    elapsed = real_time_module.perf_counter() - t0

    assert elapsed < 1.0, (
        f"reset_filters() took {elapsed:.2f}s with an already-stable card "
        f"count — expected well under the old fixed 2.0s (two sleep(1)s)"
    )


def test_reset_filters_degrades_to_the_same_2s_total_ceiling_when_count_never_stabilizes():
    """A card count that (for whatever reason — e.g. no cards ever render)
    never satisfies for_stable_count's count>0 condition must still cap at
    the SAME 1s-per-call ceiling each removed sleep(1) always cost — never
    longer than the original 2.0s combined, never a hard failure."""
    driver = FakePlaywrightPage(elements={})  # no VARIANT_CARD entries -> count stays 0 forever
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    page.reset_filters()
    elapsed = real_time_module.perf_counter() - t0

    assert 1.8 <= elapsed <= 2.5, (
        f"reset_filters() took {elapsed:.2f}s with a card count that never "
        f"stabilizes — expected to cap at the same ~2.0s combined ceiling "
        f"(2 x 1s) as before"
    )


def test_reset_filters_issues_exactly_two_evaluate_calls():
    """One evaluate() for the deselect script, one for the activate-All
    script — no extra JS round trips introduced by this change."""
    cards = [FakePlaywrightElement() for _ in range(4)]
    driver = FakePlaywrightPage(elements={VariantPage._VARIANT_CARD: cards})
    page = VariantPage(driver, FakeLogger())

    page.reset_filters()

    assert len(driver.script_calls) == 2
    assert "chip--success" in driver.script_calls[0][0]
    assert "chip--success" in driver.script_calls[1][0]


def test_variant_page_still_imports_time_for_other_sleeps():
    """Scope discipline: add_to_compare()'s hover-settle sleep and
    discover_variants()'s retry backoff remain untouched by this fix."""
    from pages import variant_page as variant_page_module
    assert hasattr(variant_page_module, "time")
