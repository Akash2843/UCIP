"""
UCIP GUI
gui/widgets/stat_card.py — small dashboard card: label + large counter/value.

Extracted from gui/panels/execution_panel.py's private _StatCard once a
second caller (gui/pages/insights_page.py, for the Discovery Coverage
Analyzer's percentages) needed the exact same widget — promoted to a
shared widget rather than duplicated, per the smallest-real-abstraction
rule. Execution Panel's own appearance/behaviour is unchanged; this is a
pure extraction.

Public API
----------
StatCard(parent, label: str, **kwargs)
set_value(value: str)
"""
from __future__ import annotations

import tkinter as tk

from gui.themes.palette import Theme

_CARD_LBL = Theme.FONT_SMALL
_VAL_FONT = Theme.FONT_BIG_STAT


class StatCard(tk.Frame):
    """Small dashboard card: label + large counter/value."""

    def __init__(self, parent, label: str, **kwargs) -> None:
        # No border config previously — cards had no visible boundary at
        # all, so a row of stat cards read as bare floating numbers.
        kwargs.setdefault("bg", Theme.CARD_BG)
        kwargs.setdefault("highlightthickness", 1)
        kwargs.setdefault("highlightbackground", Theme.CARD_BORDER)
        # A caller-supplied fixed width/height (e.g. a row of same-size
        # stat cards) is meaningless on a tk.Frame unless propagation is
        # disabled -- otherwise a wider child (a longer label like
        # "WARNING" vs "PASS") silently grows the frame past the
        # requested width, breaking the "all cards the same size" contract
        # every caller actually wants. Enforced here once, centrally,
        # rather than requiring every call site to remember it.
        has_fixed_size = "width" in kwargs or "height" in kwargs
        super().__init__(parent, **kwargs)
        if has_fixed_size:
            self.pack_propagate(False)
        tk.Label(
            self, text=label,
            font=_CARD_LBL, bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
            wraplength=kwargs.get("width", 0) or None,
        ).pack(pady=(Theme.SPACE_MD - 2, 0))
        self._val = tk.Label(
            self, text="0",
            font=_VAL_FONT, bg=Theme.CARD_BG, fg=Theme.TEXT,
        )
        self._val.pack(pady=(2, Theme.SPACE_MD - 2))

    def set_value(self, value: str) -> None:
        self._val.configure(text=value)
