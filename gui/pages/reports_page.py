"""
UCIP GUI
gui/pages/reports_page.py — browse generated reports.

There is no report index/database anywhere in the backend — this page is a
listing of Settings().reports_dir (report_YYYYMMDD_HHMMSS.{html,json} pairs,
exactly what reports/html_reporter.py and reports/json_reporter.py already
write), the same trust level as today's existing Open Report / Clear
Reports toolbar buttons.

Public API
----------
refresh()
"""
from __future__ import annotations

import re
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox
from typing import Callable, Optional

from gui.themes.palette import Theme
from gui.widgets.buttons import make_button
from gui.widgets.card import cap_card_width
from gui.widgets.stable_scroll import StableScrollableFrame
from gui.widgets.placeholder_entry import PlaceholderEntry

_STAMP_RE = re.compile(r"report_(\d{8}_\d{6})")
_HEAD_FONT = Theme.FONT_HEAD
_LBL_FONT  = Theme.FONT_SMALL
_ROW_FONT  = Theme.FONT_SMALL


def _parse_stamp(stem: str) -> Optional[datetime]:
    m = _STAMP_RE.search(stem)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1), "%Y%m%d_%H%M%S")
    except ValueError:
        return None


class ReportsPage(tk.Frame):
    _MAX_ROWS = 100  # cap rendered rows so a long-lived project with
    # hundreds of past reports doesn't make this page sluggish to open

    def __init__(
        self,
        parent,
        reports_dir_provider: Callable[[], Path],
        open_path_callback: Callable[[Path], None],
        on_clear_reports: Optional[Callable] = None,
        **kwargs) -> None:
        kwargs.setdefault("bg", Theme.APP_BG)
        super().__init__(parent, **kwargs)
        self._reports_dir = reports_dir_provider
        self._open_path = open_path_callback
        self._on_clear = on_clear_reports
        self._search_var = tk.StringVar(value="")
        self._build()
        self.refresh()

    # ── Layout ────────────────────────────────────────────────────────────
    def _build(self) -> None:
        tk.Label(self, text="Reports", font=_HEAD_FONT, anchor="w",
                  bg=Theme.APP_BG, fg=Theme.TEXT).pack(
            fill=tk.X, padx=Theme.SPACE_XL, pady=(Theme.SPACE_XL, 4)
        )

        toolbar = tk.Frame(self, bg=Theme.APP_BG)
        toolbar.pack(fill=tk.X, padx=Theme.SPACE_XL, pady=(0, Theme.SPACE_MD))

        self._search_entry = PlaceholderEntry(
            toolbar, textvariable=self._search_var, placeholder="Filter by filename…",
            font=_LBL_FONT, width=30,
        )
        self._search_entry.pack(side=tk.LEFT, ipady=4)
        self._search_var.trace_add("write", lambda *_: self.refresh())

        make_button(toolbar, text="Open Folder", command=self._open_folder, variant="secondary").pack(
            side=tk.RIGHT, padx=(Theme.SPACE_SM, 0)
        )
        make_button(toolbar, text="Clear All", command=self._clear_all, variant="secondary").pack(
            side=tk.RIGHT
        )

        self._list = StableScrollableFrame(self, bg=Theme.APP_BG)
        self._list.pack(fill=tk.BOTH, expand=True, padx=Theme.SPACE_XL, pady=(0, Theme.SPACE_LG))

        # Each report row is a filename + three small action buttons, not
        # a wide table -- on an ultra-wide/1920px+ window, letting rows
        # stretch edge-to-edge just strands those buttons far from the
        # filename they act on instead of "using the space".
        cap_card_width(toolbar, self)
        cap_card_width(self._list, self)

    def _open_folder(self) -> None:
        self._open_path(self._reports_dir())

    def _clear_all(self) -> None:
        if not messagebox.askyesno("Clear Reports", "Delete all HTML and JSON report files?", parent=self):
            return
        if self._on_clear:
            self._on_clear()
        self.refresh()

    # ── Public API ────────────────────────────────────────────────────────
    def refresh(self) -> None:
        for child in self._list.winfo_children():
            child.destroy()

        reports_dir = self._reports_dir()
        htmls = sorted(reports_dir.glob("*.html"), key=lambda p: p.stem, reverse=True)
        term = self._search_entry.get_filter_text().strip().lower()
        if term:
            htmls = [html for html in htmls if term in html.name.lower()]
        total_matching = len(htmls)
        htmls = htmls[: self._MAX_ROWS]

        rows = 0
        for html in htmls:
            stamp = _parse_stamp(html.stem)
            json_path = html.with_suffix(".json")
            self._row(html, json_path if json_path.exists() else None, stamp)
            rows += 1

        if total_matching > self._MAX_ROWS:
            tk.Label(
                self._list,
                text=f"Showing the {self._MAX_ROWS} most recent reports of {total_matching} total. "
                     "Use the filter to narrow down older ones.",
                font=_LBL_FONT, bg=Theme.APP_BG, fg=Theme.TEXT_MUTED).pack(pady=(Theme.SPACE_SM, 0))

        if rows == 0:
            tk.Label(
                self._list, text="No reports found." if not term else "No reports match the filter.",
                font=_LBL_FONT, bg=Theme.APP_BG, fg=Theme.TEXT_MUTED).pack(pady=Theme.SPACE_LG)

    def _row(self, html: Path, json_path: Optional[Path], stamp: Optional[datetime]) -> None:
        row = tk.Frame(self._list, bg=Theme.CARD_BG,
                        highlightthickness=1, highlightbackground=Theme.CARD_BORDER)
        row.pack(fill=tk.X, pady=3)

        label = stamp.strftime("%Y-%m-%d %H:%M:%S") if stamp else html.stem
        tk.Label(row, text=label, font=_ROW_FONT, anchor="w",
                  bg=Theme.CARD_BG, fg=Theme.TEXT).pack(
            side=tk.LEFT, padx=(Theme.SPACE_MD, Theme.SPACE_SM), pady=Theme.SPACE_SM
        )

        make_button(row, text="Delete",
                      command=lambda: self._delete(html, json_path), variant="small").pack(
            side=tk.RIGHT, padx=(4, Theme.SPACE_MD)
        )
        if json_path:
            make_button(row, text="Open JSON",
                          command=lambda: self._open_path(json_path), variant="small").pack(
                side=tk.RIGHT, padx=4
            )
        make_button(row, text="Open HTML",
                      command=lambda: self._open_path(html), variant="small").pack(
            side=tk.RIGHT, padx=4
        )

    def _delete(self, html: Path, json_path: Optional[Path]) -> None:
        if not messagebox.askyesno("Delete Report", f"Delete {html.name}?", parent=self):
            return
        html.unlink(missing_ok=True)
        if json_path:
            json_path.unlink(missing_ok=True)
        self.refresh()
