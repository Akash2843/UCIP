"""
UCIP GUI
gui/pages/dashboard_page.py — landing page.

Shows the in-memory summary of the last run this session (reports.summary
.RunSummary, same object gui/app.py already computes) and quick links. If no
run has happened yet this session, shows an honest empty state rather than
inventing data.

Public API
----------
update_summary(summary, when: datetime, html_report: Optional[Path])
reset()
"""
from __future__ import annotations

import tkinter as tk
from datetime import datetime
from typing import Callable, Optional

from gui.themes.palette import Theme
from gui.widgets.buttons import make_button
from gui.widgets.card import make_card, cap_card_width


_HEAD_FONT = Theme.FONT_HEAD
_SUB_FONT  = Theme.FONT_BODY
_CARD_HEAD = Theme.FONT_SUBHEAD
_LBL_FONT  = Theme.FONT_SMALL
_BIG_FONT  = Theme.FONT_BIG_STAT

_PASS_COLOUR = Theme.SUCCESS
_WARN_COLOUR = Theme.WARNING
_FAIL_COLOUR = Theme.DANGER


class DashboardPage(tk.Frame):
    def __init__(
        self,
        parent,
        on_go_run: Optional[Callable] = None,
        on_open_last_report: Optional[Callable] = None,
        on_open_reports_folder: Optional[Callable] = None,
        **kwargs) -> None:
        kwargs.setdefault("bg", Theme.APP_BG)
        super().__init__(parent, **kwargs)
        self._on_go_run = on_go_run
        self._on_open_last_report = on_open_last_report
        self._on_open_reports_folder = on_open_reports_folder
        self._build()

    # ── Layout ────────────────────────────────────────────────────────────
    def _build(self) -> None:
        tk.Label(
            self, text="Dashboard", font=_HEAD_FONT, anchor="w",
            bg=Theme.APP_BG, fg=Theme.TEXT,
        ).pack(fill=tk.X, padx=Theme.SPACE_XL, pady=(Theme.SPACE_XL, 2))
        tk.Label(
            self, text="Universal Configurator Intelligence Platform — overview",
            font=_SUB_FONT, anchor="w", bg=Theme.APP_BG, fg=Theme.TEXT_MUTED,
        ).pack(fill=tk.X, padx=Theme.SPACE_XL, pady=(0, Theme.SPACE_LG))

        self._card = make_card(self)
        self._card.pack(fill=tk.X, padx=Theme.SPACE_XL, pady=(0, Theme.SPACE_LG))
        self._render_empty()

        actions = tk.Frame(self, bg=Theme.APP_BG)
        actions.pack(fill=tk.X, padx=Theme.SPACE_XL, pady=(0, Theme.SPACE_LG))

        # Dashboard's content is a handful of narrow label/value rows, not
        # a table -- letting the card stretch edge-to-edge on a wide/
        # 1920px+ window just strands that content in the top-left corner
        # of a huge, mostly-empty card instead of "using the space".
        cap_card_width(self._card, self)
        cap_card_width(actions, self)

        make_button(
            actions, text="Go to Run", command=self._on_go_run,
            variant="primary",
        ).pack(side=tk.LEFT, padx=(0, Theme.SPACE_SM))

        make_button(
            actions, text="Open Last Report", command=self._on_open_last_report,
            variant="secondary",
        ).pack(side=tk.LEFT, padx=(0, Theme.SPACE_SM))

        make_button(
            actions, text="Open Reports Folder", command=self._on_open_reports_folder,
            variant="secondary",
        ).pack(side=tk.LEFT)

    def _render_empty(self) -> None:
        for child in self._card.winfo_children():
            child.destroy()
        tk.Label(
            self._card, text="No run yet this session",
            font=_CARD_HEAD, bg=Theme.CARD_BG, fg=Theme.TEXT,
        ).pack(anchor="w", padx=Theme.CARD_PADX, pady=(Theme.SPACE_LG, 2))
        tk.Label(
            self._card, text="Go to the Run page, paste a configurator URL, and press Run.",
            font=_LBL_FONT, bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
        ).pack(anchor="w", padx=Theme.CARD_PADX, pady=(0, Theme.SPACE_LG))

    # ── Public API ────────────────────────────────────────────────────────
    def reset(self) -> None:
        self._render_empty()

    def update_summary(self, summary, when: datetime) -> None:
        for child in self._card.winfo_children():
            child.destroy()

        tk.Label(
            self._card, text=f"Last Run — {when.strftime('%Y-%m-%d %H:%M:%S')}",
            font=_CARD_HEAD, bg=Theme.CARD_BG, fg=Theme.TEXT,
        ).pack(anchor="w", padx=Theme.CARD_PADX, pady=(Theme.SPACE_LG, Theme.SPACE_SM))

        row = tk.Frame(self._card, bg=Theme.CARD_BG)
        row.pack(fill=tk.X, padx=Theme.CARD_PADX, pady=(0, Theme.SPACE_SM))

        for label, value, colour in [
            ("PASS", summary.passed, _PASS_COLOUR),
            ("FAIL", summary.failed, _FAIL_COLOUR),
            ("SKIP", summary.skipped, _WARN_COLOUR),
            ("TOTAL", summary.total_variants, None),
        ]:
            cell = tk.Frame(row, bg=Theme.CARD_BG)
            cell.pack(side=tk.LEFT, padx=(0, 28))
            fg = colour if colour else Theme.TEXT
            tk.Label(cell, text=str(value), font=_BIG_FONT, bg=Theme.CARD_BG, fg=fg).pack()
            tk.Label(cell, text=label, font=_LBL_FONT, bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED).pack()

        tk.Label(
            self._card, text=f"Pass rate: {summary.pass_rate}", font=_LBL_FONT,
            bg=Theme.CARD_BG, fg=Theme.TEXT,
        ).pack(anchor="w", padx=Theme.CARD_PADX, pady=(0, 4))

        if summary.once_per_run:
            once_txt = ", ".join(f"{s['name']}={s['status']}" for s in summary.once_per_run)
            tk.Label(
                self._card, text=f"Once-per-run: {once_txt}", font=_LBL_FONT,
                bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
            ).pack(anchor="w", padx=Theme.CARD_PADX, pady=(0, Theme.SPACE_LG))
        else:
            tk.Label(self._card, text="", font=_LBL_FONT, bg=Theme.CARD_BG).pack(pady=(0, Theme.SPACE_SM))
