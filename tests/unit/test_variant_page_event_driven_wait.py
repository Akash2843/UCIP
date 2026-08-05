"""Regression tests — Remaining-modules event-driven wait optimization
(2026-08), pages/variant_page.py.

Investigation (live-measured against the real production site) found
open_panel()'s underlying "is it open" signal — the same condition
close_panel()'s own _is_open() already checks (_CHANGE_BTN_XPATH or
_VARIANT_CARD present) — settles in ~28ms. open_change_variant_dialog()
polls the SAME _VARIANT_CARD selector discover_variants() already polls
for elsewhere in this file. Both used to be followed by a blind
sleep(2) regardless of how fast the real signal resolved; each was
replaced with a for_custom() poll on that exact signal, same 2s ceiling
as the sleep it replaces.

Scope discipline (at the time of that phase): every OTHER sleep in this
file (reset_filters, select_variant, confirm_selection, click_customise,
click_explore, add_to_compare, discover_variants' retry backoff) had no
directly-proven signal and no clean existing-primitive fit without
changing execution flow — left untouched, verified by the
import-still-present guard below.

select_variant()'s own sleeps were subsequently removed under the
Multiple-Click/Execution-Flow investigation (2026-08) — see
test_variant_page_select_variant_optimization.py for that fix's
regression coverage. The remaining sleeps listed above are still
untouched.
"""
from __future__ import annotations

import time as real_time_module

from pages.variant_page import VariantPage

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage, FakeLogger

_MAX_EXPECTED_WALL_CLOCK_S = 0.5


# ── open_panel() ──────────────────────────────────────────────────────────
def test_open_panel_completes_without_real_sleep_when_panel_opens():
    driver = FakePlaywrightPage(elements={VariantPage._EXPAND_BTN: [FakePlaywrightElement()]})

    def _click_opens(script, arg=None):
        if "el.click()" in script:
            driver.elements[VariantPage._VARIANT_CARD] = [FakePlaywrightElement(text="LXI")]
        return None

    driver.script_router = _click_opens
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.open_panel()
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert elapsed < _MAX_EXPECTED_WALL_CLOCK_S, (
        f"open_panel() took {elapsed:.2f}s — a fixed sleep appears to have "
        f"regressed back in"
    )


def test_open_panel_degrades_to_the_same_2s_ceiling_when_nothing_appears():
    """A click that (for whatever reason) never opens anything must still
    return True, capped at the SAME 2s the removed sleep(2) always cost —
    never longer, never a hard failure."""
    driver = FakePlaywrightPage(elements={VariantPage._EXPAND_BTN: [FakePlaywrightElement()]})
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.open_panel()
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert 1.9 <= elapsed <= 2.5, (
        f"open_panel() took {elapsed:.2f}s with nothing appearing — "
        f"expected to cap at the same ~2s ceiling as before"
    )


# ── open_change_variant_dialog() ─────────────────────────────────────────
def test_open_change_variant_dialog_completes_without_real_sleep_when_cards_appear():
    xpath_key = f"xpath={VariantPage._CHANGE_BTN_XPATH}"
    driver = FakePlaywrightPage(elements={xpath_key: [FakePlaywrightElement()]})

    def _click_opens(script, arg=None):
        if "el.click()" in script:
            driver.elements[VariantPage._VARIANT_CARD] = [FakePlaywrightElement(text="LXI")]
        return None

    driver.script_router = _click_opens
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.open_change_variant_dialog()
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert elapsed < _MAX_EXPECTED_WALL_CLOCK_S, (
        f"open_change_variant_dialog() took {elapsed:.2f}s — a fixed sleep "
        f"appears to have regressed back in"
    )


def test_open_change_variant_dialog_degrades_to_the_same_2s_ceiling_when_no_cards_appear():
    xpath_key = f"xpath={VariantPage._CHANGE_BTN_XPATH}"
    driver = FakePlaywrightPage(elements={xpath_key: [FakePlaywrightElement()]})
    page = VariantPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.open_change_variant_dialog()
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert 1.9 <= elapsed <= 2.5, (
        f"open_change_variant_dialog() took {elapsed:.2f}s with no cards "
        f"appearing — expected to cap at the same ~2s ceiling as before"
    )


# ── Scope discipline: every other sleep in this file is untouched ───────
def test_variant_page_still_imports_time_for_untouched_sleeps():
    from pages import variant_page as variant_page_module
    assert hasattr(variant_page_module, "time"), (
        "pages/variant_page.py must keep its time import — reset_filters/"
        "confirm_selection/click_customise/click_explore/add_to_compare/"
        "discover_variants' retry backoff remain out of scope for this "
        "optimization phase (no directly-proven signal yet); "
        "select_variant() was addressed separately, see "
        "test_variant_page_select_variant_optimization.py"
    )
