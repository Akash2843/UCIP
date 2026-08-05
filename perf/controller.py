"""
perf/controller.py — GUI-facing orchestration for the Performance Monitor
Version 1 Dashboard.

Bridges a GUI (gui/pages/performance_page.py) to the already-implemented,
unmodified Performance Engine/Foundation (perf.engine.PerformanceEngine) —
the same way gui/app.py bridges the Run page to runner.test_runner.
TestRunner / runner.parallel_runner.ParallelRunner: a background-thread
runner the GUI starts/stops and receives progress from. Entirely separate
from Validation Mode — never imports runner.execution_engine.
ExecutionEngine, engines.functional_outcome, plugins.validators, or
engines.verification.

"What to measure" is a small, FIXED walkthrough per discovered variant,
built entirely from existing, already-tested page-object entry points
(VariantPage.select_variant/confirm_selection, ColorPage.
validate_all_colors, EnvironmentPage.validate_all_environments, and each
toggle page's own .validate()) — no new interaction, discovery, or
validation logic is introduced here; their PASS/FAIL-flavored logging is
incidental output PerformanceEngine never reads — only the action running
and the surrounding measurement matter.

perf.engine.PerformanceEngine itself is used exactly as already
implemented and tested: this controller calls .run([one_function]) once
per measured function (rather than one big .run(all_functions) call)
purely so it has a checkpoint to honour Stop between functions, and so it
can compute TRUE session-wide progress itself (PerformanceEngine's own
internal (index+1)/total*100 is only meaningful across the list handed to
a single .run() call, which is always length 1 here). PerformanceEngine's
own progress parameter is therefore intentionally left None — this
controller is the sole place that invokes the shared ProgressCallback
toward the GUI, with a correctly-computed overall percentage.
"""
from __future__ import annotations

import threading
import time
import uuid
from typing import Callable, Dict, List, Optional

from config.settings import Settings
from pages.color_page import ColorPage
from pages.doors_page import DoorsPage
from pages.environment_page import EnvironmentPage
from pages.hotspots_page import HotspotsPage
from pages.launch_page import LaunchPage
from pages.lights_page import LightsPage
from pages.orvm_page import ORVMPage
from pages.variant_page import VariantPage
from pages.wheels_page import WheelsPage
from pages.windows_page import WindowsPage
from perf.engine import MeasuredFunction, PerformanceEngine
from perf.progress import ProgressCallback
from perf.schema import PerfFunctionRecord, PerfSessionResult, SCHEMA_VERSION
from runner.browser_manager import BrowserManager
from utils.logger import AutoLogger

# Number of MeasuredFunctions _build_measured_functions() produces per
# variant — kept as a module constant so callers/tests can size totals
# without hardcoding the number twice.
FUNCTIONS_PER_VARIANT = 9


def _build_measured_functions(pages: Dict[str, object], name: str) -> List[MeasuredFunction]:
    """The fixed, minimal per-variant walkthrough. Every action is exactly
    an existing page object's own top-level entry point — nothing here is
    a new interaction. Must stay in sync with FUNCTIONS_PER_VARIANT."""
    variant_page = pages["variant"]
    functions = [
        MeasuredFunction(
            name, "VARIANT", "select_and_confirm",
            lambda: (variant_page.select_variant(name), variant_page.confirm_selection()),
        ),
        MeasuredFunction(
            name, "COLOR", "validate_all_colors",
            lambda: pages["color"].validate_all_colors(variant=name),
        ),
        MeasuredFunction(
            name, "ENVIRONMENT", "validate_all_environments",
            lambda: pages["environment"].validate_all_environments(variant=name),
        ),
        MeasuredFunction(name, "DOORS", "validate", lambda: pages["doors"].validate(variant=name)),
        MeasuredFunction(name, "WINDOWS", "validate", lambda: pages["windows"].validate(variant=name)),
        MeasuredFunction(name, "ORVM", "validate", lambda: pages["orvm"].validate(variant=name)),
        MeasuredFunction(name, "LIGHTS", "validate", lambda: pages["lights"].validate(variant=name)),
        MeasuredFunction(name, "WHEELS", "validate", lambda: pages["wheels"].validate(variant=name)),
        MeasuredFunction(name, "HOTSPOTS", "validate", lambda: pages["hotspots"].validate(variant=name)),
    ]
    assert len(functions) == FUNCTIONS_PER_VARIANT
    return functions


class PerformanceController:
    """Owns one Performance Monitor background browser session. Construct
    a fresh instance per Start click; discard after stop/completion."""

    def __init__(self, logger: Optional[AutoLogger] = None, settings: Optional[Settings] = None) -> None:
        self._logger = logger or AutoLogger()
        self._cfg = settings or Settings()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._running = False

    @property
    def is_running(self) -> bool:
        return self._running

    def start(
        self,
        url: str,
        progress: Optional[ProgressCallback] = None,
        on_record: Optional[Callable[[PerfFunctionRecord], None]] = None,
        on_complete: Optional[Callable[[PerfSessionResult], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
    ) -> None:
        """Start a Performance Monitor session on a background thread.
        A no-op if a session is already running (mirrors TestRunner's own
        "already running" guard)."""
        if self._running:
            return
        self._stop_event.clear()
        self._running = True
        self._thread = threading.Thread(
            target=self._worker,
            args=(url, progress, on_record, on_complete, on_error),
            daemon=True,
            name="PerformanceMonitorThread",
        )
        self._thread.start()

    def stop(self) -> None:
        """Request a stop. Takes effect between measured functions, not
        instantly mid-action — the same "finishes the current step before
        honouring Stop" semantics Validation Mode's own Pause/Stop already
        has (runner.test_runner/runner.parallel_runner)."""
        self._stop_event.set()

    # ------------------------------------------------------------------
    # Worker (background thread)
    # ------------------------------------------------------------------
    def _worker(
        self,
        url: str,
        progress: Optional[ProgressCallback],
        on_record: Optional[Callable[[PerfFunctionRecord], None]],
        on_complete: Optional[Callable[[PerfSessionResult], None]],
        on_error: Optional[Callable[[str], None]],
    ) -> None:
        browser_mgr = BrowserManager(self._logger, self._cfg)
        driver = None
        browser_id = 0
        try:
            driver, browser_id = browser_mgr.create_driver(label="PerfMonitor")
            self._notify(progress, "", "LAUNCH", 0.0)

            launch = LaunchPage(driver, self._logger)
            if not launch.open(url):
                if on_error:
                    on_error(f"Failed to load {url}")
                return

            # Bug fix (Critical Bug #3, acceptance-test follow-up): this
            # used to be `if self._stop_event.is_set(): return` — a stop
            # requested during the narrow LAUNCH window returned here
            # WITHOUT ever calling on_complete or on_error, so the GUI
            # (whose only way out of "Stopping" is one of those two
            # callbacks — see performance_page.py's _apply_complete/
            # _apply_error) stayed stuck showing "Stopping" forever, with
            # Start left disabled, until the app was restarted. The exact
            # same stop_event check already exists, correctly wired to
            # on_complete, one call-frame down at the top of
            # _run_session()'s own per-function loop — removing this
            # redundant, uncallbacked early exit here means a stop this
            # early now falls through to that already-correct checkpoint
            # instead of a second, broken one. No new state, no new
            # callback, no behavior change for a stop requested anywhere
            # else in the run — just letting the one mechanism that
            # already exists on down do its job everywhere.
            pages: Dict[str, object] = {
                "variant": VariantPage(driver, self._logger),
                "color": ColorPage(driver, self._logger),
                "environment": EnvironmentPage(driver, self._logger),
                "doors": DoorsPage(driver, self._logger),
                "windows": WindowsPage(driver, self._logger),
                "orvm": ORVMPage(driver, self._logger),
                "lights": LightsPage(driver, self._logger),
                "wheels": WheelsPage(driver, self._logger),
                "hotspots": HotspotsPage(driver, self._logger),
            }

            self._notify(progress, "", "DISCOVERY", 0.0)
            # Bug fix (Critical Bug #1, acceptance-test follow-up): this used
            # to call pages["variant"].discover_variants() directly on a bare
            # VariantPage, which assumes the variant panel/"Change Variant"
            # dialog is already open (it just reads already-rendered .variant
            # cards) — a precondition nothing here ever satisfied, so it
            # always found 0 cards and fell back to "Default". Validation
            # Mode never hits this because it goes through
            # discovery.variant_discovery.discover(), whose adapter tier
            # (adapters/msil_nexa_adapter.py's MSILNexaAdapter.
            # discover_variants()) opens the panel + dialog first. Reusing
            # that same shared, already-tested, site-agnostic entry point
            # here — rather than duplicating its Nexa-specific open-panel
            # steps — fixes the fallback without introducing any new
            # discovery logic; pages["variant"] (used below for the actual
            # measured selection) is left untouched, since discover()'s
            # adapter-tier call leaves the panel/dialog open on the same
            # live driver both objects share.
            from discovery.variant_discovery import discover as discover_variants
            _, variants, _ = discover_variants(driver, self._logger)
            if not variants:
                variants = ["Default"]
            self._logger.info(
                f"Performance Monitor: {len(variants)} variant(s) discovered — "
                f"measuring {len(variants) * FUNCTIONS_PER_VARIANT} functions total",
                module="PERFMON",
            )

            functions: List[MeasuredFunction] = []
            for name in variants:
                functions.extend(_build_measured_functions(pages, name))

            result = self._run_session(driver, url, functions, progress, on_record)

            try:
                from perf.storage import write_session
                write_session(result)
            except Exception as exc:
                self._logger.warning(
                    f"Performance Monitor: failed to write session: {exc}", module="PERFMON",
                )

            if on_complete:
                on_complete(result)
        except Exception as exc:
            if on_error:
                on_error(str(exc))
        finally:
            self._running = False
            if driver is not None:
                browser_mgr.quit_driver(driver, label="PerfMonitor", browser_id=browser_id)

    def _run_session(
        self,
        driver,
        url: str,
        functions: List[MeasuredFunction],
        progress: Optional[ProgressCallback],
        on_record: Optional[Callable[[PerfFunctionRecord], None]],
    ) -> PerfSessionResult:
        """Drives perf.engine.PerformanceEngine one function at a time
        (progress=None on the engine itself — see module docstring), so
        Stop can be honoured between functions and so overall progress can
        be computed correctly here instead of per single-function call."""
        engine = PerformanceEngine(driver, url=url, progress=None)
        session_id = str(uuid.uuid4())
        started_at = time.time()
        records: List[PerfFunctionRecord] = []
        device_once = None
        total = len(functions) or 1

        for idx, fn in enumerate(functions):
            if self._stop_event.is_set():
                self._logger.warning("Performance Monitor stopped by user.", module="PERFMON")
                break

            partial = engine.run([fn])
            record = partial.records[0]
            records.append(record)
            if device_once is None and record.device is not None:
                device_once = record.device
            if on_record:
                try:
                    on_record(record)
                except Exception:
                    pass
            self._notify(progress, fn.variant, fn.module, (idx + 1) / total * 100.0)

        ended_at = time.time()
        return PerfSessionResult(
            schema_version=SCHEMA_VERSION,
            session_id=session_id,
            url=url,
            started_at=started_at,
            ended_at=ended_at,
            records=records,
            device=device_once,
        )

    @staticmethod
    def _notify(progress: Optional[ProgressCallback], variant: str, module: str, pct: float) -> None:
        if progress is None:
            return
        try:
            progress(variant, module, pct)
        except Exception:
            pass
