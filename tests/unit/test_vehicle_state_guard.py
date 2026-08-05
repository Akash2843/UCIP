"""Unit tests -- discovery/vehicle_state_guard.py (Medium: first-element
reset, 2026-08).

The FIRST dedicated test coverage for this module. _is_active()/
_click_and_wait_inactive() used to only ever inspect or click the FIRST
element a selector matched (`els[0]`) -- a selector can resolve to more
than one live element (a genuinely multi-instance toggle, or an
incidental DOM duplicate on an unknown site), and any active element
other than the first stayed invisible to the reset sweep. These tests
cover the fix directly against the two private helpers where the logic
actually lives, plus an end-to-end proof through the public
reset_active_toggles() entry point.
"""
from __future__ import annotations

import pytest
from playwright.sync_api import Error as PlaywrightError

from discovery import vehicle_state_guard as vsg
from discovery.blueprint import Component, WebsiteBlueprint


class _FakeElement:
    """A toggle button stand-in: `active` tracks its current class-token
    state; click() flips it, mirroring a real DOM click toggling the
    'active' class."""

    def __init__(self, active: bool = False, raise_on_read: bool = False):
        self.active = active
        self.raise_on_read = raise_on_read
        self.click_count = 0

    def get_attribute(self, name):
        if self.raise_on_read:
            raise PlaywrightError("element detached")
        return "btn active" if self.active else "btn"

    def click(self):
        self.active = not self.active
        self.click_count += 1


class _FakeDriver:
    """css -> list[_FakeElement]. evaluate() dispatches the same
    "(el) => el.click()" shape _click_and_wait_inactive() actually sends."""

    def __init__(self, elements=None, raise_on_query: bool = False):
        self.elements = elements or {}
        self.raise_on_query = raise_on_query

    def query_selector_all(self, css):
        if self.raise_on_query:
            raise PlaywrightError("session gone")
        return list(self.elements.get(css, []))

    def evaluate(self, script, el=None):
        if "el.click()" in script and el is not None:
            el.click()
        return None


@pytest.fixture(autouse=True)
def _no_real_sleep(monkeypatch):
    monkeypatch.setattr(vsg.time, "sleep", lambda s: None)


CSS = ".toggle-btn"


# ── _is_active ───────────────────────────────────────────────────────────────
def test_is_active_single_match_active():
    driver = _FakeDriver({CSS: [_FakeElement(active=True)]})
    assert vsg._is_active(driver, CSS) is True


def test_is_active_single_match_inactive():
    driver = _FakeDriver({CSS: [_FakeElement(active=False)]})
    assert vsg._is_active(driver, CSS) is False


def test_is_active_multiple_matches_one_active():
    driver = _FakeDriver({CSS: [_FakeElement(active=False), _FakeElement(active=True)]})
    assert vsg._is_active(driver, CSS) is True


def test_is_active_multiple_matches_none_active():
    driver = _FakeDriver({CSS: [_FakeElement(active=False), _FakeElement(active=False)]})
    assert vsg._is_active(driver, CSS) is False


def test_is_active_no_match_returns_none():
    driver = _FakeDriver({})
    assert vsg._is_active(driver, CSS) is None


def test_is_active_query_exception_returns_none():
    driver = _FakeDriver(raise_on_query=True)
    assert vsg._is_active(driver, CSS) is None


def test_is_active_all_elements_unreadable_returns_none():
    """A stale element never gets confused with a confirmed-inactive
    one -- if NOTHING could be read, the honest answer is "unknown"."""
    driver = _FakeDriver({CSS: [
        _FakeElement(raise_on_read=True), _FakeElement(raise_on_read=True),
    ]})
    assert vsg._is_active(driver, CSS) is None


def test_is_active_skips_unreadable_element_but_still_finds_active_sibling():
    """One stale element must never hide a genuinely active sibling —
    the sweep continues past it instead of aborting."""
    driver = _FakeDriver({CSS: [
        _FakeElement(raise_on_read=True), _FakeElement(active=True),
    ]})
    assert vsg._is_active(driver, CSS) is True


# ── _click_and_wait_inactive ─────────────────────────────────────────────────
def test_click_and_wait_inactive_single_active_match():
    """The only case ever exercised before this fix: one active element
    gets clicked and confirmed inactive -- byte-for-byte the original
    behavior, just expressed as a loop of one."""
    el = _FakeElement(active=True)
    driver = _FakeDriver({CSS: [el]})

    assert vsg._click_and_wait_inactive(driver, CSS) is True
    assert el.click_count == 1
    assert el.active is False


def test_click_and_wait_inactive_multiple_matches_one_active():
    """THE fix: with two matches and only one active, the inactive
    sibling must NEVER be clicked (that would turn it ON) -- only the
    active one is clicked, and both end up inactive."""
    inactive_el = _FakeElement(active=False)
    active_el = _FakeElement(active=True)
    driver = _FakeDriver({CSS: [inactive_el, active_el]})

    assert vsg._click_and_wait_inactive(driver, CSS) is True
    assert inactive_el.click_count == 0
    assert active_el.click_count == 1
    assert inactive_el.active is False
    assert active_el.active is False


def test_click_and_wait_inactive_multiple_matches_several_active():
    """Two matches, both active -- both must be clicked and confirmed
    inactive; a single-element check would previously have missed the
    second one entirely."""
    el1 = _FakeElement(active=True)
    el2 = _FakeElement(active=True)
    driver = _FakeDriver({CSS: [el1, el2]})

    assert vsg._click_and_wait_inactive(driver, CSS) is True
    assert el1.click_count == 1
    assert el2.click_count == 1
    assert el1.active is False
    assert el2.active is False


def test_click_and_wait_inactive_no_match_returns_false():
    driver = _FakeDriver({})
    assert vsg._click_and_wait_inactive(driver, CSS) is False


def test_click_and_wait_inactive_query_exception_returns_false():
    driver = _FakeDriver(raise_on_query=True)
    assert vsg._click_and_wait_inactive(driver, CSS) is False


def test_click_and_wait_inactive_click_exception_on_one_element_still_resets_the_rest(monkeypatch):
    """A click that raises on one element (e.g. it went stale mid-sweep)
    must not abort resetting the others."""
    # The raising element never confirms inactive, so the poll loop
    # below runs to its real wall-clock deadline (time.monotonic()-bound,
    # not sleep-call-count-bound) before giving up -- shrink it so this
    # test doesn't burn the full real _FLIP_TIMEOUT_S.
    monkeypatch.setattr(vsg, "_FLIP_TIMEOUT_S", 0.05)

    class _RaisingClickElement(_FakeElement):
        def click(self):
            raise PlaywrightError("detached mid-click")

    raising_el = _RaisingClickElement(active=True)
    normal_el = _FakeElement(active=True)
    driver = _FakeDriver({CSS: [raising_el, normal_el]})

    # The raising element never confirms inactive, so the overall result
    # is False (state never fully settles) -- but the normal element must
    # still have been clicked and reset.
    assert vsg._click_and_wait_inactive(driver, CSS) is False
    assert normal_el.click_count == 1
    assert normal_el.active is False


def test_click_and_wait_inactive_gives_up_when_state_never_settles(monkeypatch):
    """A toggle that never actually flips (e.g. a genuinely stuck
    control) must not hang forever -- bounded by _FLIP_TIMEOUT_S."""
    monkeypatch.setattr(vsg, "_FLIP_TIMEOUT_S", 0.05)

    class _StuckElement(_FakeElement):
        def click(self):
            self.click_count += 1
            # never actually flips `active`

    el = _StuckElement(active=True)
    driver = _FakeDriver({CSS: [el]})

    assert vsg._click_and_wait_inactive(driver, CSS) is False
    assert el.click_count == 1


# ── reset_active_toggles() end-to-end ────────────────────────────────────────
def _component(kind="doors", matched_css=CSS):
    return Component(
        kind=kind, source="pattern", confidence=0.9, label=kind.upper(),
        selectors={"matched": matched_css},
    )


def test_reset_active_toggles_single_match_end_to_end():
    el = _FakeElement(active=True)
    driver = _FakeDriver({CSS: [el]})
    blueprint = WebsiteBlueprint(components=[_component()])

    results = vsg.reset_active_toggles(driver, blueprint)

    assert results == [{"kind": "doors", "label": "DOORS", "restored": True}]
    assert el.active is False


def test_reset_active_toggles_multiple_matches_one_active_end_to_end():
    inactive_el = _FakeElement(active=False)
    active_el = _FakeElement(active=True)
    driver = _FakeDriver({CSS: [inactive_el, active_el]})
    blueprint = WebsiteBlueprint(components=[_component()])

    results = vsg.reset_active_toggles(driver, blueprint)

    assert results == [{"kind": "doors", "label": "DOORS", "restored": True}]
    assert inactive_el.click_count == 0
    assert active_el.active is False


def test_reset_active_toggles_nothing_active_is_a_no_op():
    driver = _FakeDriver({CSS: [_FakeElement(active=False), _FakeElement(active=False)]})
    blueprint = WebsiteBlueprint(components=[_component()])

    assert vsg.reset_active_toggles(driver, blueprint) == []


def test_reset_active_toggles_no_components_is_a_no_op():
    driver = _FakeDriver({})
    assert vsg.reset_active_toggles(driver, WebsiteBlueprint(components=[])) == []
    assert vsg.reset_active_toggles(driver, None) == []
