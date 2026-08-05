"""Unit tests -- runner/test_runner.py (TestRunner), the single-browser
sequential runner behind the GUI's "Full Validation" button.

BrowserManager.create_driver/quit_driver are monkeypatched so no real
Chrome process is ever spawned (same convention tests/unit/
test_discovery_runner.py already uses); ExecutionEngine.run is
monkeypatched directly on the class so these tests assert the actual
contract without needing a real Playwright session underneath.
"""
from __future__ import annotations

import pytest

from runner.browser_manager import BrowserManager
from runner.execution_engine import ExecutionEngine
from runner.test_runner import TestRunner


class _FakeDriver:
    pass


class _FakeLogger:
    def info(self, *a, **k): pass
    def warning(self, *a, **k): pass
    def critical(self, *a, **k): pass
    def section(self, *a, **k): pass
    def set_context(self, **k): pass
    def clear_context(self): pass


@pytest.fixture(autouse=True)
def _stub_browser_manager(monkeypatch):
    """Every test gets a driver-creation/teardown stub returning
    browser_id=1 -- individual tests that need to prove the real id is
    threaded through (not a hardcoded 1) override create_driver with a
    different id."""
    quit_calls = []

    def _fake_create_driver(self, label="Browser"):
        return _FakeDriver(), 1

    def _fake_quit_driver(self, driver, label="Browser", browser_id=0):
        quit_calls.append((label, browser_id))

    monkeypatch.setattr(BrowserManager, "create_driver", _fake_create_driver)
    monkeypatch.setattr(BrowserManager, "quit_driver", _fake_quit_driver)
    monkeypatch.setattr(ExecutionEngine, "run", lambda self, url=None: [])
    return quit_calls


# ── High Priority (Medium) — hardcoded browser_id ────────────────────────────
def test_quit_driver_receives_the_real_browser_id_not_a_hardcoded_one(monkeypatch):
    """THE fix: create_driver() returning a browser_id other than 1 (e.g.
    because another BrowserManager instance in this process already
    advanced the shared, class-level counter) must reach quit_driver()
    unchanged -- a hardcoded literal would silently pass 1 instead,
    causing quit_driver() to look up the wrong _sessions key and leak
    the real browser (proven separately, live, against the real
    BrowserManager.quit_driver during investigation)."""
    quit_calls = []
    monkeypatch.setattr(
        BrowserManager, "create_driver",
        lambda self, label="Browser": (_FakeDriver(), 7),
    )
    monkeypatch.setattr(
        BrowserManager, "quit_driver",
        lambda self, driver, label="Browser", browser_id=0: quit_calls.append(browser_id),
    )

    runner = TestRunner(logger=_FakeLogger())
    runner.run("https://example.com/configurator")

    assert quit_calls == [7]


def test_quit_driver_receives_id_one_in_the_ordinary_single_browser_case(_stub_browser_manager):
    """The common, only-ever-exercised-until-now case: a lone TestRunner
    resets the counter then creates exactly one browser, so the real id
    is 1 -- confirms the fix is behavior-preserving here, not just
    correct in the exotic case above."""
    runner = TestRunner(logger=_FakeLogger())
    runner.run("https://example.com/configurator")

    assert _stub_browser_manager == [("SingleBrowser", 1)]


def test_run_quits_driver_even_when_create_driver_itself_fails(monkeypatch):
    monkeypatch.setattr(
        BrowserManager, "create_driver",
        lambda self, label="Browser": (_ for _ in ()).throw(RuntimeError("spawn failed")),
    )
    quit_calls = []
    monkeypatch.setattr(
        BrowserManager, "quit_driver",
        lambda self, driver, label="Browser", browser_id=0: quit_calls.append(browser_id),
    )

    runner = TestRunner(logger=_FakeLogger())
    result = runner.run("https://example.com/x")

    assert result == []
    assert quit_calls == []  # driver was never created, so nothing to quit


def test_run_never_raises_when_engine_run_blows_up(monkeypatch, _stub_browser_manager):
    monkeypatch.setattr(
        ExecutionEngine, "run",
        lambda self, url=None: (_ for _ in ()).throw(RuntimeError("boom")),
    )

    runner = TestRunner(logger=_FakeLogger())
    result = runner.run("https://example.com/x")   # must not raise

    assert result == []
    assert _stub_browser_manager == [("SingleBrowser", 1)]   # driver still torn down


# ── Stop-before-engine-exists race (GUI Stop button bug fix, 2026-08) ────────
def test_stop_called_before_engine_exists_is_still_honored(monkeypatch, _stub_browser_manager):
    """THE root cause of "clicking Stop does not stop the running
    validation": self._engine is None until run() gets past
    BrowserManager.create_driver() (a real launch delay), and the old
    stop() body was `if self._engine: self._engine.stop()` -- a stop()
    call arriving in that window found self._engine still None, set
    nothing anywhere, and was silently and permanently lost; the engine
    constructed moments later had no way to know a stop had ever been
    requested and ran to completion regardless. The fix (mirrors
    ParallelRunner's own shared stop_event) creates self._stop_event in
    __init__, before self._engine exists, and hands that SAME Event to
    ExecutionEngine's constructor -- so a stop() this early still results
    in an engine that sees _should_stop() == True from the moment it's
    constructed, before run() ever starts iterating variants."""
    seen_should_stop = []

    def _fake_engine_run(self, url=None):
        seen_should_stop.append(self._should_stop())
        return []

    monkeypatch.setattr(ExecutionEngine, "run", _fake_engine_run)

    runner = TestRunner(logger=_FakeLogger())
    assert runner._engine is None

    runner.stop()   # requested before the engine even exists

    runner.run("https://example.com/configurator")

    assert seen_should_stop == [True]


def test_stop_called_after_engine_exists_still_works_as_before(monkeypatch, _stub_browser_manager):
    """Behavior-preserving: stop() called once self._engine already
    exists (the common case -- Stop clicked mid-run) must keep working
    exactly as it always did."""
    engine_ref = {}

    def _fake_engine_run(self, url=None):
        engine_ref["engine"] = self
        assert self._should_stop() is False
        return []

    monkeypatch.setattr(ExecutionEngine, "run", _fake_engine_run)

    runner = TestRunner(logger=_FakeLogger())
    runner.run("https://example.com/configurator")

    runner.stop()

    assert engine_ref["engine"]._should_stop() is True
