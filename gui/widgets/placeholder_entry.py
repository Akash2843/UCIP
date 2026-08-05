"""
UCIP GUI
gui/widgets/placeholder_entry.py — a plain tk.Entry with muted-color
placeholder-text emulation (tk.Entry has no native `placeholder_text`,
unlike CTkEntry).

Same shown/cleared-on-focus pattern already used by
gui/panels/console_panel.py's filter field and gui/panels/topbar_panel.py's
URL field — extracted here for the search-box call sites
(discovery_compare_page.py, history_page.py, reports_page.py) that trace()
the bound StringVar for live filtering, where the placeholder text must
never leak into that var's value.

Public API
----------
entry = PlaceholderEntry(parent, textvariable=var, placeholder="Search…", **kwargs)
entry.get_filter_text() -> str   # "" while the placeholder is showing
"""
from __future__ import annotations

import tkinter as tk

from gui.themes.palette import Theme


class PlaceholderEntry(tk.Entry):
    def __init__(self, parent, textvariable: tk.StringVar, placeholder: str,
                 **kwargs) -> None:
        # highlightthickness alone renders no visible border on this Tk
        # build unless highlightbackground is also set — call sites that
        # passed highlightthickness=1 with no colour rendered borderless.
        kwargs.setdefault("highlightthickness", 1)
        kwargs.setdefault("highlightbackground", Theme.CARD_BORDER)
        kwargs.setdefault("bg", Theme.CARD_BG)
        kwargs.setdefault("fg", Theme.TEXT)
        super().__init__(parent, textvariable=textvariable, **kwargs)
        self._var = textvariable
        self._placeholder = placeholder
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        self._showing_placeholder = False
        self._apply_placeholder()

    def _apply_placeholder(self) -> None:
        if not self._var.get():
            self._showing_placeholder = True
            self.insert(0, self._placeholder)

    def _on_focus_in(self, _event=None) -> None:
        if self._showing_placeholder:
            self.delete(0, tk.END)
            self._showing_placeholder = False

    def _on_focus_out(self, _event=None) -> None:
        if not self.get():
            self._apply_placeholder()

    def get_filter_text(self) -> str:
        """Live-filter callers should read this, not the raw StringVar,
        so the placeholder string is never mistaken for real filter
        input. Compares the live text against the placeholder rather than
        trusting the `_showing_placeholder` flag alone — that flag is only
        updated by focus events, so any programmatic .insert()/.delete()
        (e.g. tests, or a future "clear filter" button) could otherwise
        leave it stale."""
        current = self._var.get()
        return "" if current == self._placeholder else current
