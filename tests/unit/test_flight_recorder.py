"""
tests/unit/test_flight_recorder.py — Flight Recorder core behavior.

No real browser: a small _FakePage stands in for Playwright's Page, and
diagnostics.storage is monkeypatched to write under tmp_path instead of
the real repo. Covers the guarantees the design promises:
  * disabled by default -> no-op, no files written
  * enabled + FAIL -> a snapshot is written with the expected captures
  * a broken capturer degrades only its own entry, never raises
  * per-check / per-run rate limits are enforced
  * disabled capture toggles are honored
"""
from __future__ import annotations

import json

import pytest

from config.settings import Settings
from diagnostics import storage
from diagnostics.flight_recorder import FlightRecorder, TriggerEvent


class _FakePage:
    """Minimal Playwright Page stand-in covering every primitive the
    capturers call: evaluate, content, screenshot, plus the push-based
    _ucip_console_log buffer console_capture.py reads directly (the same
    one runner/browser_manager.py's _attach_console_buffer populates in
    production)."""

    def __init__(self):
        self._ucip_console_log = [{"level": "SEVERE", "message": "boom"}]

    def content(self):
        return "<html><body><div class='x'>hi</div></body></html>"

    def screenshot(self, *, path=None, **kwargs):
        with open(path, "wb") as fh:
            fh.write(b"\x89PNG\r\n")

    def evaluate(self, script, arg=None):
        if "window.__ucip_fr_mutation_installed" in script:
            return True
        if "__ucip_fr_mutation_log" in script and "copy" in script:
            return []
        if "performance.getEntriesByType('resource')" in script:
            return {"total_count": 2, "recent": []}
        if "const out = { now: performance.now() }" in script:
            return {"now": 42.0}
        if "function summarize(node, depth)" in script:
            return {"tag": "body"}
        if "document.querySelector(selector)" in script:
            return None
        return None


@pytest.fixture(autouse=True)
def reset_recorder(tmp_path, monkeypatch):
    """Fresh FlightRecorder singleton + isolated snapshot directory for
    every test, and flight_recorder config reset to disabled afterward."""
    FlightRecorder._instance = None
    monkeypatch.setattr(storage, "snapshots_root", lambda: tmp_path)
    yield
    FlightRecorder._instance = None
    cfg = Settings()
    cfg._config.get("flight_recorder", {})["enabled"] = False


def _enable(**overrides):
    cfg = Settings()
    block = dict(cfg.get("flight_recorder", {}))
    block["enabled"] = True
    block.update(overrides)
    cfg.set("flight_recorder", block)


def test_disabled_by_default_is_a_noop():
    recorder = FlightRecorder()
    assert recorder.enabled is False
    event = TriggerEvent(status="FAIL", check_name="DOORS OFF", variant="Zeta", module="doors")
    result = recorder.maybe_capture(event)
    assert result is None


def test_enabled_fail_writes_a_snapshot_with_expected_captures():
    _enable()
    recorder = FlightRecorder()
    recorder.drivers.register(1, _FakePage())

    event = TriggerEvent(
        status="FAIL", check_name="DOORS OFF", reason="stuck active",
        variant="Zeta Plus 7S", module="doors", browser_id=1,
    )
    snap_dir = recorder.maybe_capture(event)
    assert snap_dir is not None

    manifest = json.loads((__import__("pathlib").Path(snap_dir) / "manifest.json").read_text())
    assert manifest["trigger"]["check_name"] == "DOORS OFF"
    assert manifest["driver_available"] is True
    for key in ("screenshot", "dom", "console", "network", "performance", "mutation", "element_state", "context"):
        assert key in manifest["captures"], f"missing capturer entry: {key}"
        assert manifest["captures"][key]["ok"] is True, manifest["captures"][key]

    assert manifest["captures"]["console"]["detail"]["error_count"] == 1
    assert manifest["captures"]["element_state"]["detail"] == {"skipped": "no selector supplied in trigger event"}


def test_no_driver_registered_skips_driver_capturers_but_still_writes_manifest():
    _enable()
    recorder = FlightRecorder()
    # No driver registered for browser_id=1.
    event = TriggerEvent(status="FAIL", check_name="ORVM OFF", browser_id=1)
    snap_dir = recorder.maybe_capture(event)
    assert snap_dir is not None
    manifest = json.loads((__import__("pathlib").Path(snap_dir) / "manifest.json").read_text())
    assert manifest["driver_available"] is False
    assert manifest["captures"]["screenshot"]["ok"] is False
    assert "no driver" in manifest["captures"]["screenshot"]["skipped"]
    # context capturer needs no driver, so it still runs.
    assert manifest["captures"]["context"]["ok"] is True


def test_broken_capturer_is_isolated_and_never_raises(monkeypatch):
    _enable()
    recorder = FlightRecorder()

    class ExplodingDriver(_FakePage):
        def screenshot(self, *, path=None, **kwargs):
            raise RuntimeError("driver crashed")

    recorder.drivers.register(1, ExplodingDriver())
    event = TriggerEvent(status="FAIL", check_name="WHEELS OFF", browser_id=1)

    snap_dir = recorder.maybe_capture(event)  # must not raise
    assert snap_dir is not None
    manifest = json.loads((__import__("pathlib").Path(snap_dir) / "manifest.json").read_text())
    # ScreenshotCapture (reused as-is) already swallows the driver's own
    # exception internally and returns None; our capturer surfaces that as
    # its own error rather than a raised exception reaching the recorder.
    assert manifest["captures"]["screenshot"]["ok"] is False
    assert "no file" in manifest["captures"]["screenshot"]["error"]
    # Everything else still captured fine.
    assert manifest["captures"]["console"]["ok"] is True


def test_per_check_rate_limit_is_enforced():
    _enable(limits={"max_snapshots_per_run": 50, "max_snapshots_per_check": 2,
                     "capture_timeout_ms": 2000, "max_dom_bytes": 2_000_000})
    recorder = FlightRecorder()
    recorder.drivers.register(1, _FakePage())

    results = []
    for _ in range(4):
        event = TriggerEvent(status="FAIL", check_name="DOORS OFF", variant="V", module="doors", browser_id=1)
        results.append(recorder.maybe_capture(event))

    assert results[:2] == [r for r in results[:2] if r is not None]
    assert results[2] is None
    assert results[3] is None


def test_capture_toggle_disables_a_specific_capturer():
    _enable(capture={"dom": False, "screenshot": True, "console": True, "network": True,
                      "mutation": True, "element_state": True, "performance": True, "context": True})
    recorder = FlightRecorder()
    recorder.drivers.register(1, _FakePage())
    event = TriggerEvent(status="FAIL", check_name="X", browser_id=1)
    snap_dir = recorder.maybe_capture(event)
    manifest = json.loads((__import__("pathlib").Path(snap_dir) / "manifest.json").read_text())
    assert manifest["captures"]["dom"]["ok"] is False
    assert manifest["captures"]["dom"]["skipped"] == "disabled in config"
    assert manifest["captures"]["screenshot"]["ok"] is True


def test_only_fail_trigger_is_wired_today_low_confidence_is_a_noop_until_richer_hook_exists():
    """LOW_CONFIDENCE/INCONCLUSIVE/UNKNOWN_COMPONENT triggers are supported
    by _should_trigger, but nothing in the current two-hook footprint
    (utils/logger.py + runner/browser_manager.py) can produce one yet —
    see docs/FLIGHT_RECORDER_DESIGN.md §9. This just documents that the
    gating logic itself is correct and ready for that future call site."""
    _enable()
    recorder = FlightRecorder()
    recorder.drivers.register(1, _FakePage())

    low_conf_event = TriggerEvent(status="LOW_CONFIDENCE", check_name="Y", browser_id=1, confidence=0.2)
    assert recorder.maybe_capture(low_conf_event) is not None

    high_conf_event = TriggerEvent(status="LOW_CONFIDENCE", check_name="Z", browser_id=1, confidence=0.9)
    assert recorder.maybe_capture(high_conf_event) is None
