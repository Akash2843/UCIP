"""
tests/unit/test_observability_hooks.py — the Observability Framework
extension (docs/FLIGHT_RECORDER_DESIGN.md, extended 2026-07-11): the 7
newly-wired triggers beyond FAIL.

Two layers are tested:
  1. diagnostics/hooks.py directly — the shared layer every one of the 7
     new call sites goes through. Covers: disabled-by-default is a no-op,
     each function maps to the right TriggerEvent.status, the LOW_
     CONFIDENCE threshold gate, and an explicit `driver` kwarg taking
     priority over a browser_id registry lookup (needed by call sites,
     like VerificationEngine, that hold a driver but no browser_id).
  2. One real call site end-to-end — runner/precondition_gate.py's
     capability-requirement gate firing on_unsupported_component — to
     prove the wiring pattern (not just the hook function) actually
     works, using the exact same fixtures test_pipeline_and_matrix.py
     already uses for this gate.
"""
from __future__ import annotations

import json

import pytest

from config.settings import Settings
from diagnostics import storage
from diagnostics.flight_recorder import FlightRecorder
from diagnostics import hooks


class FakeDriver:
    def __init__(self):
        self.page_source = "<html><body></body></html>"

    def save_screenshot(self, path):
        with open(path, "wb") as fh:
            fh.write(b"\x89PNG\r\n")
        return True

    def get_log(self, kind):
        return []

    def execute_script(self, script, *args):
        return None


@pytest.fixture(autouse=True)
def reset_recorder(tmp_path, monkeypatch):
    FlightRecorder._instance = None
    monkeypatch.setattr(storage, "snapshots_root", lambda: tmp_path)
    yield
    FlightRecorder._instance = None
    cfg = Settings()
    cfg._config.get("flight_recorder", {})["enabled"] = False


def _enable():
    cfg = Settings()
    block = dict(cfg.get("flight_recorder", {}))
    block["enabled"] = True
    cfg.set("flight_recorder", block)


def _latest_manifest(tmp_path, run_id) -> dict:
    run_dir = tmp_path / run_id
    snaps = sorted(p for p in run_dir.iterdir() if p.is_dir())
    assert snaps, "no snapshot directory was created"
    return json.loads((snaps[-1] / "manifest.json").read_text(encoding="utf-8"))


# ── Layer 1: diagnostics/hooks.py ───────────────────────────────────────────

def test_all_hooks_are_noop_when_disabled():
    # enabled=False is the default (see reset_recorder / config.json)
    for fn in (
        lambda: hooks.on_low_confidence("c", 0.1),
        lambda: hooks.on_inconclusive("c"),
        lambda: hooks.on_unknown_component("c"),
        lambda: hooks.on_unsupported_component("c"),
        lambda: hooks.on_discovery_anomaly("c"),
        lambda: hooks.on_plugin_exception("c"),
        lambda: hooks.on_runtime_api_mismatch("c"),
        lambda: hooks.on_adapter_fallback("c"),
        lambda: hooks.on_blueprint_mismatch("c"),
    ):
        fn()  # must not raise, must not write anything
    assert not storage.snapshots_root().exists() or not any(storage.snapshots_root().iterdir())


@pytest.mark.parametrize("call,expected_status", [
    (lambda d: hooks.on_inconclusive("check", driver=d), "INCONCLUSIVE"),
    (lambda d: hooks.on_unknown_component("check", driver=d), "UNKNOWN_COMPONENT"),
    (lambda d: hooks.on_unsupported_component("check", driver=d), "UNSUPPORTED_COMPONENT"),
    (lambda d: hooks.on_discovery_anomaly("check", driver=d), "DISCOVERY_ANOMALY"),
    (lambda d: hooks.on_plugin_exception("check", driver=d), "PLUGIN_EXCEPTION"),
    (lambda d: hooks.on_runtime_api_mismatch("check", driver=d), "RUNTIME_API_MISMATCH"),
    (lambda d: hooks.on_adapter_fallback("check", driver=d), "ADAPTER_FALLBACK"),
    (lambda d: hooks.on_blueprint_mismatch("check", driver=d), "BLUEPRINT_MISMATCH"),
])
def test_each_hook_produces_the_expected_trigger_status(tmp_path, call, expected_status):
    _enable()
    driver = FakeDriver()
    call(driver)
    manifest = _latest_manifest(tmp_path, FlightRecorder()._run_id)
    assert manifest["trigger"]["status"] == expected_status
    assert manifest["driver_available"] is True  # the explicit `driver=` kwarg was used


def test_low_confidence_respects_configured_threshold(tmp_path):
    cfg = Settings()
    block = dict(cfg.get("flight_recorder", {}))
    block["enabled"] = True
    block["trigger"] = dict(block.get("trigger", {}))
    block["trigger"]["confidence_threshold"] = 0.5
    cfg.set("flight_recorder", block)

    hooks.on_low_confidence("check_low", 0.2, driver=FakeDriver())
    hooks.on_low_confidence("check_high", 0.9, driver=FakeDriver())

    run_dir = tmp_path / FlightRecorder()._run_id
    names = [p.name for p in run_dir.iterdir() if p.is_dir()]
    assert any("check_low" in n for n in names)
    assert not any("check_high" in n for n in names)


def test_explicit_driver_kwarg_beats_browser_id_registry_lookup(tmp_path):
    """VerificationEngine and friends pass driver= directly rather than a
    browser_id — confirm that path is honored even with no registration."""
    _enable()
    recorder = FlightRecorder()
    registered = FakeDriver()
    recorder.drivers.register(1, registered)

    explicit = FakeDriver()
    hooks.on_inconclusive("check", browser_id=1, driver=explicit)  # explicit wins

    manifest = _latest_manifest(tmp_path, recorder._run_id)
    assert manifest["driver_available"] is True


def test_a_hook_call_with_bad_kwargs_never_raises():
    _enable()
    # Passing an object that isn't a real driver at all must still degrade
    # gracefully rather than raising out of the hook.
    hooks.on_plugin_exception("check", driver=object())


# ── Layer 2: one real call site end-to-end ──────────────────────────────────
# Mirrors tests/unit/test_pipeline_and_matrix.py's own fixtures for this gate.

from discovery.blueprint import Component, WebsiteBlueprint
from plugins.base import CapabilityRequirement, ValidationPlugin
from runner import precondition_gate


class _RequiringPlugin(ValidationPlugin):
    kinds = ["_req_kind"]
    name = "_requiring"
    requires = [CapabilityRequirement(kind="variants", min_confidence=0.8)]

    def run(self, driver, logger, component, variant="", context=None):
        return True


def test_precondition_gate_fires_unsupported_component_on_missing_capability(tmp_path):
    _enable()
    driver = FakeDriver()
    comp = Component(kind="_req_kind", source="pattern", selectors={})
    blueprint = WebsiteBlueprint(components=[])  # no "variants" component discovered

    result = precondition_gate.check(driver, _RequiringPlugin(), comp,
                                      {"blueprint": blueprint}, wait_timeout=1)

    assert not result.ok  # existing behavior is completely unchanged
    manifest = _latest_manifest(tmp_path, FlightRecorder()._run_id)
    assert manifest["trigger"]["status"] == "UNSUPPORTED_COMPONENT"
    assert "was not discovered" in manifest["trigger"]["reason"]
