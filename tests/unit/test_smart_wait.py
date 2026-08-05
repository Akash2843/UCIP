"""Unit tests — utils/waits.py SmartWait (Smart Wait Engine)."""
import time

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from utils.waits import SmartWait

from tests.conftest import FakePlaywrightPage, FakePlaywrightElement


def _sequence_page(counts):
    """query_selector_all returns len == next value from `counts` (last repeats)."""
    seq = list(counts)

    def _pop():
        return seq.pop(0) if len(seq) > 1 else seq[0]

    page = FakePlaywrightPage()
    page.query_selector_all = lambda sel: [FakePlaywrightElement()] * _pop()
    return page


def test_for_stable_count_waits_for_growth_to_stop():
    page = _sequence_page([1, 3, 5, 5, 5])
    wait = SmartWait(page, timeout=5)
    count = wait.for_stable_count(".card", poll_interval=0.01, stable_checks=2)
    assert count == 5


def test_for_stable_count_timeout_returns_last_seen_never_raises():
    # Count keeps changing forever — must return the last observed count
    page = FakePlaywrightPage()
    state = {"n": 0}

    def _grow(sel):
        state["n"] += 1
        return [FakePlaywrightElement()] * state["n"]

    page.query_selector_all = _grow
    wait = SmartWait(page, timeout=5)
    count = wait.for_stable_count(".card", poll_interval=0.01,
                                  stable_checks=3, timeout=0.15)
    assert count >= 1  # last seen, not an exception


def test_for_react_settle_settles_on_stable_node_count():
    seq = [10, 40, 80, 80, 80, 80]

    def _router(script, arg=None):
        return seq.pop(0) if len(seq) > 1 else seq[0]

    wait = SmartWait(FakePlaywrightPage(script_router=_router), timeout=5)
    count = wait.for_react_settle(poll_interval=0.01, stable_checks=3)
    assert count == 80


def test_for_react_settle_survives_script_errors():
    def _boom(script, arg=None):
        raise RuntimeError("execution context destroyed")

    wait = SmartWait(FakePlaywrightPage(script_router=_boom), timeout=5)
    count = wait.for_react_settle(timeout=0.1, poll_interval=0.01)
    assert count == 0  # never raises


def test_for_canvas_stable_true_when_frames_stop_changing():
    seq = [[100], [200], [300], [300], [300]]

    def _router(script, arg=None):
        return seq.pop(0) if len(seq) > 1 else seq[0]

    wait = SmartWait(FakePlaywrightPage(script_router=_router), timeout=5)
    assert wait.for_canvas_stable(poll_interval=0.01, stable_checks=2) is True


def test_for_canvas_stable_false_when_no_canvas():
    wait = SmartWait(FakePlaywrightPage(script_router=lambda s, arg=None: []), timeout=5)
    assert wait.for_canvas_stable(timeout=1) is False


def test_for_canvas_stable_false_when_never_stabilises():
    state = {"n": 0}

    def _router(script, arg=None):
        state["n"] += 1
        return [state["n"]]

    wait = SmartWait(FakePlaywrightPage(script_router=_router), timeout=5)
    assert wait.for_canvas_stable(timeout=0.1, poll_interval=0.01) is False


def test_for_page_ready_returns_true_when_load_state_reached():
    # Playwright's wait_for_load_state is event-based, not a JS-readyState
    # poll like the Selenium version — the fake's default no-op router
    # simulates the load event already having fired.
    wait = SmartWait(FakePlaywrightPage(), timeout=5)
    assert wait.for_page_ready(timeout=2) is True


def test_for_page_ready_raises_on_timeout():
    def _never_ready():
        raise PlaywrightTimeoutError("load state timeout")

    page = FakePlaywrightPage(load_state_router=_never_ready)
    wait = SmartWait(page, timeout=1)
    with pytest.raises(PlaywrightTimeoutError):
        wait.for_page_ready(timeout=1)


def test_for_full_stable_state_composes_and_never_raises():
    def _router(script, arg=None):
        if "getElementsByTagName" in script:
            return 42
        if "toDataURL" in script:
            return [7]  # canvas signature
        if "getEntriesByType" in script:
            return 10  # network-idle resource count
        return None

    wait = SmartWait(FakePlaywrightPage(script_router=_router), timeout=3)
    t0 = time.monotonic()
    assert wait.for_full_stable_state(timeout=3) is True
    assert time.monotonic() - t0 < 3.5


# ── Stop-button fix (2026-08) ────────────────────────────────────────────────
# Root cause: every polling wait here (`while time.time() < deadline: ...;
# time.sleep(...)`) was previously deaf to a Stop click for its entire
# timeout window — commonly 10-60s, several stacked per module via
# for_full_stable_state(). These tests lock the fix: an optional
# should_stop() callable, when supplied, is polled inside the loop and the
# wait returns/raises early exactly as it would on a natural timeout.
def test_for_element_count_stops_early_when_should_stop_becomes_true():
    page = FakePlaywrightPage()
    page.query_selector_all = lambda sel: []   # condition never satisfied

    calls = {"n": 0}

    def should_stop():
        calls["n"] += 1
        return calls["n"] >= 2   # true on the second poll

    wait = SmartWait(page, timeout=30, should_stop=should_stop)
    t0 = time.monotonic()
    with pytest.raises(PlaywrightTimeoutError):
        wait.for_element_count(".card", min_count=1, timeout=30)
    # Stopped almost immediately, nowhere near the 30s timeout budget.
    assert time.monotonic() - t0 < 2.0


def test_for_stable_count_stops_early_and_returns_last_seen():
    page = FakePlaywrightPage()
    page.query_selector_all = lambda sel: [FakePlaywrightElement()]

    wait = SmartWait(page, timeout=30, should_stop=lambda: True)
    t0 = time.monotonic()
    count = wait.for_stable_count(".card", poll_interval=0.01, timeout=30)
    assert time.monotonic() - t0 < 2.0
    assert count >= 0   # never raises, same contract as a natural timeout


def test_for_react_settle_stops_early():
    wait = SmartWait(
        FakePlaywrightPage(script_router=lambda s, arg=None: 5),
        timeout=30, should_stop=lambda: True,
    )
    t0 = time.monotonic()
    wait.for_react_settle(timeout=30, poll_interval=0.01)
    assert time.monotonic() - t0 < 2.0


def test_for_canvas_stable_stops_early():
    wait = SmartWait(
        FakePlaywrightPage(script_router=lambda s, arg=None: [123]),
        timeout=30, should_stop=lambda: True,
    )
    t0 = time.monotonic()
    assert wait.for_canvas_stable(timeout=30, poll_interval=0.01) is False
    assert time.monotonic() - t0 < 2.0


def test_for_network_idle_stops_early():
    wait = SmartWait(
        FakePlaywrightPage(script_router=lambda s, arg=None: 5),
        timeout=30, should_stop=lambda: True,
    )
    t0 = time.monotonic()
    assert wait.for_network_idle(timeout=30, poll_interval=0.01) is False
    assert time.monotonic() - t0 < 2.0


def test_should_stop_false_never_interferes():
    page = _sequence_page([1, 3, 5, 5, 5])
    wait = SmartWait(page, timeout=5, should_stop=lambda: False)
    count = wait.for_stable_count(".card", poll_interval=0.01, stable_checks=2)
    assert count == 5


def test_without_should_stop_is_unaffected():
    """Omitting should_stop (every pre-existing caller) must behave
    byte-for-byte as before this fix — purely additive, opt-in parameter."""
    page = _sequence_page([1, 3, 5, 5, 5])
    wait = SmartWait(page, timeout=5)
    count = wait.for_stable_count(".card", poll_interval=0.01, stable_checks=2)
    assert count == 5
