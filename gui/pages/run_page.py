"""
UCIP GUI
gui/pages/run_page.py — the live execution monitoring page.

Single linear, vertically-scrolling column (one shared scrollbar for the
whole page), top to bottom:
  Execution Status + Execution Summary
  Right Panel (Discovery/Capability/Flight Recorder/Warnings/
               Recommendations/Developer Mode)
  Console (Logs)
  Execution Timeline

No panes, no collapse toggles — Right Panel/Console/Timeline all flow
inline; only Console and Timeline get a fixed pixel height (so their own
content doesn't fight the outer scrollbar), everything else sizes to
its content.

Public API
----------
reset()
update_progress(percent, variant, module, eta_seconds, threads)
increment_pass() / increment_fail() / increment_warning() / increment_skip()
update_results(results)                 -- Execution Summary + Timeline + Warnings
update_blueprint(blueprint)             -- Discovery Summary + Timeline phases
update_plan(plan)                       -- Capability Summary
update_self_evaluation(evaluation)      -- post-run refinement
update_functional_outcome(fove_section) -- FOVE regression findings -> Warnings
refresh_flight_recorder_status()
refresh_developer_mode(blueprint, plan)
console_panel                           -- public attribute, for logger wiring
"""
from __future__ import annotations

import tkinter as tk
from typing import Callable, Optional

from gui.themes.palette import Theme
from gui.widgets.card import make_card
from gui.panels.execution_panel import ExecutionPanel
from gui.panels.console_panel import ConsolePanel
from gui.panels.timeline_panel import TimelinePanel
from gui.panels.right_panel import RightPanel
from gui.widgets.stable_scroll import StableScrollableFrame

_HEAD_FONT = Theme.FONT_SUBHEAD
_LBL_FONT  = Theme.FONT_SMALL

_STATUS_COLOUR = {
    "PASS": Theme.SUCCESS, "FAIL": Theme.DANGER,
    "WARNING": Theme.WARNING, "SKIP": Theme.WARNING,
}

_CONSOLE_HEIGHT  = 260
_TIMELINE_HEIGHT = 220


class RunPage(tk.Frame):
    def __init__(
        self,
        parent,
        on_open_snapshots_folder: Optional[Callable] = None,
        on_open_logs_folder: Optional[Callable] = None,
        **kwargs) -> None:
        kwargs.setdefault("bg", Theme.APP_BG)
        super().__init__(parent, **kwargs)

        self._on_open_snapshots_folder = on_open_snapshots_folder
        self._on_open_logs_folder = on_open_logs_folder

        self._build()

    # ── Layout ────────────────────────────────────────────────────────────
    def _build(self) -> None:
        # Single linear, vertically-scrolling column — one shared scrollbar
        # for the whole page. No panes, no collapse toggles.
        self._scroll = StableScrollableFrame(self, bg=Theme.APP_BG)
        self._scroll.pack(fill=tk.BOTH, expand=True, padx=Theme.SPACE_SM, pady=Theme.SPACE_SM)

        self.execution_panel = ExecutionPanel(self._scroll)
        self.execution_panel.pack(fill=tk.X, pady=(0, Theme.SPACE_SM))

        self.summary_container = make_card(self._scroll)
        self.summary_container.pack(fill=tk.X, pady=(0, Theme.SPACE_SM))
        self._render_summary_empty()

        # RightPanel is a plain tk.Frame (see gui/panels/right_panel.py) —
        # its sections flow directly into this same scroll column instead
        # of scrolling independently.
        self.right_panel = RightPanel(self._scroll, open_path_callback=self._on_open_snapshots_folder,
                                       bg=Theme.APP_BG)
        self.right_panel.pack(fill=tk.X, pady=(0, Theme.SPACE_SM))

        tk.Label(self._scroll, text="CONSOLE", font=_HEAD_FONT, anchor="w",
                  bg=Theme.APP_BG, fg=Theme.TEXT).pack(
            fill=tk.X, pady=(4, 4)
        )
        console_holder = tk.Frame(self._scroll, height=_CONSOLE_HEIGHT, bg=Theme.APP_BG)
        console_holder.pack(fill=tk.X, pady=(0, Theme.SPACE_SM))
        console_holder.pack_propagate(False)
        self.console_panel = ConsolePanel(console_holder, on_open_logs_folder=self._on_open_logs_folder)
        self.console_panel.pack(fill=tk.BOTH, expand=True)

        tk.Label(self._scroll, text="EXECUTION TIMELINE", font=_HEAD_FONT, anchor="w",
                  bg=Theme.APP_BG, fg=Theme.TEXT).pack(
            fill=tk.X, pady=(4, 4)
        )
        timeline_holder = tk.Frame(
            self._scroll, height=_TIMELINE_HEIGHT, bg=Theme.CARD_BG,
            highlightthickness=1, highlightbackground=Theme.CARD_BORDER,
        )
        timeline_holder.pack(fill=tk.X, pady=(0, Theme.SPACE_SM))
        timeline_holder.pack_propagate(False)
        self.timeline_panel = TimelinePanel(timeline_holder)
        self.timeline_panel.pack(fill=tk.BOTH, expand=True)

    def _render_summary_empty(self) -> None:
        for child in self.summary_container.winfo_children():
            child.destroy()
        tk.Label(
            self.summary_container, text="Execution Summary will appear here once a run completes.",
            font=_LBL_FONT, bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED).pack(anchor="w", pady=Theme.SPACE_SM)

    # ── Public API ────────────────────────────────────────────────────────
    def reset(self) -> None:
        self.execution_panel.reset()
        self.right_panel.reset()
        self.timeline_panel.reset()
        self._render_summary_empty()

    def update_progress(self, percent: float, variant: str = "", module: str = "",
                         eta_seconds: float = 0.0, threads: int = 1) -> None:
        self.execution_panel.update_progress(percent, variant, module, eta_seconds, threads)

    def increment_pass(self) -> None:
        self.execution_panel.increment_pass()

    def increment_fail(self) -> None:
        self.execution_panel.increment_fail()

    def increment_warning(self) -> None:
        self.execution_panel.increment_warning()

    def increment_skip(self) -> None:
        self.execution_panel.increment_skip()

    def update_results(self, results: list) -> None:
        from reports.summary import summarize
        for child in self.summary_container.winfo_children():
            child.destroy()
        if not results:
            self._render_summary_empty()
            return

        summary = summarize(results)
        header = tk.Frame(self.summary_container, bg=Theme.CARD_BG)
        header.pack(fill=tk.X, pady=(0, Theme.SPACE_SM))
        tk.Label(
            header, text="EXECUTION SUMMARY", font=_HEAD_FONT, anchor="w",
            bg=Theme.CARD_BG, fg=Theme.TEXT).pack(side=tk.LEFT)
        tk.Label(
            header,
            text=(f"{summary.passed} PASS · {summary.failed} FAIL · "
                  f"{summary.warned} WARNING · {summary.skipped} SKIP · {summary.pass_rate}"),
            font=_LBL_FONT, bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED).pack(side=tk.RIGHT)

        for r in results:
            if getattr(r, "synthetic", False):
                continue
            row = tk.Frame(self.summary_container, bg=Theme.CARD_BG)
            row.pack(fill=tk.X, pady=2)
            # width=9 fits the longest real status ("WARNING", 7 chars)
            # with a little padding -- the previous width=50 measured
            # ~360px on this Tk build, stranding the variant name column
            # far to the right of its status.
            tk.Label(row, text=r.status, font=(Theme.FONT_FAMILY, 9, "bold"), width=9,
                      bg=Theme.CARD_BG, fg=_STATUS_COLOUR.get(r.status, Theme.TEXT)).pack(
                side=tk.LEFT, padx=Theme.SPACE_SM, pady=Theme.SPACE_XS + 2
            )
            tk.Label(row, text=r.variant_name, font=_LBL_FONT, anchor="w",
                      bg=Theme.CARD_BG, fg=Theme.TEXT).pack(
                side=tk.LEFT, fill=tk.X, expand=True
            )
            mod_summary = ", ".join(f"{name}={m.get('status')}" for name, m in (r.modules or {}).items())
            if mod_summary:
                tk.Label(
                    row, text=mod_summary, font=Theme.FONT_TINY, anchor="e",
                    bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED).pack(side=tk.RIGHT, padx=Theme.SPACE_SM)

        if summary.once_per_run:
            once_txt = ", ".join(f"{s['name']}={s['status']}" for s in summary.once_per_run)
            tk.Label(
                self.summary_container, text=f"Once-per-run: {once_txt}",
                font=_LBL_FONT, bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED).pack(anchor="w", pady=(Theme.SPACE_SM, 0))

        self.timeline_panel.update_variants(results)
        self.right_panel.update_warnings(results)

    def update_blueprint(self, blueprint) -> None:
        self.right_panel.update_blueprint(blueprint)
        if blueprint is not None:
            self.timeline_panel.update_phases(blueprint.phase_records)

    def update_plan(self, plan) -> None:
        self.right_panel.update_plan(plan)

    def update_self_evaluation(self, evaluation: dict) -> None:
        self.right_panel.update_self_evaluation(evaluation)

    def update_functional_outcome(self, fove_section: dict) -> None:
        self.right_panel.update_functional_outcome(fove_section)

    def refresh_flight_recorder_status(self) -> None:
        self.right_panel.refresh_flight_recorder_status()

    def refresh_developer_mode(self, blueprint, plan) -> None:
        self.right_panel.refresh_developer_mode(blueprint, plan)
