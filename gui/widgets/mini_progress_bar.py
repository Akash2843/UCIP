"""
UCIP GUI
gui/widgets/mini_progress_bar.py — MiniProgressBar: a minimal determinate
progress bar built from two plain tk.Frame widgets (track + fill, the fill
resized via .place(relwidth=...)), replacing ctk.CTkProgressBar.

Same pattern as gui/pages/performance_page.py's _BarChart bar segments —
extracted here once a second caller (gui/panels/execution_panel.py) needed
the same determinate-progress-bar widget, rather than duplicating it.

Public API
----------
MiniProgressBar(parent, height=14, **kwargs)
set(fraction: float)   # 0.0 .. 1.0, same as CTkProgressBar.set()
"""
from __future__ import annotations

import tkinter as tk

from gui.themes.palette import Theme

# The fill needs to visibly contrast with the track or the bar is
# indistinguishable from empty — this is the widget's actual function,
# not decoration (same reasoning as the kept chart-fill colors elsewhere).
# Uses the shared accent (not a standalone gray) so the progress bar reads
# as the same "in-progress" affordance as everything else accent-colored.
_FILL = Theme.ACCENT
_TRACK = Theme.BTN_SECONDARY_BG


class MiniProgressBar(tk.Frame):
    def __init__(self, parent, height: int = 14, fill_color: str = _FILL, **kwargs) -> None:
        kwargs.setdefault("bg", _TRACK)
        kwargs.setdefault("highlightthickness", 1)
        kwargs.setdefault("highlightbackground", Theme.CARD_BORDER)
        super().__init__(parent, height=height, **kwargs)
        self.pack_propagate(False)
        self._fill = tk.Frame(self, bg=fill_color)
        self._fraction = 0.0

    def set(self, fraction: float) -> None:
        self._fraction = max(0.0, min(1.0, fraction))
        if self._fraction <= 0:
            self._fill.place_forget()
        else:
            self._fill.place(relx=0, rely=0, relwidth=self._fraction, relheight=1)
