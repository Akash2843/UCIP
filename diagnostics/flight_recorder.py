"""
diagnostics/flight_recorder.py — UCIP Flight Recorder.

Optional, off-by-default diagnostic capture: whenever a check fails (or,
once richer hooks exist, reports low confidence / is inconclusive / is an
unclassified component), this module pulls together a self-contained
evidence snapshot — screenshot, DOM, console, network, mutation summary,
performance data, plus whatever engine context (blueprint, capability
matrix, runtime API inventory, verification timeline) a caller chooses to
attach — so a future failure is explainable from the snapshot alone,
without re-running the site.

Design reference: docs/FLIGHT_RECORDER_DESIGN.md.

Hard guarantees:
  * Disabled by default (config.json "flight_recorder.enabled": false).
    When disabled, maybe_capture() costs one boolean check and returns.
  * Never raises into a caller, never changes a pass/fail outcome, never
    adds unbounded latency (bounded capture-time budget, best-effort
    per-capturer isolation).
  * Manufacturer/selector-neutral — every capturer uses generic
    WebDriver/JS/Performance APIs; the only configurator-specific input
    is an *optional* selector a caller may attach, never inferred here.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, Optional

from config.settings import Settings
from diagnostics import storage
from diagnostics.capture.base import run_capturer
from diagnostics.capture import (
    screenshot_capture,
    dom_capture,
    console_capture,
    network_capture,
    performance_capture,
    mutation_capture,
    element_state_capture,
    context_capture,
)

# capture-key -> (config toggle name, module, needs_driver)
_CAPTURERS = [
    ("screenshot", screenshot_capture, True),
    ("dom", dom_capture, True),
    ("console", console_capture, True),
    ("network", network_capture, True),
    ("performance", performance_capture, True),
    ("mutation", mutation_capture, True),
    ("element_state", element_state_capture, True),
    # context_capture reads only event.extra_context — no driver required,
    # so it still runs (and is still useful) even when browser_id has no
    # registered driver.
    ("context", context_capture, False),
]


@dataclass
class TriggerEvent:
    """Plain-data description of "something worth possibly recording."
    Building one of these never captures anything by itself — only
    FlightRecorder.maybe_capture(event) decides that, based on config."""

    status: str                              # "FAIL" | "LOW_CONFIDENCE" | "INCONCLUSIVE" | "UNKNOWN_COMPONENT" | ...
    check_name: str
    reason: str = ""
    variant: str = ""
    module: str = ""
    browser_id: int = 0
    confidence: Optional[float] = None
    selector: Optional[str] = None
    extra_context: Dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
    driver: Optional[Any] = None             # optional direct reference, for call
                                              # sites (e.g. VerificationEngine) that
                                              # hold a driver but no browser_id —
                                              # takes priority over a registry lookup


class DriverRegistry:
    """Thread-safe browser_id -> live WebDriver map. Populated only when
    flight_recorder.enabled is true (see runner/browser_manager.py)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._drivers: Dict[int, Any] = {}

    def register(self, browser_id: int, driver: Any) -> None:
        with self._lock:
            self._drivers[browser_id] = driver

    def unregister(self, browser_id: int) -> None:
        with self._lock:
            self._drivers.pop(browser_id, None)

    def get(self, browser_id: int) -> Optional[Any]:
        with self._lock:
            return self._drivers.get(browser_id)


class FlightRecorder:
    """Process-wide singleton orchestrator."""

    _instance: Optional["FlightRecorder"] = None
    _class_lock = threading.Lock()

    def __new__(cls) -> "FlightRecorder":
        with cls._class_lock:
            if cls._instance is None:
                inst = super().__new__(cls)
                inst._initialized = False
                cls._instance = inst
        return cls._instance

    def __init__(self) -> None:
        if self._initialized:
            return
        self._initialized = True
        self.drivers = DriverRegistry()
        self._counts_lock = threading.Lock()
        self._run_count = 0
        self._per_check_count: Dict[str, int] = {}
        self._run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        self._swept = False

    # ── Config helpers ───────────────────────────────────────────────────
    @staticmethod
    def _cfg(key: str, default: Any) -> Any:
        return Settings().get(f"flight_recorder.{key}", default)

    @property
    def enabled(self) -> bool:
        return bool(self._cfg("enabled", False))

    # ── Log-hook entry point (wired from utils/logger.py's fail()) ──────
    def on_log_event(
        self, status: str, check: str, reason: str,
        variant: str, module: str, browser_id: int,
    ) -> None:
        """Fired from AutoLogger.fail() when self-wired. Builds a minimal
        TriggerEvent from what a log call can carry (no selector, no
        confidence, no engine context — those need a richer call site,
        not yet wired; see docs/FLIGHT_RECORDER_DESIGN.md §9/§13)."""
        event = TriggerEvent(
            status=status, check_name=check, reason=reason,
            variant=variant, module=module, browser_id=browser_id,
        )
        self.maybe_capture(event)

    # ── Public entry point ───────────────────────────────────────────────
    def maybe_capture(self, event: TriggerEvent) -> Optional[str]:
        """Returns the snapshot directory path if a capture was written,
        else None. Never raises."""
        try:
            if not self.enabled:
                return None
            self._maybe_sweep()
            if not self._should_trigger(event):
                return None
            if not self._within_limits(event):
                return None
            return str(self._capture(event))
        except Exception:
            return None

    # ── Trigger gating ───────────────────────────────────────────────────
    # Every status besides LOW_CONFIDENCE maps to one config toggle,
    # default-on, checked generically here — adding a new trigger type
    # elsewhere in the engine never requires touching this method again,
    # only registering its config key name below.
    _SIMPLE_TRIGGER_CONFIG_KEYS = {
        "FAIL": "on_fail",
        "INCONCLUSIVE": "on_inconclusive",
        "UNKNOWN_COMPONENT": "on_unknown_component",
        "UNSUPPORTED_COMPONENT": "on_unsupported_component",
        "DISCOVERY_ANOMALY": "on_discovery_anomaly",
        "PLUGIN_EXCEPTION": "on_plugin_exception",
        "RUNTIME_API_MISMATCH": "on_runtime_api_mismatch",
        "ADAPTER_FALLBACK": "on_adapter_fallback",
        "BLUEPRINT_MISMATCH": "on_blueprint_mismatch",
    }

    def _should_trigger(self, event: TriggerEvent) -> bool:
        if event.status == "LOW_CONFIDENCE":
            threshold = float(self._cfg("trigger.confidence_threshold", 0.5))
            return (
                bool(self._cfg("trigger.on_low_confidence", True))
                and event.confidence is not None
                and event.confidence < threshold
            )
        cfg_key = self._SIMPLE_TRIGGER_CONFIG_KEYS.get(event.status)
        if cfg_key:
            return bool(self._cfg(f"trigger.{cfg_key}", True))
        return False

    def _within_limits(self, event: TriggerEvent) -> bool:
        max_run = int(self._cfg("limits.max_snapshots_per_run", 50))
        max_check = int(self._cfg("limits.max_snapshots_per_check", 3))
        key = f"{event.variant}::{event.module}::{event.check_name}"
        with self._counts_lock:
            if self._run_count >= max_run:
                return False
            if self._per_check_count.get(key, 0) >= max_check:
                return False
            self._run_count += 1
            self._per_check_count[key] = self._per_check_count.get(key, 0) + 1
            return True

    def _maybe_sweep(self) -> None:
        if self._swept:
            return
        self._swept = True
        max_age = float(self._cfg("retention.max_age_hours", 72))
        try:
            storage.sweep_old_snapshots(max_age)
        except Exception:
            pass

    # ── Capture ───────────────────────────────────────────────────────────
    def _capture(self, event: TriggerEvent):
        out_dir = storage.new_snapshot_dir(
            self._run_id, event.variant, event.module, event.check_name
        )
        driver = event.driver if event.driver is not None else self.drivers.get(event.browser_id)
        budget_s = int(self._cfg("limits.capture_timeout_ms", 2000)) / 1000.0
        deadline = time.time() + budget_s

        manifest: Dict[str, Any] = {
            "run_id": self._run_id,
            "trigger": {
                "status": event.status,
                "check_name": event.check_name,
                "reason": event.reason,
                "variant": event.variant,
                "module": event.module,
                "browser_id": event.browser_id,
                "confidence": event.confidence,
                "selector": event.selector,
                "timestamp": event.timestamp,
            },
            "driver_available": driver is not None,
            "truncated": False,
            "captures": {},
        }

        for cap_key, mod, needs_driver in _CAPTURERS:
            if not bool(self._cfg(f"capture.{cap_key}", True)):
                manifest["captures"][cap_key] = {"name": cap_key, "ok": False, "skipped": "disabled in config"}
                continue
            if needs_driver and driver is None:
                manifest["captures"][cap_key] = {"name": cap_key, "ok": False, "skipped": "no driver registered for this browser_id"}
                continue
            if time.time() > deadline:
                manifest["truncated"] = True
                manifest["captures"][cap_key] = {"name": cap_key, "ok": False, "skipped": "capture time budget exceeded"}
                continue

            args = (driver, out_dir, event) if needs_driver else (None, out_dir, event)
            manifest["captures"][cap_key] = run_capturer(cap_key, mod.capture, *args)

        storage.write_json(out_dir / "manifest.json", manifest)
        storage.append_index(self._run_id, {
            "dir": out_dir.name,
            "status": event.status,
            "variant": event.variant,
            "module": event.module,
            "check_name": event.check_name,
            "timestamp": event.timestamp,
        })
        return out_dir


def get_recorder() -> FlightRecorder:
    return FlightRecorder()
