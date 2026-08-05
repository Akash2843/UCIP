"""Unit tests — pages/interior_page.py's InteriorPage.validate() additive
on_seat_switch callback (Option B, Step 5b of the Functional Outcome
roadmap).

_click_seat_switch()'s own real click/wait timing is deliberately NOT
re-driven here (monkeypatched to a fast, controlled return value) — these
tests isolate exactly the new orchestration seam in validate(): does the
callback fire at the right points, with the right labels, get skipped on a
failed click, and never propagate its own exceptions. Mirrors the same
isolation discipline test_accessories_progress.py already established for
AccessoriesPage.validate_all()'s on_progress callback.
"""
from __future__ import annotations

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from pages.interior_page import InteriorPage

from tests.conftest import FakeDriver, FakeLogger


class _FakeSeatElement:
    def __init__(self, text):
        self._text = text

    def inner_text(self):
        return self._text

    def click(self):
        pass


class _FakeWait:
    """Feeds _click_seat_switch()'s two for_clickable() calls (before-click
    read, after-click read) one fake element at a time, in order.

    for_custom() (Remaining-modules optimization, 2026-08 — the label-
    change poll now sitting between those two reads) always times out
    immediately here: this stand-in has no real driver to evaluate the
    condition against, and a real timeout is exactly what production code
    already falls through correctly on (the unchanged for_clickable
    re-read below) — a real driver's own for_custom raises the identical
    PlaywrightTimeoutError when its condition never turns truthy before
    the deadline, so this matches production's own timeout contract, not
    just a test-only shortcut."""

    def __init__(self, elements):
        self._elements = iter(elements)

    def for_clickable(self, _locator, timeout=None):
        return next(self._elements)

    def for_custom(self, condition, timeout=None):
        raise PlaywrightTimeoutError("_FakeWait never resolves for_custom")


def _fast_page(labels):
    """labels: the sequence _click_seat_switch() should return across
    successive calls (None simulates the control not being found)."""
    page = InteriorPage(FakeDriver(), FakeLogger())
    page.open_interior = lambda variant="": True
    page.close_interior = lambda variant="": True
    calls = iter(labels)
    page._click_seat_switch = lambda variant="": next(calls, None)
    return page


# ── Default behavior: zero change when the callback is omitted ─────────────
def test_validate_unchanged_when_no_callback_supplied():
    page = _fast_page(["Rear Seat", "Front Seat"])
    result = page.validate(variant="GT+")
    assert result == {
        "interior_open": True, "front_seat": True, "rear_seat": True,
        "exterior_restored": True,
    }


def test_validate_return_value_identical_with_or_without_callback():
    """The one behavioral contract Option B promises: validate()'s return
    value must be byte-identical whether or not a caller supplies the new
    parameter."""
    without = _fast_page(["Rear Seat", "Front Seat"]).validate(variant="GT+")
    with_cb = _fast_page(["Rear Seat", "Front Seat"]).validate(
        variant="GT+", on_seat_switch=lambda label: None)
    assert without == with_cb


# ── Callback firing ──────────────────────────────────────────────────────────
def test_callback_fires_once_per_successful_click_with_the_new_label():
    seen = []
    page = _fast_page(["Rear Seat", "Front Seat"])
    page.validate(variant="GT+", on_seat_switch=seen.append)
    assert seen == ["Rear Seat", "Front Seat"]


def test_callback_never_fires_for_a_click_that_found_nothing():
    seen = []
    page = _fast_page([None, "Front Seat"])
    result = page.validate(variant="GT+", on_seat_switch=seen.append)
    assert seen == ["Front Seat"]   # only the successful second click
    assert result["front_seat"] is False
    assert result["rear_seat"] is True


def test_callback_never_called_at_all_when_interior_never_opens():
    seen = []
    page = _fast_page(["Rear Seat", "Front Seat"])
    page.open_interior = lambda variant="": False
    result = page.validate(variant="GT+", on_seat_switch=seen.append)
    assert seen == []
    assert result == {"interior_open": False, "front_seat": None, "rear_seat": None}


# ── Fault tolerance ──────────────────────────────────────────────────────────
def test_callback_exception_never_breaks_validation():
    def boom(label):
        raise RuntimeError("observer crashed")

    page = _fast_page(["Rear Seat", "Front Seat"])
    result = page.validate(variant="GT+", on_seat_switch=boom)
    assert result == {
        "interior_open": True, "front_seat": True, "rear_seat": True,
        "exterior_restored": True,
    }


# ── _click_seat_switch() itself — real logic, not monkeypatched ─────────────
# Regression coverage for the false-PASS bug: a found-but-unmoved switch
# must return None (validate() treats any non-None return as success), not
# the unchanged label string, which is truthy and was silently read as PASS
# despite _click_seat_switch() itself logging a FAIL for that exact case.
def _real_click_page(before_text, after_text):
    page = InteriorPage(FakeDriver(), FakeLogger())
    page._wait = _FakeWait([_FakeSeatElement(before_text), _FakeSeatElement(after_text)])
    page.pause_animation = lambda: None
    return page


def test_click_seat_switch_returns_none_when_label_unchanged():
    page = _real_click_page("Front Seat", "Front Seat")
    assert page._click_seat_switch(variant="GT+") is None


def test_click_seat_switch_returns_none_when_label_reads_empty():
    page = _real_click_page("Front Seat", "")
    assert page._click_seat_switch(variant="GT+") is None


def test_click_seat_switch_returns_new_label_when_it_changes():
    page = _real_click_page("Front Seat", "Rear Seat")
    assert page._click_seat_switch(variant="GT+") == "Rear Seat"


def test_validate_reports_false_when_seat_switch_does_not_move():
    """End-to-end regression test through validate() itself, with only
    open_interior/close_interior mocked so the real (fixed) _click_seat_
    switch() logic runs for both clicks — this is the exact false-PASS
    shape the bug produced: a real click that never moved the seat view,
    reported as front_seat/rear_seat == True."""
    page = InteriorPage(FakeDriver(), FakeLogger())
    page._wait = _FakeWait([
        _FakeSeatElement("Front Seat"), _FakeSeatElement("Front Seat"),  # click 1: unchanged
        _FakeSeatElement("Front Seat"), _FakeSeatElement("Front Seat"),  # click 2: unchanged
    ])
    page.pause_animation = lambda: None
    page.open_interior = lambda variant="": True
    page.close_interior = lambda variant="": True

    result = page.validate(variant="GT+")
    assert result["front_seat"] is False
    assert result["rear_seat"] is False
