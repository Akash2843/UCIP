"""Regression tests — Remaining-modules event-driven wait optimization
(2026-08), pages/compare_page.py.

Two fixes, both proven by code structure alone (no live timing needed to
see the duplication):

  1. open_compare_page()'s three success paths each had a trailing
     sleep(0.5) (pre-click scroll-settle — same synchronous-scrollIntoView
     reasoning already proven safe elsewhere) and sleep(3), immediately
     followed by validate_compare()'s OWN separate sleep(3) for the
     identical "let the compare overlay render" condition — a structural
     duplicate. The 0.5s settle sleeps were removed outright (nothing to
     wait for); the redundant second half of the 3s+3s duplicate was
     replaced with a single for_custom() poll on the exact condition
     _check_table_loaded()/_get_compare_root() already check (any
     _TABLE_SELECTORS entry becoming visible), ceiling 6s — the SAME
     combined budget the two sleeps used to spend unconditionally.

Downstream validate_compare() steps (thumbnails/videos/feature list) are
stubbed out in the tests below to isolate exactly what changed — the
same "isolate the orchestration seam" pattern test_interior_page.py
already uses for open_interior()/close_interior().
"""
from __future__ import annotations

import time as real_time_module

from pages.compare_page import ComparePage

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage, FakeLogger

_MAX_EXPECTED_WALL_CLOCK_S = 0.5


def _direct_hit_router(btn):
    def router(script, arg=None):
        if "button-primary-blue" in script:
            return btn
        if "el.click()" in script:
            arg.click()
        return None
    return router


def _stub_downstream(page):
    """Isolates validate_compare()'s own open+poll logic from every other
    (unrelated, unchanged) validation step."""
    page._check_table_loaded = lambda variant: True
    page._validate_compare_thumbnails = lambda *a, **kw: None
    page._validate_videos = lambda *a, **kw: None
    page._validate_feature_list = lambda *a, **kw: None
    page.close_compare_page = lambda variant="": True


# ── open_compare_page() ──────────────────────────────────────────────────
def test_open_compare_page_completes_without_real_sleep():
    btn = FakePlaywrightElement(text="Compare")
    driver = FakePlaywrightPage(script_router=_direct_hit_router(btn))
    page = ComparePage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.open_compare_page()
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert btn.clicks == 1
    assert elapsed < _MAX_EXPECTED_WALL_CLOCK_S, (
        f"open_compare_page() took {elapsed:.2f}s — a fixed sleep appears "
        f"to have regressed back in"
    )


# ── validate_compare()'s de-duplicated render wait ──────────────────────
def test_validate_compare_completes_without_real_sleep_when_table_appears():
    btn = FakePlaywrightElement(text="Compare")
    table = FakePlaywrightElement(displayed=True)
    driver = FakePlaywrightPage(
        script_router=_direct_hit_router(btn),
        elements={ComparePage._TABLE_SELECTORS[0]: [table]},
    )
    page = ComparePage(driver, FakeLogger())
    _stub_downstream(page)

    t0 = real_time_module.perf_counter()
    results = page.validate_compare([], variant="V1")
    elapsed = real_time_module.perf_counter() - t0

    assert results["compare_page_opened"] is True
    assert elapsed < _MAX_EXPECTED_WALL_CLOCK_S, (
        f"validate_compare() took {elapsed:.2f}s — a fixed sleep appears "
        f"to have regressed back in"
    )


def test_validate_compare_degrades_to_the_same_6s_ceiling_when_table_never_appears():
    """The SAME combined 3s+3s=6s budget the two removed sleeps used to
    spend unconditionally — a genuinely slow/broken render must still be
    capped there, never longer, never a hard crash."""
    btn = FakePlaywrightElement(text="Compare")
    driver = FakePlaywrightPage(script_router=_direct_hit_router(btn))  # no table registered
    page = ComparePage(driver, FakeLogger())
    _stub_downstream(page)

    t0 = real_time_module.perf_counter()
    results = page.validate_compare([], variant="V1")
    elapsed = real_time_module.perf_counter() - t0

    assert results["compare_page_opened"] is True
    assert 5.9 <= elapsed <= 6.5, (
        f"validate_compare() took {elapsed:.2f}s with no table ever "
        f"appearing — expected to cap at the same ~6s ceiling as before"
    )


# ── Scope discipline ──────────────────────────────────────────────────────
def test_compare_page_still_imports_time_for_untouched_sleeps():
    """Video-playback sleeps and retry backoff have no directly-proven
    signal and are out of scope for this optimization.

    close_compare_page()'s own settle sleep was subsequently fixed under
    the Multiple-Click/Execution-Flow investigation (2026-08) — see
    test_compare_page_close_compare_page_optimization.py."""
    from pages import compare_page as compare_page_module
    assert hasattr(compare_page_module, "time"), (
        "pages/compare_page.py must keep its time import — video/retry "
        "sleeps are untouched"
    )
