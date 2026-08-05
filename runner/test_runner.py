"""
MCAP v2
runner/test_runner.py — Single-browser sequential runner.

Wraps ExecutionEngine with:
  • pause / resume via threading.Event
  • clean stop via threading.Event
  • browser_id = 1 set in log context
  • GUI progress and completion callbacks

Takes just a URL now — ExecutionEngine discovers the variant list and the
supported capabilities itself; there's no external variants/modules list
to pass in anymore.
"""
from __future__ import annotations

import threading
from datetime import datetime
from typing import Callable, List, Optional

from runner.browser_manager import BrowserManager
from runner.execution_engine import ExecutionEngine, VariantResult
from config.settings import Settings
from utils.logger import AutoLogger


class TestRunner:
    """Runs the full discover-then-validate workflow in a single Chrome session."""

    def __init__(
        self,
        logger: AutoLogger,
        progress_callback: Optional[Callable[[str, str, float], None]] = None,
        completion_callback: Optional[Callable[[List[VariantResult]], None]] = None,
        settings: Optional[Settings] = None,
    ) -> None:
        self._logger      = logger
        self._progress    = progress_callback
        self._completion  = completion_callback
        self._cfg         = settings or Settings()
        self._browser_mgr = BrowserManager(logger, settings=self._cfg)

        # Control events shared with ExecutionEngine
        self._pause_event = threading.Event()
        self._pause_event.set()   # not paused initially

        # Shared stop event (mirrors runner/parallel_runner.py's own fix,
        # High Priority #3, 2026-08): created here, before self._engine
        # exists, and handed to ExecutionEngine's constructor in run()
        # below. Root cause this closes: stop() used to only ever call
        # self._engine.stop() — but self._engine is None until run() gets
        # past BrowserManager.create_driver(), so a stop() call arriving
        # during that window (a real, easily-hit window — Chrome launch
        # takes real time) found self._engine still None and did nothing
        # at all; by the time the engine was constructed moments later, it
        # had its own fresh, never-set Event and no way to know a stop had
        # already been requested, so the run proceeded to completion
        # regardless. Sharing one Event from construction time (exactly
        # ParallelRunner's own pattern) makes that race structurally
        # impossible instead of merely less likely.
        self._stop_event = threading.Event()

        self._engine: Optional[ExecutionEngine] = None
        self._start_time: Optional[datetime]    = None
        self._end_time:   Optional[datetime]    = None

    # ── Public execution API ──────────────────────────────────────────────
    def run(self, url: Optional[str] = None) -> List[VariantResult]:
        """
        Spin up one Chrome, discover the configurator at `url` (or the
        configured default), run every supported validation, then close
        the browser and invoke the completion callback.
        """
        BrowserManager.reset_id_counter()
        driver     = None
        results: List[VariantResult] = []
        self._start_time = datetime.now()

        try:
            driver, browser_id = self._browser_mgr.create_driver("SingleBrowser")
            self._logger.set_context(browser_id=browser_id)

            self._engine = ExecutionEngine(
                driver=driver,
                logger=self._logger,
                browser_id=browser_id,
                progress_callback=self._progress,
                pause_event=self._pause_event,
                stop_event=self._stop_event,
                settings=self._cfg,
            )
            results = self._engine.run(url)

        except Exception as exc:
            self._logger.critical(f"TestRunner fatal: {exc}")
        finally:
            if driver:
                self._browser_mgr.quit_driver(
                    driver,
                    label="SingleBrowser",
                    browser_id=browser_id,
                )
            self._end_time = datetime.now()
            self._logger.clear_context()

        if self._completion:
            try:
                self._completion(results)
            except Exception:
                pass

        return results

    # ── Control ───────────────────────────────────────────────────────────
    def pause(self) -> None:
        self._pause_event.clear()
        self._logger.info("Execution PAUSED")

    def resume(self) -> None:
        self._pause_event.set()
        self._logger.info("Execution RESUMED")

    def stop(self) -> None:
        self._pause_event.set()   # unblock any waiting thread first
        # The shared self._stop_event (set unconditionally, whether or not
        # self._engine exists yet) is what actually guarantees delivery —
        # see its own comment in __init__. The self._engine.stop() call
        # below is no longer load-bearing for that guarantee (once the
        # engine exists, its _stop_event IS self._stop_event, so this is
        # calling .set() on that identical, already-set object again — a
        # harmless no-op); kept anyway as a cheap, redundant safety net.
        self._stop_event.set()
        if self._engine:
            self._engine.stop()
        self._logger.info("Stop requested")

    # ── Introspection ─────────────────────────────────────────────────────
    @property
    def duration_seconds(self) -> float:
        if self._start_time and self._end_time:
            return (self._end_time - self._start_time).total_seconds()
        return 0.0

    @property
    def last_blueprint(self):
        return self._engine.last_blueprint if self._engine else None

    @property
    def last_plan(self):
        return self._engine.last_plan if self._engine else None
