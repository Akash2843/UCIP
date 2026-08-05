"""
perf/engine.py — PerformanceEngine: the sequential Performance Monitor
execution engine (UCIP Performance Monitor V1 foundation).

Reuses existing page objects — the caller constructs them and supplies
bound methods as MeasuredFunction.action; this engine only provides the
sequential measurement harness around each call (time it, snapshot browser
telemetry, capture runtime state, aggregate network activity since the
previous measurement point). It never decides what to click.

Frozen boundary: this module must NEVER import engines.functional_outcome
(FOVE), plugins.validators.*, engines.verification / VerificationEngine, or
runner.execution_engine.ExecutionEngine, and must never assign a
PASS/FAIL/WARNING/SKIP verdict. Performance Monitor is observational only.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, List, Optional

from playwright.sync_api import Page

from perf.collectors import SnapshotContext
from perf.collectors.device import DeviceInfoCollector
from perf.collectors.dom import DomCollector
from perf.collectors.fps_frame import FpsFrameCollector
from perf.collectors.function_duration import FunctionDurationCollector
from perf.collectors.memory import MemoryCollector
from perf.collectors.network import NetworkCollector
from perf.collectors.renderer import RendererCollector
from perf.collectors.runtime import RuntimeCollector
from perf.progress import ProgressCallback, ProgressReporter
from perf.runtime_state import capture_runtime_state
from perf.schema import PerfFunctionRecord, PerfSessionResult, SCHEMA_VERSION
from perf.snapshot import read_browser_snapshot


@dataclass
class MeasuredFunction:
    """One unit of work for PerformanceEngine to time. `action` must be a
    zero-arg callable that performs exactly the same interaction an
    existing page object already exposes (e.g.
    `lambda: color_page.select_color('Red')`) — PerformanceEngine never
    decides what to click, only measures it."""

    variant: str
    module: str
    function: str
    action: Callable[[], Any]


class PerformanceEngine:
    """Sequential Performance Monitor engine. One instance per browser
    session/page."""

    def __init__(
        self,
        driver: Page,
        url: str,
        progress: Optional[ProgressCallback] = None,
    ) -> None:
        self._driver = driver
        self._url = url
        self._progress = ProgressReporter(progress)

        self._fps_collector = FpsFrameCollector()
        self._memory_collector = MemoryCollector()
        self._dom_collector = DomCollector()
        self._runtime_collector = RuntimeCollector()
        self._renderer_collector = RendererCollector()
        self._device_collector = DeviceInfoCollector()
        self._duration_collector = FunctionDurationCollector()
        self._network_collector = NetworkCollector()

        self._network_events: List[dict] = []
        self._wire_network_capture()

    # ------------------------------------------------------------------
    # Network capture (Playwright-native, no page.evaluate())
    # ------------------------------------------------------------------
    def _wire_network_capture(self) -> None:
        def _on_request(request):
            self._network_events.append({
                "method": request.method,
                "url": request.url,
                "resource_type": request.resource_type,
                "failed": False,
            })

        def _on_request_failed(request):
            self._network_events.append({
                "method": request.method,
                "url": request.url,
                "resource_type": request.resource_type,
                "failed": True,
            })

        self._driver.on("request", _on_request)
        self._driver.on("requestfailed", _on_request_failed)

    # ------------------------------------------------------------------
    # Execution
    # ------------------------------------------------------------------
    def run(self, functions: List[MeasuredFunction]) -> PerfSessionResult:
        """Execute every MeasuredFunction sequentially, producing one
        PerfFunctionRecord per function. Never raises out of a single
        function's action() — a failing action is recorded with
        record.error set and measurement continues for the remaining
        functions."""
        session_id = str(uuid.uuid4())
        started_at = time.time()
        records: List[PerfFunctionRecord] = []
        total = len(functions) or 1
        device_once: Optional[dict] = None

        for idx, fn in enumerate(functions):
            events_before = len(self._network_events)
            error: Optional[str] = None

            t0 = time.perf_counter()
            wall_started_at = time.time()
            try:
                fn.action()
            except Exception as exc:
                error = str(exc)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0

            browser_snapshot = read_browser_snapshot(self._driver)
            context = SnapshotContext(
                elapsed_ms=elapsed_ms,
                browser_snapshot=browser_snapshot,
                network_events=self._network_events[events_before:],
            )
            runtime_state = capture_runtime_state(self._driver, variant=fn.variant)

            duration = self._duration_collector.collect(context)
            fps = self._fps_collector.collect(context)
            memory = self._memory_collector.collect(context)
            dom = self._dom_collector.collect(context)
            runtime = self._runtime_collector.collect(context)
            renderer = self._renderer_collector.collect(context)
            device = self._device_collector.collect(context)
            network = self._network_collector.collect(context)

            if device_once is None and device is not None:
                device_once = device

            records.append(PerfFunctionRecord(
                schema_version=SCHEMA_VERSION,
                variant=fn.variant,
                module=fn.module,
                function=fn.function,
                started_at=wall_started_at,
                duration_ms=(duration or {}).get("duration_ms", elapsed_ms),
                runtime_state=runtime_state,
                fps=fps,
                memory=memory,
                dom=dom,
                runtime=runtime,
                renderer=renderer,
                network=network,
                device=device,
                error=error,
            ))

            self._progress.notify(fn.variant, fn.module, (idx + 1) / total * 100.0)

        ended_at = time.time()
        return PerfSessionResult(
            schema_version=SCHEMA_VERSION,
            session_id=session_id,
            url=self._url,
            started_at=started_at,
            ended_at=ended_at,
            records=records,
            device=device_once,
        )
