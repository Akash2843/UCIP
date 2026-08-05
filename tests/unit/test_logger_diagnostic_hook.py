"""
tests/unit/test_logger_diagnostic_hook.py — the one additive hook in
utils/logger.py (docs/FLIGHT_RECORDER_DESIGN.md §9): set_diagnostic_hook /
_emit_diagnostic / self-wiring via _wire_flight_recorder.

Uses a uniquely-named AutoLogger per test (it's a name-keyed singleton) so
these tests can't collide with the shared "UCIP" instance other tests or
the app itself use.
"""
from __future__ import annotations

import uuid

from config.settings import Settings
from utils.logger import AutoLogger


def _fresh_logger() -> AutoLogger:
    name = f"UCIP_TEST_{uuid.uuid4().hex[:8]}"
    return AutoLogger(name)


def test_fail_is_a_noop_toward_diagnostics_when_no_hook_registered():
    log = _fresh_logger()
    assert log._diagnostic_hook is None
    log.fail("some check", "some reason")  # must not raise


def test_fail_invokes_registered_diagnostic_hook_with_expected_args():
    log = _fresh_logger()
    calls = []
    log.set_diagnostic_hook(lambda *a: calls.append(a))

    log.fail("DOORS OFF", "stuck active", variant="Zeta", module="doors", browser_id=2)

    assert len(calls) == 1
    status, check, reason, variant, module, browser_id = calls[0]
    assert status == "FAIL"
    assert check == "DOORS OFF"
    assert reason == "stuck active"
    assert variant == "Zeta"
    assert module == "doors"
    assert browser_id == 2


def test_diagnostic_hook_exception_is_swallowed():
    log = _fresh_logger()

    def _boom(*a):
        raise RuntimeError("hook is broken")

    log.set_diagnostic_hook(_boom)
    log.fail("some check")  # must not raise despite the hook throwing


def test_self_wiring_is_a_noop_when_flight_recorder_disabled():
    cfg = Settings()
    cfg.set("flight_recorder.enabled", False)
    log = _fresh_logger()
    assert log._diagnostic_hook is None


def test_self_wiring_registers_flight_recorder_hook_when_enabled():
    from diagnostics.flight_recorder import FlightRecorder

    cfg = Settings()
    cfg.set("flight_recorder.enabled", True)
    try:
        FlightRecorder._instance = None
        log = _fresh_logger()
        assert log._diagnostic_hook is not None
    finally:
        cfg.set("flight_recorder.enabled", False)
        FlightRecorder._instance = None
