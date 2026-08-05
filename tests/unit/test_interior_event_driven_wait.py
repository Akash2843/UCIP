"""Regression tests — Remaining-modules event-driven wait optimization
(2026-08), pages/interior_page.py.

Investigation (live-measured against the real production site) found:
  - open_interior(): the seat-switch control becomes visible in ~15ms.
  - _click_seat_switch(): the label text changes in ~12ms.
  - close_interior(): the seat-switch control disappears in ~2ms.
All three used to be followed by a blind fixed sleep (2s / animation_wait
2.5s / 2s respectively) regardless of how fast the real signal resolved.
Each fixed sleep was replaced with a poll on that exact signal, using the
SAME ceiling as the sleep it replaces, so a genuinely slow/absent case
waits no longer than before.

Uses the REAL SmartWait class against tests/conftest.py's
FakePlaywrightPage (not test_interior_page.py's own hand-rolled _FakeWait
sequence-feeder, which has no real driver to evaluate a poll condition
against) so these tests exercise genuine wall-clock timing, not a
pre-scripted call sequence.
"""
from __future__ import annotations

import time as real_time_module

from pages import interior_page as interior_page_module
from pages.interior_page import InteriorPage

from tests.conftest import FakeLogger, FakePlaywrightPage

_MAX_EXPECTED_WALL_CLOCK_S = 0.5


class _FakeSeatElement:
    """Combines FakePlaywrightElement's is_visible()/is_enabled() (needed
    by close_interior()'s new query_selector().is_visible() check) with
    inner_text() (needed by _click_seat_switch(), which — per this file's
    own note — cannot use the plain js_click()/text_content() convention
    used everywhere else in this codebase)."""

    def __init__(self, text="", visible=True):
        self._text = text
        self._visible = visible
        self.clicks = 0

    def inner_text(self):
        return self._text

    def is_visible(self):
        return self._visible

    def is_enabled(self):
        return True

    def get_attribute(self, name):
        return None

    def click(self):
        self.clicks += 1


def _page(elements=None, script_router=None):
    driver = FakePlaywrightPage(elements=elements or {}, script_router=script_router)
    return InteriorPage(driver, FakeLogger())


# ── open_interior() ──────────────────────────────────────────────────────
def test_open_interior_completes_without_real_sleep_when_seat_switch_present():
    """Seat-switch is already resolvable — the new for_visibility() poll
    must return almost immediately, not burn the full 2s ceiling."""
    tab = _FakeSeatElement()
    seat = _FakeSeatElement(text="Front Seat")
    page = _page(elements={
        "button.interaction__int-btn": [tab],
        ".switch-btn": [seat],
    })

    t0 = real_time_module.perf_counter()
    result = page.open_interior(variant="V1")
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert elapsed < _MAX_EXPECTED_WALL_CLOCK_S, (
        f"open_interior() took {elapsed:.2f}s — a fixed sleep appears to "
        f"have regressed back in"
    )


def test_open_interior_never_hard_fails_when_seat_switch_absent():
    """A variant with no seat-switch control at all (nothing to poll for)
    must still return True, exactly like the fixed sleep(2) it replaces
    always did — the timeout is swallowed, not propagated as a failure.
    (FakePlaywrightPage.wait_for_selector fails instantly rather than
    genuinely consuming wall-clock time the way a real browser's
    wait_for_selector would, so the ~2s ceiling itself is a source-level
    fact — `timeout=2` at the call site — not something this fake driver
    can time; see the live benchmark for the ceiling proven against a
    real browser.)"""
    tab = _FakeSeatElement()
    page = _page(elements={"button.interaction__int-btn": [tab]})  # no ".switch-btn" entry

    result = page.open_interior(variant="V1")

    assert result is True


def test_open_interior_polls_seat_switch_with_a_two_second_ceiling():
    """Source-level guard for the ceiling claim above: the replacement
    poll must request exactly the same 2s the removed sleep(2) cost,
    never a longer or shorter budget."""
    import inspect

    src = inspect.getsource(InteriorPage.open_interior)
    assert "for_visibility(self._SEAT_SWITCH_CSS, timeout=2)" in src


# ── close_interior() ─────────────────────────────────────────────────────
def test_close_interior_completes_without_real_sleep_when_seat_switch_gone():
    ext = _FakeSeatElement()
    page = _page(elements={"button.interaction__ext-btn": [ext]})  # no ".switch-btn" -> "gone"

    t0 = real_time_module.perf_counter()
    result = page.close_interior(variant="V1")
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert elapsed < _MAX_EXPECTED_WALL_CLOCK_S, (
        f"close_interior() took {elapsed:.2f}s — a fixed sleep appears to "
        f"have regressed back in"
    )


def test_close_interior_degrades_to_the_same_2s_ceiling_when_seat_switch_still_visible():
    """If the seat-switch control never disappears (e.g. the camera didn't
    actually leave interior view), the poll must still cap at the same 2s
    the removed sleep(2) always cost, then proceed exactly as before."""
    ext = _FakeSeatElement()
    stuck_seat = _FakeSeatElement(text="Front Seat", visible=True)
    page = _page(elements={
        "button.interaction__ext-btn": [ext],
        ".switch-btn": [stuck_seat],
    })

    t0 = real_time_module.perf_counter()
    result = page.close_interior(variant="V1")
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert 1.9 <= elapsed <= 2.5, (
        f"close_interior() took {elapsed:.2f}s with the seat-switch still "
        f"visible — expected to cap at the same ~2s ceiling as before"
    )


# ── _click_seat_switch() ─────────────────────────────────────────────────
def test_click_seat_switch_completes_without_real_sleep_when_label_already_changed():
    """Real SmartWait + FakePlaywrightPage (not a hand-rolled Wait stand-in):
    the SAME mutable element is registered for both for_clickable() reads
    and the poll condition's own query_selector() call, so flipping its
    text inside a click() override is visible to the poll's very first
    check — no real driver round-trip delay to wait out."""
    seat = _FakeSeatElement(text="Front Seat")
    real_click = seat.click

    def _click_and_flip():
        real_click()
        seat._text = "Rear Seat"

    seat.click = _click_and_flip
    page = _page(elements={".switch-btn": [seat]})

    t0 = real_time_module.perf_counter()
    label = page._click_seat_switch(variant="V1")
    elapsed = real_time_module.perf_counter() - t0

    assert label == "Rear Seat"
    assert elapsed < _MAX_EXPECTED_WALL_CLOCK_S, (
        f"_click_seat_switch() took {elapsed:.2f}s — a fixed sleep appears "
        f"to have regressed back in"
    )


def test_click_seat_switch_degrades_to_the_same_animation_wait_ceiling_when_label_never_changes():
    """The exact false-PASS regression guard (pre-existing) combined with
    the new poll: a label that never moves must still be caught after
    exactly cfg.animation_wait seconds (default 2.5s), never longer."""
    seat = _FakeSeatElement(text="Front Seat")
    page = _page(elements={".switch-btn": [seat]})

    t0 = real_time_module.perf_counter()
    label = page._click_seat_switch(variant="V1")
    elapsed = real_time_module.perf_counter() - t0

    assert label is None
    animation_wait = page._cfg.animation_wait
    assert animation_wait - 0.2 <= elapsed <= animation_wait + 0.5, (
        f"_click_seat_switch() took {elapsed:.2f}s with an unchanged label "
        f"— expected to cap at ~{animation_wait}s (cfg.animation_wait)"
    )


# ── Module-level guard ────────────────────────────────────────────────────
def test_interior_page_module_no_longer_imports_time():
    assert not hasattr(interior_page_module, "time"), (
        "pages/interior_page.py should have no remaining use for the time "
        "module now that all three fixed sleeps are event-driven polls"
    )
