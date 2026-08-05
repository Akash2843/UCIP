"""
MCAP v2
runner/parallel_runner.py — Multi-browser ThreadPoolExecutor runner.

Each browser session independently discovers the configurator at `url` and
runs whatever capabilities it finds; there's no external variant list to
split beforehand, so a lightweight discovery browser opens the site once
up front just to learn the variant count, then splits that count evenly
across N Chrome sessions — each session re-discovers (cheaply, from the
already-loaded page) and validates its own chunk.

v2.0 additions (unchanged from v1):
  • shared pause_event propagated to every ExecutionEngine
  • per-thread log context with unique browser_id
  • variant_timeout from config applied per worker future
  • execution.max_workers enforced as a hard ceiling on the requested
    browser count (config cleanup, 2026) — a requested count above the
    ceiling is clamped and logged, never silently ignored or unbounded
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError as FutureTimeout
from datetime import datetime
from typing import Callable, List, Optional

from runner.browser_manager import BrowserManager
from runner.execution_engine import IMPLICIT_CHUNK, ExecutionEngine, VariantResult
from config.settings import Settings
from utils.logger import AutoLogger


class ParallelRunner:
    """Distributes variants across N Chrome instances using a thread pool."""

    def __init__(
        self,
        logger: AutoLogger,
        browser_count: Optional[int] = None,
        progress_callback: Optional[Callable[[str, str, float], None]] = None,
        completion_callback: Optional[Callable[[List[VariantResult]], None]] = None,
        settings: Optional[Settings] = None,
    ) -> None:
        self._logger     = logger
        self._cfg        = settings or Settings()
        requested        = browser_count or self._cfg.parallel_browsers
        ceiling          = max(1, self._cfg.max_workers)
        if requested > ceiling:
            logger.warning(
                f"Requested {requested} parallel browser(s) exceeds the "
                f"execution.max_workers ceiling ({ceiling}) — clamping."
            )
        self._n          = max(1, min(requested, ceiling))
        self._progress   = progress_callback
        self._completion = completion_callback
        self._browser_mgr = BrowserManager(logger, settings=self._cfg)

        # Shared pause event — all engines reference the same object
        self._pause_event = threading.Event()
        self._pause_event.set()   # not paused

        # Shared stop event (High Priority #3, 2026-08) — mirrors
        # _pause_event's own design exactly: every ExecutionEngine this
        # runner constructs (scout included) is handed THIS SAME Event, so
        # stop() setting it once is visible to every engine regardless of
        # whether it existed yet at the moment stop() was called. Closes a
        # real, live-reproduced race where a worker still inside
        # create_driver() (behind BrowserManager's serialising spawn lock)
        # wasn't in self._engines yet when stop() iterated it, and so never
        # received the stop signal at all — not delayed, never delivered.
        self._stop_event = threading.Event()

        self._engines: List[ExecutionEngine] = []
        self._engines_lock = threading.Lock()
        self._scout_blueprint = None   # set by run(); reused by every worker

        self._start_time: Optional[datetime] = None
        self._end_time:   Optional[datetime] = None

    # ── Public execution API ──────────────────────────────────────────────
    def run(self, url: Optional[str] = None) -> List[VariantResult]:
        BrowserManager.reset_id_counter()
        self._start_time = datetime.now()
        all_results: List[VariantResult] = []
        target_url = url or self._cfg.url

        # ── 1. Scout: full discovery once, up front (Phase 6, D4) ─────
        # The scout session runs the complete Understand step; its
        # blueprint is handed to every worker, which live-validates it
        # (recipe re-tag + spot check) instead of re-running the whole
        # semantic discovery sweep per browser.
        self._logger.info("Parallel: scout session discovering the configurator…")
        scout = self._scout_discover(target_url)
        variants = None if scout is None else list(scout.variants)
        self._scout_blueprint = scout

        if variants is None:
            # The site itself failed to load / the discovery browser
            # crashed — a real failure, not just an unfamiliar structure.
            self._logger.error("Discovery failed to load the site. Aborting parallel run.")
            self._maybe_completion([])
            return all_results

        # Stop honored across the scout too (High Priority #3): understand()
        # has no internal loop to check a stop flag mid-flight the way
        # ExecutionEngine.run()'s per-variant loop does, so a stop requested
        # while the scout was discovering can only be honored once it
        # returns — but it MUST be honored here, before spinning up N more
        # browsers for a run the caller already asked to cancel.
        if self._stop_event.is_set():
            self._logger.info(
                "Parallel: stop requested during scout discovery — "
                "aborting before parallel execution begins."
            )
            self._maybe_completion([])
            return all_results

        if not variants:
            # Same "never abort on unfamiliar structure" policy as
            # ExecutionEngine.run(): the site loaded fine but no
            # variant-selection UI was found — fall back to a single
            # implicit chunk rather than reporting an empty run. The
            # IMPLICIT_CHUNK placeholder only sizes the pool at one
            # worker: that worker re-discovers independently and names its
            # own implicit whole-page pass (never a fabricated variant).
            self._logger.warning(
                "No variant-selection UI discovered up front — falling back to a "
                "single implicit whole-page run so the discovered configurator "
                "still gets validated."
            )
            variants = [IMPLICIT_CHUNK]

        # ── 2. Split across N browsers ───────────────────────────────
        chunks         = self._split(variants, self._n)
        actual_workers = len(chunks)
        self._logger.info(
            f"ParallelRunner: {actual_workers} browser(s)  "
            f"chunks={[len(c) for c in chunks]}  total={len(variants)}"
        )

        # ── 3. Parallel execution ────────────────────────────────────
        timeout = self._cfg.variant_timeout * max(len(c) for c in chunks)

        with ThreadPoolExecutor(
            max_workers=actual_workers,
            thread_name_prefix="Browser",
        ) as pool:
            futures = {
                pool.submit(self._run_chunk, target_url, chunk, i): i
                for i, chunk in enumerate(chunks)
            }
            for future in as_completed(futures):
                idx = futures[future]
                try:
                    chunk_results = future.result(timeout=timeout)
                    all_results.extend(chunk_results)
                except FutureTimeout:
                    self._logger.error(f"Browser-{idx} timed out after {timeout}s")
                except Exception as exc:
                    self._logger.error(f"Browser-{idx} raised: {exc}")

        self._end_time = datetime.now()
        self._maybe_completion(all_results)
        return all_results

    # ── Control ───────────────────────────────────────────────────────────
    def pause(self) -> None:
        self._pause_event.clear()
        self._logger.info("Parallel execution PAUSED")

    def resume(self) -> None:
        self._pause_event.set()
        self._logger.info("Parallel execution RESUMED")

    def stop(self) -> None:
        self._pause_event.set()   # unblock any waiting thread first
        # The shared self._stop_event is what actually guarantees delivery
        # now — set once, visible to every engine whether it was
        # constructed before or after this call (see its own comment in
        # __init__). The per-engine iteration below is no longer
        # load-bearing for that guarantee (every engine this runner builds
        # shares the same Event object, so eng.stop() below is calling
        # .set() on that identical, already-set object again — a harmless
        # no-op). Kept anyway as a cheap, redundant safety net: it still
        # helps for any already-registered engine that, through some
        # future change, ends up NOT sharing self._stop_event, at no
        # measurable cost for the common case that does.
        self._stop_event.set()
        with self._engines_lock:
            for eng in self._engines:
                eng.stop()
        self._logger.info("Parallel stop requested")

    @property
    def duration_seconds(self) -> float:
        if self._start_time and self._end_time:
            return (self._end_time - self._start_time).total_seconds()
        return 0.0

    @property
    def last_blueprint(self):
        with self._engines_lock:
            return self._engines[0].last_blueprint if self._engines else None

    @property
    def last_plan(self):
        with self._engines_lock:
            return self._engines[0].last_plan if self._engines else None

    # ── Scout session (Phase 6): full Understand step, once ───────────────
    def _scout_discover(self, url: str):
        """Returns the scout's WebsiteBlueprint, or None on a hard failure
        (site didn't load / browser crashed). A blueprint with zero
        variants means "loaded fine, nothing found" — callers treat those
        two cases very differently."""
        driver = None
        try:
            driver, disc_id = self._browser_mgr.create_driver("Discovery")
            self._logger.set_context(browser_id=disc_id)

            scout_engine = ExecutionEngine(
                driver=driver, logger=self._logger, browser_id=disc_id,
                stop_event=self._stop_event, settings=self._cfg,
            )
            outcome = scout_engine.understand(url)
            if outcome is None:
                self._logger.error("Discovery: site failed to load.")
                return None
            blueprint, _vp = outcome
            self._logger.info(
                f"Scout: {len(blueprint.variants)} variant(s), "
                f"{len(blueprint.components)} component(s) → {blueprint.variants}"
            )
            return blueprint
        except Exception as exc:
            self._logger.error(f"Discovery browser error: {exc}")
            return None
        finally:
            if driver:
                self._browser_mgr.quit_driver(driver, "Discovery", disc_id)
            self._logger.clear_context()

    # ── Per-thread worker ─────────────────────────────────────────────────
    def _run_chunk(
        self,
        url: str,
        variants: List[str],
        thread_idx: int,
    ) -> List[VariantResult]:
        driver    = None
        label     = f"Browser-{thread_idx + 1}"
        try:
            driver, browser_id = self._browser_mgr.create_driver(label)
            self._logger.set_context(browser_id=browser_id)

            engine = ExecutionEngine(
                driver=driver,
                logger=self._logger,
                browser_id=browser_id,
                progress_callback=self._progress,
                pause_event=self._pause_event,
                stop_event=self._stop_event,
                settings=self._cfg,
            )
            with self._engines_lock:
                self._engines.append(engine)

            return engine.run(url, only_variants=variants,
                              scout_blueprint=self._scout_blueprint)

        except Exception as exc:
            self._logger.error(f"[{label}] Fatal: {exc}")
            return []
        finally:
            if driver:
                self._browser_mgr.quit_driver(driver, label, browser_id)
            self._logger.clear_context()

    # ── Helpers ───────────────────────────────────────────────────────────
    def _maybe_completion(self, results: List[VariantResult]) -> None:
        if self._completion:
            try:
                self._completion(results)
            except Exception:
                pass

    @staticmethod
    def _split(items: List, n: int) -> List[List]:
        """Split items into at most n non-empty chunks."""
        if not items:
            return []
        if n <= 1:
            return [list(items)]
        k, m     = divmod(len(items), n)
        chunks   = []
        start    = 0
        for i in range(n):
            end = start + k + (1 if i < m else 0)
            if start < len(items):
                chunks.append(items[start:end])
            start = end
        return [c for c in chunks if c]
