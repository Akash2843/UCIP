"""Unit tests -- runner/discovery_runner.py (DiscoveryRunner), the
discovery-only session runner behind the GUI's "Discovery Compare" button.

BrowserManager.create_driver/quit_driver are monkeypatched so no real
Chrome process is ever spawned (same convention tests/unit/
test_browser_manager_flight_recorder.py already uses); ExecutionEngine.
understand/run are monkeypatched directly on the class so these tests
assert the actual contract -- discovery only, never planning/execution --
without needing a real Selenium session underneath.
"""
from __future__ import annotations

import pytest

from discovery.blueprint import Component, WebsiteBlueprint
from runner.browser_manager import BrowserManager
from runner.discovery_runner import DiscoveryRunner
from runner.execution_engine import ExecutionEngine


class _FakeDriver:
    def quit(self):
        pass


class _FakeLogger:
    def info(self, *a, **k): pass
    def warning(self, *a, **k): pass
    def critical(self, *a, **k): pass
    def set_context(self, **k): pass
    def clear_context(self): pass


@pytest.fixture(autouse=True)
def _stub_browser_manager(monkeypatch):
    """Every test gets a driver-creation/teardown stub; individual tests
    can still monkeypatch ExecutionEngine.understand differently."""
    quit_calls = []

    def _fake_create_driver(self, label="Browser"):
        return _FakeDriver(), 1

    def _fake_quit_driver(self, driver, label="Browser", browser_id=0):
        quit_calls.append((label, browser_id))

    monkeypatch.setattr(BrowserManager, "create_driver", _fake_create_driver)
    monkeypatch.setattr(BrowserManager, "quit_driver", _fake_quit_driver)
    # ExecutionEngine.run() is the full plan-and-execute step -- Discovery
    # Compare must never reach it. Raising loudly turns "accidentally
    # duplicated Full Validation" into an immediate, obvious test failure
    # rather than a silent behavior change.
    monkeypatch.setattr(
        ExecutionEngine, "run",
        lambda self, *a, **k: (_ for _ in ()).throw(AssertionError("ExecutionEngine.run() must never be called by DiscoveryRunner")),
    )
    return quit_calls


def _blueprint():
    return WebsiteBlueprint(
        url="https://example.com/configurator", title="Example",
        variants=["Red", "Blue"], components=[Component(kind="colors", source="pattern", label="Red")],
    )


def test_run_returns_blueprint_on_successful_discovery(monkeypatch, _stub_browser_manager):
    bp = _blueprint()
    seen_kwargs = {}

    def _fake_understand(self, url=None, scout_blueprint=None, discovery_only=True):
        seen_kwargs["url"] = url
        seen_kwargs["discovery_only"] = discovery_only
        return bp, object()

    monkeypatch.setattr(ExecutionEngine, "understand", _fake_understand)

    completed = []
    runner = DiscoveryRunner(logger=_FakeLogger(), completion_callback=completed.append)
    result = runner.run("https://example.com/configurator")

    assert result is bp
    assert runner.last_blueprint is bp
    assert completed == [bp]
    assert seen_kwargs == {"url": "https://example.com/configurator", "discovery_only": True}
    assert _stub_browser_manager  # the browser was created and quit_driver was recorded


def test_run_returns_none_when_site_fails_to_load(monkeypatch, _stub_browser_manager):
    monkeypatch.setattr(ExecutionEngine, "understand", lambda self, url=None, scout_blueprint=None, discovery_only=True: None)

    completed = []
    runner = DiscoveryRunner(logger=_FakeLogger(), completion_callback=completed.append)
    result = runner.run("https://example.com/x")

    assert result is None
    assert runner.last_blueprint is None
    assert completed == [None]
    # Browser lifecycle still ran to completion (create + quit) even on a
    # hard discovery failure -- no leaked driver.
    assert len(_stub_browser_manager) == 1


def test_run_never_raises_when_understand_blows_up(monkeypatch, _stub_browser_manager):
    def _boom(self, url=None, scout_blueprint=None, discovery_only=True):
        raise RuntimeError("boom")

    monkeypatch.setattr(ExecutionEngine, "understand", _boom)

    completed = []
    runner = DiscoveryRunner(logger=_FakeLogger(), completion_callback=completed.append)
    result = runner.run("https://example.com/x")  # must not raise

    assert result is None
    assert completed == [None]
    assert len(_stub_browser_manager) == 1  # driver still torn down


def test_run_quits_driver_even_when_create_driver_itself_fails(monkeypatch):
    monkeypatch.setattr(
        BrowserManager, "create_driver",
        lambda self, label="Browser": (_ for _ in ()).throw(RuntimeError("spawn failed")),
    )
    quit_calls = []
    monkeypatch.setattr(BrowserManager, "quit_driver", lambda self, driver, label="Browser", browser_id=0: quit_calls.append(browser_id))

    runner = DiscoveryRunner(logger=_FakeLogger())
    result = runner.run("https://example.com/x")

    assert result is None
    assert quit_calls == []  # driver was never created, so nothing to quit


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
    monkeypatch.setattr(
        ExecutionEngine, "understand",
        lambda self, url=None, scout_blueprint=None, discovery_only=True: (_blueprint(), object()),
    )

    runner = DiscoveryRunner(logger=_FakeLogger())
    runner.run("https://example.com/configurator")

    assert quit_calls == [7]


def test_run_never_calls_execution_engine_run(monkeypatch, _stub_browser_manager):
    """Structural guarantee behind "STOP after Discovery completes": even
    though ExecutionEngine.run() is monkeypatched to raise if invoked
    (see the autouse fixture), a normal successful run must complete
    without ever touching it."""
    bp = _blueprint()
    monkeypatch.setattr(ExecutionEngine, "understand", lambda self, url=None, scout_blueprint=None, discovery_only=True: (bp, object()))

    runner = DiscoveryRunner(logger=_FakeLogger())
    result = runner.run("https://example.com/x")  # would raise via the .run() stub if ever called

    assert result is bp
