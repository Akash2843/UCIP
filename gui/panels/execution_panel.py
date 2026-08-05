"""
UCIP GUI
gui/panels/execution_panel.py — Execution Status panel (Run page, main
workspace, CustomTkinter).

Public API (unchanged):
  reset()
  update_progress(percent, variant, module, eta_seconds, threads)
  increment_pass()
  increment_fail()
  increment_warning()
  increment_skip()
"""
from __future__ import annotations

import tkinter as tk

from gui.themes.palette import Theme
from gui.widgets.stat_card import StatCard as _StatCard
from gui.widgets.mini_progress_bar import MiniProgressBar as _MiniProgressBar

_HEAD_FONT  = Theme.FONT_SUBHEAD
_LBL_FONT   = Theme.FONT_SMALL
_PCT_FONT   = (Theme.FONT_FAMILY, 13, "bold")


class ExecutionPanel(tk.Frame):
    """Execution Status strip — the top of the Run page's main workspace."""

    def __init__(self, parent, **kwargs) -> None:
        kwargs.setdefault("bg", Theme.CARD_BG)
        kwargs.setdefault("highlightthickness", 1)
        kwargs.setdefault("highlightbackground", Theme.CARD_BORDER)
        super().__init__(parent, **kwargs)
        self._pass_count = 0
        self._fail_count = 0
        self._warning_count = 0
        self._skip_count = 0
        self._build()

    # ── Layout ────────────────────────────────────────────────────────────
    def _build(self) -> None:
        tk.Label(
            self, text="EXECUTION STATUS", font=_HEAD_FONT, anchor="w",
            bg=Theme.CARD_BG, fg=Theme.TEXT,
        ).pack(fill=tk.X, padx=Theme.SPACE_MD + 2, pady=(Theme.SPACE_MD, 4))

        # ── Row 1: progress bar + percentage
        prog_frame = tk.Frame(self, bg=Theme.CARD_BG)
        prog_frame.pack(fill=tk.X, padx=Theme.SPACE_MD + 2, pady=(4, 4))

        self._pct_lbl = tk.Label(
            prog_frame, text="0%",
            font=_PCT_FONT,
            width=7, anchor="e",  # fits "100.0%" (the longest real value)
            bg=Theme.CARD_BG, fg=Theme.TEXT,
        )
        self._pct_lbl.pack(side=tk.RIGHT)

        self._progress_bar = _MiniProgressBar(
            prog_frame,
            height=14,
        )
        self._progress_bar.set(0)
        self._progress_bar.pack(fill=tk.X, expand=True, side=tk.LEFT, padx=(0, 10))

        # ── Row 2: current website / browser / variant / module
        meta_row = tk.Frame(self, bg=Theme.CARD_BG)
        meta_row.pack(fill=tk.X, padx=Theme.SPACE_MD + 2, pady=(0, 6))

        self._variant_lbl = tk.Label(
            meta_row, text="Variant: —",
            font=_HEAD_FONT, anchor="w",
            bg=Theme.CARD_BG, fg=Theme.TEXT,
        )
        self._variant_lbl.pack(side=tk.LEFT)

        self._module_lbl = tk.Label(
            meta_row, text="Module: —",
            font=_LBL_FONT, anchor="w",
            bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
        )
        self._module_lbl.pack(side=tk.LEFT, padx=(14, 0))

        self._threads_lbl = tk.Label(
            meta_row, text="Threads: 0",
            font=_LBL_FONT,
            bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
        )
        self._threads_lbl.pack(side=tk.RIGHT)

        self._eta_lbl = tk.Label(
            meta_row, text="ETA: —",
            font=_LBL_FONT,
            bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
        )
        self._eta_lbl.pack(side=tk.RIGHT, padx=(0, 16))

        # ── Row 3: stat cards
        cards_row = tk.Frame(self, bg=Theme.CARD_BG)
        cards_row.pack(fill=tk.X, padx=Theme.SPACE_MD + 2, pady=(0, Theme.SPACE_MD + 2))

        self._pass_card = _StatCard(cards_row, "PASS", width=90)
        self._pass_card.pack(side=tk.LEFT, padx=(0, 8))

        self._fail_card = _StatCard(cards_row, "FAIL", width=90)
        self._fail_card.pack(side=tk.LEFT, padx=(0, 8))

        self._warning_card = _StatCard(cards_row, "WARNING", width=90)
        self._warning_card.pack(side=tk.LEFT, padx=(0, 8))

        self._skip_card = _StatCard(cards_row, "SKIP", width=90)
        self._skip_card.pack(side=tk.LEFT)

    # ── Public API ────────────────────────────────────────────────────────
    def reset(self) -> None:
        """Zero all counters and reset the progress bar."""
        self._pass_count = self._fail_count = self._warning_count = self._skip_count = 0
        self._progress_bar.set(0)
        self._pct_lbl.configure(text="0%")
        self._variant_lbl.configure(text="Variant: —")
        self._module_lbl.configure(text="Module: —")
        self._eta_lbl.configure(text="ETA: —")
        self._threads_lbl.configure(text="Threads: 0")
        self._pass_card.set_value("0")
        self._fail_card.set_value("0")
        self._warning_card.set_value("0")
        self._skip_card.set_value("0")

    def update_progress(
        self,
        percent: float,
        variant: str = "",
        module: str = "",
        eta_seconds: float = 0.0,
        threads: int = 1,
    ) -> None:
        """Call on the main thread only (schedule via after(0, …))."""
        clamped = min(percent, 100.0)
        self._progress_bar.set(clamped / 100.0)
        self._pct_lbl.configure(text=f"{percent:.1f}%")

        if variant:
            self._variant_lbl.configure(text=f"Variant: {variant}")
        if module:
            self._module_lbl.configure(text=f"Module: {module}")

        if eta_seconds > 0:
            m, s = divmod(int(eta_seconds), 60)
            self._eta_lbl.configure(text=f"ETA: {m:02d}:{s:02d}")
        else:
            self._eta_lbl.configure(text="ETA: —")

        self._threads_lbl.configure(text=f"Threads: {threads}")

    def increment_pass(self) -> None:
        self._pass_count += 1
        self._pass_card.set_value(str(self._pass_count))

    def increment_fail(self) -> None:
        self._fail_count += 1
        self._fail_card.set_value(str(self._fail_count))

    def increment_warning(self) -> None:
        self._warning_count += 1
        self._warning_card.set_value(str(self._warning_count))

    def increment_skip(self) -> None:
        self._skip_count += 1
        self._skip_card.set_value(str(self._skip_count))
