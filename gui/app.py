"""
UCIP — Universal Configurator Intelligence Platform (MCAP execution engine v2.0)
gui/app.py — Main CustomTkinter application window (enterprise shell).

Layout
------
  ┌────────┬──────────────────────────────────────────────────────────────┐
  │        │ TopbarPanel  (URL · Browser · Workers · Run/Stop)            │
  │        ├──────────────────────────────────────────────────────────────┤
  │Sidebar │  Active page (Dashboard / Run / Discovery / Reports /        │
  │ Dash-  │  Settings) — the Run page hosts the 3-pane monitoring        │
  │ board  │  layout (Execution Status/Summary | Right Panel, Logs/       │
  │ Run    │  Timeline below)                                            │
  │ Reports│                                                              │
  │Settings│                                                              │
  ├────────┴──────────────────────────────────────────────────────────────┤
  │ StatusBar   (variant | module | % | theme toggle | timer | clock)     │
  └──────────────────────────────────────────────────────────────────────┘

The only input UCIP needs is the configurator URL — no hardcoded vehicle or
manufacturer list. Every run starts with the discovery engine analyzing
whatever configurator is at that URL.

Thread safety
-------------
All runner callbacks arrive on worker threads. Every widget update is
dispatched to the Tk main thread via self.after(0, callable).

This is a GUI-only redesign: every runner-facing call below (TestRunner,
ParallelRunner, HTMLReporter, JSONReporter, self_evaluation.evaluate,
reports.summary.summarize) is an existing, unmodified backend entry point —
only which widgets receive the results changed.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any, Dict, List, Optional, Union

from config.settings import Settings
from config.version import __version__
from gui.themes.palette import Theme
from gui.sidebar import Sidebar
from gui.panels.topbar_panel import TopbarPanel
from gui.status_bar import StatusBar
from gui.pages.dashboard_page import DashboardPage
from gui.pages.run_page import RunPage
from gui.pages.discovery_compare_page import DiscoveryComparePage
from gui.pages.reports_page import ReportsPage
from gui.pages.settings_page import SettingsPage
from runner.execution_engine import VariantResult
from runner.test_runner import TestRunner
from runner.parallel_runner import ParallelRunner
from reports.html_reporter import HTMLReporter
from reports.json_reporter import JSONReporter
from reports.sections import ReportSections
from reports.summary import summarize
from utils.logger import AutoLogger


def _compute_report_sections(
    results: List[VariantResult],
    blueprint,
    plan,
    cfg: Settings,
    log_warning,
) -> ReportSections:
    """Phase 6 (Final Reporting Integration): computes every analysis
    section exactly once per run — self_evaluation/functional_outcome/
    unknown_components unconditionally, ai_assessment/root_cause_analysis
    gated by their own config flags — and returns the bundle every
    consumer (HTMLReporter, JSONReporter, the GUI's own live push, the
    sibling functional_outcome_*.json writer) is threaded the same
    instance of, never a fresh recomputation.

    A plain module-level function, not a method — takes no `self`/live Tk
    state, so it is independently unit-testable without instantiating
    AutomationApp or any GUI window. Deliberately NOT shared with
    launcher.py's own equivalent (CLI path) — each entry point owns its
    own copy of this sequence (docs/FINAL_REPORTING_INTEGRATION_
    PROPOSAL.md §3/§11's explicit decision: inline per entry point, no
    new shared orchestration module).

    Each of the five computations is independently fault-isolated — the
    same "one failure never blocks the others or breaks report
    generation" discipline every one of these call sites already had
    before this phase, now centralized in one place instead of scattered
    across three or four.
    """
    from reports.self_evaluation import evaluate as self_evaluate
    from reports.unknown_components import build_section as build_unknown_components

    try:
        self_evaluation = self_evaluate(results, blueprint, plan)
    except Exception as exc:
        log_warning(f"Self-Evaluation failed: {exc}")
        self_evaluation = {}

    try:
        from engines.functional_outcome import report as fove_report
        functional_outcome = fove_report.build_section(results, blueprint=blueprint, plan=plan)
    except Exception as exc:
        log_warning(f"Functional Outcome report generation failed: {exc}")
        functional_outcome = {"version": "0.1", "engines_active": [], "generated_at": datetime.now().isoformat()}

    try:
        unknown_components = build_unknown_components(blueprint)
    except Exception as exc:
        log_warning(f"Unknown component reporting failed: {exc}")
        unknown_components = []

    ai_assessment: Optional[Dict[str, Any]] = None
    if cfg.ai_assisted_validation_enabled:
        try:
            from engines.ai_assisted.assessor import AIAssessor
            ai_assessment = AIAssessor().assess({
                "variants": [r.to_dict() for r in results],
                "functional_outcome": functional_outcome,
            }).to_dict()
        except Exception as exc:
            log_warning(f"AI Assisted assessment failed: {exc}")

    root_cause_analysis: Optional[Dict[str, Any]] = None
    if cfg.root_cause_analysis_enabled:
        try:
            from engines.rca.assessor import RCAAssessor
            root_cause_analysis = RCAAssessor().assess({
                "variants": [r.to_dict() for r in results],
                "functional_outcome": functional_outcome,
                "ai_assessment": ai_assessment or {},
            }).to_dict()
        except Exception as exc:
            log_warning(f"Root Cause Analysis assessment failed: {exc}")

    baseline_comparison: Optional[Dict[str, Any]] = None
    if cfg.baseline_comparison_enabled:
        try:
            from engines.baseline_comparison.assessor import BaselineComparisonAssessor
            report = BaselineComparisonAssessor().assess(
                blueprint, mode=cfg.baseline_comparison_mode, settings=cfg,
            )
            baseline_comparison = report.to_dict() if report is not None else None
        except Exception as exc:
            log_warning(f"Baseline Comparison failed: {exc}")

    return ReportSections(
        self_evaluation=self_evaluation,
        functional_outcome=functional_outcome,
        unknown_components=unknown_components,
        ai_assessment=ai_assessment,
        root_cause_analysis=root_cause_analysis,
        baseline_comparison=baseline_comparison,
    )


class AutomationApp(tk.Tk):
    """UCIP main window — driven by the MCAP execution engine underneath."""

    def __init__(self) -> None:
        super().__init__()
        self._cfg     = Settings()
        self._logger  = AutoLogger()
        self._runner: Optional[Union[TestRunner, ParallelRunner]] = None
        self._run_thread: Optional[threading.Thread] = None
        # Discovery Compare (runner.discovery_runner.DiscoveryRunner) is a
        # separate, discovery-only workflow with its own background thread
        # — never routed through self._runner/self._run_thread, which stay
        # the Full Validation (TestRunner/ParallelRunner) state exclusively.
        self._discovery_compare_thread: Optional[threading.Thread] = None
        self._results: List[VariantResult] = []
        self._run_start: Optional[datetime] = None
        self._run_end:   Optional[datetime] = None
        self._last_html_report: Optional[Path] = None
        self._blueprint_seen = False
        self._plan_seen      = False

        self._configure_window()
        self._build_layout()
        self._wire_logger()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ── Window ────────────────────────────────────────────────────────────
    def _configure_window(self) -> None:
        self.title(f"UCIP — Universal Configurator Intelligence Platform  |  MCAP engine v2.0  |  v{__version__}")
        self.configure(bg=Theme.APP_BG)
        self._configure_ttk_style()
        # 1600x900 (not 1920x1080 itself): the fallback size actually used
        # whenever _maximize() below can't apply (a WM where state("zoomed")
        # and -zoomed both raise) should still fit inside a real 1920x1080
        # display with room for the OS taskbar/window chrome, rather than
        # requesting the exact full resolution and risking the window
        # manager clamping/repositioning it. minsize stays low enough that
        # the app is still usable on a smaller/1366x768-class display.
        self.geometry("1600x900")
        self.minsize(1150, 700)
        # Deferred, not called synchronously here: state("zoomed") requires
        # the window to already be mapped by the OS window manager, and on
        # Windows CustomTkinter itself schedules its own DPI/geometry
        # adjustments via after() during __init__ — a synchronous call at
        # this point silently no-ops (no TclError; the literal is valid,
        # it just never visually applies) because the window isn't mapped
        # yet and/or CTk's own deferred fixup runs after it and resets the
        # geometry. Scheduling this to run once the event loop is already
        # pumping (after main.py's mainloop() starts) is what makes it
        # stick. Still the native, platform-appropriate maximize verb —
        # not a workaround — so it maximizes on whichever monitor the OS
        # already placed the window on, unlike a hardcoded
        # geometry(f"{screen_w}x{screen_h}+0+0") override, which would.
        self.after(10, self._maximize)

    def _maximize(self) -> None:
        try:
            self.state("zoomed")            # Windows, and most X11 window managers
        except tk.TclError:
            try:
                self.attributes("-zoomed", True)   # remaining Linux WMs
            except tk.TclError:
                pass

    def _configure_ttk_style(self) -> None:
        """One-time, process-wide ttk style setup (this app only ever
        creates a single Tk() root, so a single Style() instance here is
        safe). "clam" is the only built-in ttk theme that fully honors
        custom background/foreground colors on Combobox/Scrollbar on
        Windows — "vista"/"winnative" delegate to the OS UXTheme renderer
        and silently ignore most color overrides, defeating the point of
        styling them at all."""
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure(
            "TCombobox",
            fieldbackground=Theme.CARD_BG, background=Theme.CARD_BG,
            foreground=Theme.TEXT, arrowcolor=Theme.TEXT,
            bordercolor=Theme.CARD_BORDER, lightcolor=Theme.CARD_BG, darkcolor=Theme.CARD_BG,
        )
        style.map("TCombobox", fieldbackground=[("readonly", Theme.CARD_BG)])

        for orientation in ("Vertical", "Horizontal"):
            style.configure(
                f"{orientation}.TScrollbar",
                background=Theme.BTN_SECONDARY_BG, troughcolor=Theme.APP_BG,
                bordercolor=Theme.CARD_BORDER, arrowcolor=Theme.TEXT,
                gripcount=0,
            )

    # ── Layout ────────────────────────────────────────────────────────────
    def _build_layout(self) -> None:
        # Pack order matters for Tk's pack() cavity allocation: the status
        # bar (BOTTOM, fill=X) must be packed before the expanding body
        # (fill=BOTH, expand=True) or it gets squeezed into whatever sliver
        # is left instead of spanning the full window width.
        self._status_bar = StatusBar(self)
        self._status_bar.pack(side=tk.BOTTOM, fill=tk.X)

        self._sidebar = Sidebar(self, on_navigate=self._navigate)
        self._sidebar.pack(side=tk.LEFT, fill=tk.Y)

        body = tk.Frame(self, bg=Theme.APP_BG)
        body.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self._topbar = TopbarPanel(
            body,
            initial_url=self._cfg.url,
            initial_browser=self._cfg.browser,
            initial_workers=self._cfg.parallel_browsers,
            on_start=self._on_start,
            on_stop=self._on_stop,
        )
        self._topbar.pack(fill=tk.X)

        tk.Frame(body, height=1, bg=Theme.CARD_BORDER).pack(fill=tk.X)

        self._workspace = tk.Frame(body, bg=Theme.APP_BG)
        self._workspace.pack(fill=tk.BOTH, expand=True)
        self._workspace.grid_rowconfigure(0, weight=1)
        self._workspace.grid_columnconfigure(0, weight=1)

        self._dashboard_page = DashboardPage(
            self._workspace,
            on_go_run=lambda: self._navigate("run"),
            on_open_last_report=self._open_report,
            on_open_reports_folder=lambda: self._open_path(self._cfg.reports_dir),
        )
        self._run_page = RunPage(
            self._workspace,
            on_open_snapshots_folder=self._open_path,
            on_open_logs_folder=self._open_logs,
        )
        self._discovery_compare_page = DiscoveryComparePage(
            self._workspace,
            url_provider=lambda: self._topbar.get_url() or self._cfg.url,
            on_run=self._on_discovery_compare,
            on_accept_baseline=self._on_accept_discovery_as_baseline,
        )
        self._reports_page = ReportsPage(
            self._workspace,
            reports_dir_provider=lambda: self._cfg.reports_dir,
            open_path_callback=self._open_path,
            on_clear_reports=self._clear_reports,
        )

        self._settings_page = SettingsPage(self._workspace)

        self._pages = {
            "dashboard": self._dashboard_page,
            "run":       self._run_page,
            "discovery_compare": self._discovery_compare_page,
            "reports":   self._reports_page,
            "settings":  self._settings_page,
        }

        self._current_page = ""
        self._navigate("dashboard")

    def _navigate(self, key: str) -> None:
        page = self._pages.get(key)
        if not page:
            return
        self._sidebar.select(key)
        # grid()/grid_remove() toggling rather than tkraise(): pages that
        # contain a CTkScrollableFrame (Reports/History/Settings) can leave
        # stale pixels behind under plain stacking-order raises, since the
        # scrollable frame's internal canvas doesn't always repaint on
        # z-order changes alone. grid_remove() fully unmaps the outgoing
        # page, forcing a clean redraw of the incoming one.
        for k, p in self._pages.items():
            if k == key:
                p.grid(in_=self._workspace, row=0, column=0, sticky="nsew")
            else:
                p.grid_remove()
        self._current_page = key
        if key in ("reports", "discovery_compare"):
            page.refresh()
        if key == "discovery_compare":
            self._refresh_discovery_compare_snapshots()

    # ── Logger bridge ─────────────────────────────────────────────────────
    def _wire_logger(self) -> None:
        self._logger.set_gui_callback(self._run_page.console_panel.write)

    # ── Topbar callbacks ──────────────────────────────────────────────────
    def _on_start(self) -> None:
        if self._run_thread and self._run_thread.is_alive():
            messagebox.showwarning(
                "Already Running",
                "Automation is already running.",
                parent=self,
            )
            return
        if self._discovery_compare_thread and self._discovery_compare_thread.is_alive():
            messagebox.showwarning(
                "Discovery Compare Running",
                "Wait for Discovery Compare to finish before starting a Full Validation run.",
                parent=self,
            )
            return

        url = self._topbar.get_url()
        if not url:
            messagebox.showwarning(
                "URL Required",
                "Paste a configurator URL before starting.",
                parent=self,
            )
            return

        self._cfg.set_url(url)  # remembered for next launch

        browser_count = self._topbar.get_parallel_workers()
        self._cfg.set("parallel_browsers", browser_count)
        self._cfg.save()

        self._results.clear()
        self._run_start = datetime.now()
        self._blueprint_seen = False
        self._plan_seen = False
        self._run_page.console_panel.clear()
        self._run_page.reset()
        self._status_bar.start_timer()
        self._status_bar.set_state(True)
        self._topbar.set_running(True)

        self._logger.section(
            f"RUN STARTED  |  URL: {url}  |  Browsers: {browser_count}"
        )

        if browser_count > 1:
            self._runner = ParallelRunner(
                logger=self._logger,
                browser_count=browser_count,
                progress_callback=self._on_progress,
                completion_callback=self._on_completion,
            )
        else:
            self._runner = TestRunner(
                logger=self._logger,
                progress_callback=self._on_progress,
                completion_callback=self._on_completion,
            )

        self._run_thread = threading.Thread(
            target=self._runner.run,
            args=(url,),
            daemon=True,
            name="RunnerThread",
        )
        self._run_thread.start()
        self._navigate("run")

    def _on_stop(self) -> None:
        # Stop-button fix (2026-08): stop is cooperative — TestRunner/
        # ParallelRunner/ExecutionEngine only re-check their shared
        # stop_event at module/variant boundaries (and, as of this same
        # fix, between accessories items), so the worker thread and its
        # live browser session can keep running for a while after this
        # click. Immediately forcing the status bar / Run-Stop buttons to
        # "idle" here (the old behavior) told the user the run had already
        # stopped when it usually hadn't — that mismatch is what made Stop
        # look broken even on runs where it eventually worked correctly.
        # Now this only requests the stop and shows a transitional
        # "Stopping…" state; _on_completion() — which TestRunner/
        # ParallelRunner already call from a `finally` block on every code
        # path, stop included — is the single place that restores the real
        # idle state, once the worker thread has actually finished.
        if self._runner:
            self._runner.stop()
            self._logger.warning("STOP requested by user — waiting for the "
                                  "current step to finish...")
            self.after(0, self._status_bar.set_stopping)
            self.after(0, self._topbar.set_stopping)

    # ── Discovery Compare (runner.discovery_runner, discovery-only) ────────
    def _on_discovery_compare(self) -> None:
        """Discovery-only alternative to _on_start(): opens the site, runs
        ONLY Discovery via runner.discovery_runner.DiscoveryRunner, then
        diffs the result against a previously saved snapshot via
        engines.baseline_comparison — never TestRunner/ParallelRunner/
        ExecutionEngine.run(), so no validator, AI, RCA, or Functional
        Outcome step ever runs and no PASS/FAIL is computed. mode is
        hard-coded to "compare" (never "create"): a plain "Run Discovery
        Compare" click can never silently move the canonical baseline out
        from under a later comparison -- that stays an explicit action,
        either the Settings page's baseline_comparison.mode="create" via a
        Full Validation run, or this page's own "Accept Current Discovery
        as Baseline" button (_on_accept_discovery_as_baseline() below).
        The page's "Select Baseline" combobox (against_run) only changes
        WHICH saved snapshot this run's comparison is measured against,
        defaulting to the canonical baseline exactly like before this
        control existed. Every run also archives its own immutable,
        timestamped snapshot (storage.archive_snapshot(), inside the
        worker below) so that picker keeps growing on its own."""
        if self._run_thread and self._run_thread.is_alive():
            messagebox.showwarning(
                "Already Running",
                "Wait for the current Full Validation run to finish before starting Discovery Compare.",
                parent=self,
            )
            return
        if self._discovery_compare_thread and self._discovery_compare_thread.is_alive():
            messagebox.showwarning(
                "Already Running",
                "Discovery Compare is already running.",
                parent=self,
            )
            return

        url = self._topbar.get_url()
        if not url:
            messagebox.showwarning(
                "URL Required",
                "Paste a configurator URL before starting.",
                parent=self,
            )
            return

        self._cfg.set_url(url)
        self._cfg.save()

        # Read on the main thread before the worker starts -- the combobox's
        # tk.StringVar must not be touched from a background thread.
        against_run = self._discovery_compare_page.get_selected_baseline_run()

        self._discovery_compare_page.set_running(True)
        self._logger.section(f"DISCOVERY COMPARE STARTED  |  URL: {url}")

        def _worker() -> None:
            from engines.baseline_comparison import storage
            from engines.baseline_comparison.assessor import BaselineComparisonAssessor
            from runner.discovery_runner import DiscoveryRunner

            blueprint = DiscoveryRunner(logger=self._logger, settings=self._cfg).run(url)
            report: Optional[Dict[str, Any]] = None
            if blueprint is not None:
                try:
                    result = BaselineComparisonAssessor().assess(
                        blueprint, mode="compare", settings=self._cfg, against_run=against_run,
                    )
                    report = result.to_dict() if result is not None else None
                except Exception as exc:
                    self._logger.warning(f"Discovery Compare: comparison failed: {exc}")

                # Automatic history archiving (Enhancement 4): every run is
                # saved as its own immutable snapshot, entirely separate
                # from the canonical baseline file mode="create"/"compare"
                # above reads and writes -- so "compare against any
                # previous snapshot" always has something new to select,
                # regardless of whether a canonical baseline was ever
                # explicitly created.
                try:
                    storage.archive_snapshot(self._cfg.baselines_dir, url, blueprint.to_dict())
                except Exception as exc:
                    self._logger.warning(f"Discovery Compare: snapshot archiving failed: {exc}")

            self.after(0, lambda: self._on_discovery_compare_completion(blueprint, report))

        self._discovery_compare_thread = threading.Thread(
            target=_worker, daemon=True, name="DiscoveryCompareThread",
        )
        self._discovery_compare_thread.start()
        self._navigate("discovery_compare")

    def _on_discovery_compare_completion(self, blueprint, report: Optional[Dict[str, Any]]) -> None:
        self._discovery_compare_page.set_running(False)
        self._discovery_compare_page.show_result(blueprint, report)
        self._refresh_discovery_compare_snapshots()
        if blueprint is None:
            self._logger.section("DISCOVERY COMPARE FAILED — site did not load")
        else:
            self._logger.section(
                f"DISCOVERY COMPARE COMPLETE  |  status={(report or {}).get('status', 'error')}"
            )

    def _refresh_discovery_compare_snapshots(self) -> None:
        """Repopulates the page's "Select Baseline" combobox from
        engines.baseline_comparison.storage.list_snapshots() -- called on
        navigating to the page and after every run completes (a run just
        archived a new snapshot, so it must appear as a selectable choice
        immediately, not only after the next app restart)."""
        from engines.baseline_comparison import storage

        url = self._topbar.get_url() or self._cfg.url
        try:
            entries = storage.list_snapshots(self._cfg.baselines_dir, url)
        except Exception:
            entries = []
        self._discovery_compare_page.set_snapshot_choices(entries)

    def _on_accept_discovery_as_baseline(self) -> None:
        """Enhancement 7: promotes the last successfully discovered
        blueprint to become the new canonical baseline -- 100% reuse of
        the exact call Full Validation's baseline_comparison.mode="create"
        already makes (engines.baseline_comparison.assessor.
        BaselineComparisonAssessor.assess(mode="create")), no new engine
        logic. Only available after a real Discovery Compare result
        exists (gated by DiscoveryComparePage.set_accept_enabled())."""
        blueprint = self._discovery_compare_page.get_last_blueprint()
        if blueprint is None:
            return
        try:
            from engines.baseline_comparison.assessor import BaselineComparisonAssessor
            BaselineComparisonAssessor().assess(blueprint, mode="create", settings=self._cfg)
            self._logger.section("DISCOVERY COMPARE — current discovery accepted as new baseline")
            self._refresh_discovery_compare_snapshots()
        except Exception as exc:
            self._logger.warning(f"Accept Current Discovery as Baseline failed: {exc}")

    def _open_report(self) -> None:
        path = self._last_html_report or self._cfg.reports_dir
        self._open_path(path)

    def _open_logs(self) -> None:
        self._open_path(self._cfg.logs_dir)

    def _clear_reports(self) -> None:
        for f in self._cfg.reports_dir.glob("*.html"):
            f.unlink(missing_ok=True)
        for f in self._cfg.reports_dir.glob("*.json"):
            f.unlink(missing_ok=True)
        self._logger.info("Reports cleared.")

    # ── Runner callbacks (arrive on worker threads) ───────────────────────
    def _on_progress(self, variant: str, module: str, pct: float) -> None:
        def _update() -> None:
            try:
                elapsed = (
                    (datetime.now() - self._run_start).total_seconds()
                    if self._run_start else 0
                )
                eta = (elapsed / pct * (100 - pct)) if pct > 1 else 0.0

                self._run_page.update_progress(
                    percent=pct,
                    variant=variant,
                    module=module,
                    eta_seconds=eta,
                    threads=self._cfg.parallel_browsers,
                )
                self._status_bar.update(variant=variant, module=module, pct=pct)

                # Additive, GUI-only: last_blueprint/last_plan are populated by
                # the engine mid-run (discovery, then planning) well before
                # execution finishes — surface them the first time they appear.
                if not self._blueprint_seen:
                    blueprint = getattr(self._runner, "last_blueprint", None)
                    if blueprint is not None:
                        self._blueprint_seen = True
                        self._run_page.update_blueprint(blueprint)
                if not self._plan_seen:
                    plan = getattr(self._runner, "last_plan", None)
                    if plan is not None:
                        self._plan_seen = True
                        self._run_page.update_plan(plan)
            except tk.TclError:
                pass

        self.after(0, _update)

    def _on_completion(self, results: List[VariantResult]) -> None:
        def _update() -> None:
            self._run_end = datetime.now()
            self._results = results
            self._status_bar.stop_timer()
            self._status_bar.set_state(False)
            self._topbar.set_running(False)

            summary = summarize(results)

            for r in results:
                if r.status == "PASS":
                    self._run_page.increment_pass()
                elif r.status == "FAIL":
                    self._run_page.increment_fail()
                elif r.status == "WARNING":
                    self._run_page.increment_warning()
                else:
                    self._run_page.increment_skip()

            self._run_page.update_progress(100.0, "COMPLETE", "")
            self._run_page.update_results(results)

            total = summary.total_variants
            once = (
                "  |  " + ", ".join(f"{s['name']}={s['status']}" for s in summary.once_per_run)
                if summary.once_per_run else ""
            )
            self._logger.section(
                f"RUN COMPLETE  |  {summary.passed}/{total} PASS  |  "
                f"{summary.failed}/{total} FAIL  |  {summary.warned}/{total} WARNING  |  "
                f"{summary.skipped}/{total} SKIP{once}"
            )
            self._generate_reports()
            self._dashboard_page.update_summary(summary, self._run_end)

        self.after(0, _update)

    # ── Report generation ─────────────────────────────────────────────────
    def _generate_reports(self) -> None:
        """Phase 6 (Final Reporting Integration): computes every analysis
        section exactly once via the module-level `_compute_report_
        sections()` (previously: FOVE 2-3x, AI-Assisted/RCA independently
        recomputed for this GUI push on top of JSONReporter's own internal
        computation), then threads the one resulting bundle to the report
        files, the sibling FOVE file, and the GUI's own live push."""
        if not self._results or not self._run_start or not self._run_end:
            return
        blueprint = getattr(self._runner, "last_blueprint", None)
        plan      = getattr(self._runner, "last_plan", None)
        try:
            sections = _compute_report_sections(
                self._results, blueprint, plan, self._cfg, self._logger.warning,
            )
            html_path = self._write_report_files(blueprint, plan, sections)
            self._push_sections_to_gui(blueprint, plan, sections)

            if self._cfg.open_on_complete and html_path:
                self._open_path(html_path)
        except Exception as exc:
            self._logger.error(f"Report generation failed: {exc}")

    def _write_report_files(
        self, blueprint, plan, sections: ReportSections,
    ) -> Optional[Path]:
        """HTML/JSON report files plus the standalone sibling
        functional_outcome_*.json (kept for backward compatibility —
        launcher.py also writes it independently), all rendering the same
        already-computed `sections` bundle rather than recomputing any of
        it themselves."""
        html_path = None
        if self._cfg.report_html:
            html_path = HTMLReporter().generate(
                self._results, self._run_start, self._run_end,
                sections=sections, blueprint=blueprint, plan=plan,
            )
            self._last_html_report = html_path
            self._logger.info(f"HTML Report → {html_path.name}")

        if self._cfg.report_json:
            json_path = JSONReporter().generate(
                self._results, self._run_start, self._run_end,
                sections=sections, blueprint=blueprint, plan=plan,
            )
            self._logger.info(f"JSON Report → {json_path.name}")

        from engines.functional_outcome import report as fove_report
        fove_path = fove_report.write_report(
            sections.functional_outcome, self._cfg.reports_dir, self._run_start,
        )
        if fove_path:
            self._logger.info(f"Functional Outcome Report → {fove_path.name}")

        return html_path

    def _push_sections_to_gui(self, blueprint, plan, sections: ReportSections) -> None:
        """Feeds the same already-computed sections to the Run page's
        Right Panel — no recomputation, and (for ai_assessment/
        root_cause_analysis) only pushed when that layer was actually
        enabled for this run, same as before this phase."""
        self._run_page.update_functional_outcome(sections.functional_outcome)
        self._run_page.update_self_evaluation(sections.self_evaluation)
        self._run_page.refresh_flight_recorder_status()
        self._run_page.refresh_developer_mode(blueprint, plan)

    # ── Helpers ───────────────────────────────────────────────────────────
    @staticmethod
    def _open_path(path: Path) -> None:
        try:
            if sys.platform == "win32":
                os.startfile(str(path))
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except Exception:
            pass

    def _on_close(self) -> None:
        if self._run_thread and self._run_thread.is_alive():
            if messagebox.askyesno(
                "Quit",
                "Automation is running. Stop and quit?",
                parent=self,
            ):
                if self._runner:
                    self._runner.stop()
                self.destroy()
        elif self._discovery_compare_thread and self._discovery_compare_thread.is_alive():
            # DiscoveryRunner has no pause/stop control (discovery is a
            # single fast pass, not a long per-variant loop) — quitting
            # just abandons its daemon thread/Chrome session, same as
            # closing the app mid-launch always could before this feature.
            if messagebox.askyesno(
                "Quit",
                "Discovery Compare is running. Quit anyway?",
                parent=self,
            ):
                self.destroy()
        else:
            self.destroy()
