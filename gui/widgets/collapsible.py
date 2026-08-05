"""
UCIP GUI
gui/widgets/collapsible.py — a titled section with a click-to-collapse
header, used throughout the Right Panel (Discovery Summary, Capability
Summary, Flight Recorder Status, Warnings, Recommendations, Developer Mode).

Public API
----------
section = CollapsibleSection(parent, title="Discovery Summary")
section.pack(fill=tk.X, ...)
tk.Label(section.body, text="...").pack(...)   # add content to .body
section.set_badge("12")                             # optional count badge
section.set_expanded(True/False)
"""
from __future__ import annotations

import tkinter as tk

from gui.themes.palette import Theme


_TITLE_FONT = Theme.FONT_SUBHEAD
_BADGE_FONT = (Theme.FONT_FAMILY, 9, "bold")


class CollapsibleSection(tk.Frame):
    def __init__(self, parent, title: str, *, start_expanded: bool = True, **kwargs) -> None:
        # highlightthickness alone renders no visible border on this Tk
        # build unless highlightbackground is also set — without it every
        # section ran together with no visible boundary between them.
        kwargs.setdefault("bg", Theme.CARD_BG)
        kwargs.setdefault("highlightthickness", 1)
        kwargs.setdefault("highlightbackground", Theme.CARD_BORDER)
        super().__init__(parent, **kwargs)

        self._expanded = start_expanded

        header = tk.Frame(self, height=32, bg=Theme.CARD_BG)
        header.pack(fill=tk.X, padx=2, pady=(2, 0))
        header.pack_propagate(False)
        header.bind("<Button-1>", lambda _e: self.toggle())

        self._chevron = tk.Label(
            header, text="▾" if start_expanded else "▸",
            # width=2 for a single glyph -- the previous width=16 measured
            # ~134px on this Tk build, leaving a wide dead gap between the
            # chevron and the section title on every collapsible panel.
            font=_TITLE_FONT, width=2, bg=Theme.CARD_BG, fg=Theme.TEXT,
        )
        self._chevron.pack(side=tk.LEFT, padx=(8, 2))
        self._chevron.bind("<Button-1>", lambda _e: self.toggle())

        self._title_lbl = tk.Label(
            header, text=title, font=_TITLE_FONT, anchor="w",
            bg=Theme.CARD_BG, fg=Theme.TEXT,
        )
        self._title_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._title_lbl.bind("<Button-1>", lambda _e: self.toggle())

        self._badge = tk.Label(
            header, text="", font=_BADGE_FONT, bg=Theme.CARD_BG, fg=Theme.ACCENT,
        )
        self._badge.pack(side=tk.RIGHT, padx=(0, 10))

        self.body = tk.Frame(self, bg=Theme.CARD_BG)
        if start_expanded:
            self.body.pack(fill=tk.X, expand=True, padx=Theme.SPACE_SM, pady=(2, Theme.SPACE_SM))

    # ── Public API ────────────────────────────────────────────────────────
    def toggle(self) -> None:
        self.set_expanded(not self._expanded)

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = expanded
        if expanded:
            self.body.pack(fill=tk.X, expand=True, padx=Theme.SPACE_SM, pady=(2, Theme.SPACE_SM))
            self._chevron.configure(text="▾")
        else:
            self.body.pack_forget()
            self._chevron.configure(text="▸")

    def set_title(self, text: str) -> None:
        self._title_lbl.configure(text=text)

    def set_badge(self, text: str) -> None:
        self._badge.configure(text=text)

    def clear(self) -> None:
        for child in self.body.winfo_children():
            child.destroy()
