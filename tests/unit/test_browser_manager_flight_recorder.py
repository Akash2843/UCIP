"""
tests/unit/test_browser_manager_flight_recorder.py — the other additive
hook from docs/FLIGHT_RECORDER_DESIGN.md §9: BrowserManager registers/
unregisters each driver with the Flight Recorder's DriverRegistry, only
when flight_recorder.enabled is true, with zero effect otherwise.

Calls _register_flight_recorder/_unregister_flight_recorder directly so
no real Chrome process is ever spawned.
"""
from __future__ import annotations

import pytest

from config.settings import Settings
from diagnostics.flight_recorder import FlightRecorder
from runner.browser_manager import BrowserManager


class FakeLogger:
    def info(self, *a, **k): pass
    def warning(self, *a, **k): pass


class FakeDriver:
    pass


@pytest.fixture(autouse=True)
def reset_recorder():
    FlightRecorder._instance = None
    yield
    Settings().set("flight_recorder.enabled", False)
    FlightRecorder._instance = None


def test_register_is_noop_when_disabled():
    Settings().set("flight_recorder.enabled", False)
    bm = BrowserManager(FakeLogger())
    driver = FakeDriver()

    bm._register_flight_recorder(driver, 7)

    assert FlightRecorder().drivers.get(7) is None


def test_register_and_unregister_when_enabled():
    Settings().set("flight_recorder.enabled", True)
    bm = BrowserManager(FakeLogger())
    driver = FakeDriver()

    bm._register_flight_recorder(driver, 7)
    assert FlightRecorder().drivers.get(7) is driver

    bm._unregister_flight_recorder(7)
    assert FlightRecorder().drivers.get(7) is None
