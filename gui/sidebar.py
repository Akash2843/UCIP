"""
UCIP GUI
gui/sidebar.py — left navigation rail (plain Tkinter).

Public API
----------
Sidebar(parent, on_navigate=callback(key: str))
select(key: str)   — programmatically highlight a destination (e.g. on boot)
"""
from __future__ import annotations

import tkinter as tk
from typing import Callable, Optional

from gui.themes.palette import Theme
from gui.widgets.buttons import make_nav_button, configure_nav_state

_ITEMS = [
    ("dashboard", "Dashboard"),
    ("run",       "Run"),
    ("reports",   "Reports"),
    ("discovery_compare", "Discovery"),
    ("settings",  "Settings"),
]


class Sidebar(tk.Frame):
    def __init__(self, parent, on_navigate: Optional[Callable[[str], None]] = None, **kwargs) -> None:
        kwargs.setdefault("width", 190)
        kwargs.setdefault("bg", Theme.APP_BG)
        super().__init__(parent, **kwargs)
        self.pack_propagate(False)

        self._on_navigate = on_navigate
        self._buttons: dict[str, tk.Button] = {}
        self._accent_bars: dict[str, tk.Frame] = {}
        self._active = ""
        self._build()

    # ── Layout ────────────────────────────────────────────────────────────
    def _build(self) -> None:
        logo = tk.Frame(self, bg=Theme.APP_BG)
        logo.pack(fill=tk.X, padx=16, pady=(18, 12))

        col = tk.Frame(logo, bg=Theme.APP_BG)
        col.pack(side=tk.LEFT)
        tk.Label(
            col, text="UCIP", font=(Theme.FONT_FAMILY, 14, "bold"),
            bg=Theme.APP_BG, fg=Theme.TEXT,
        ).pack(anchor="w")
        tk.Label(
            col, text="MCAP engine v2.0", font=(Theme.FONT_FAMILY, 8),
            bg=Theme.APP_BG, fg=Theme.TEXT_MUTED,
        ).pack(anchor="w")

        tk.Frame(self, height=1, bg=Theme.CARD_BORDER).pack(
            fill=tk.X, padx=12, pady=(0, 10)
        )

        for key, label in _ITEMS:
            self._add_nav_button(key, label)

        # Spacer pushes everything above to the top
        tk.Frame(self, bg=Theme.APP_BG).pack(fill=tk.BOTH, expand=True)

        tk.Frame(self, height=1, bg=Theme.CARD_BORDER).pack(fill=tk.X, padx=12)
        tk.Label(
            self, text="Universal Configurator\nIntelligence Platform",
            font=(Theme.FONT_FAMILY, 8), justify=tk.LEFT,
            bg=Theme.APP_BG, fg=Theme.TEXT_MUTED,
        ).pack(anchor="w", padx=16, pady=10)

    def _add_nav_button(self, key: str, label: str) -> None:
        # tk.Button has no pixel `height` like CTkButton — wrap in a
        # fixed-height frame (pack_propagate(False)) for pixel-accurate
        # sizing. Selected state is shown via configure_nav_state() below
        # (accent-tinted fill + accent text + bold weight), plus a thin
        # accent bar on the leading edge so the active page is unmistakable
        # even at a glance, not just on close inspection.
        holder = tk.Frame(self, height=36, bg=Theme.APP_BG)
        holder.pack(fill=tk.X, padx=10, pady=2)
        holder.pack_propagate(False)

        bar = tk.Frame(holder, width=3, bg=Theme.APP_BG)
        bar.pack(side=tk.LEFT, fill=tk.Y)
        self._accent_bars[key] = bar

        btn = make_nav_button(
            holder, text=label,
            command=lambda k=key: self._select(k),
        )
        btn.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(6, 6), pady=6)
        self._buttons[key] = btn

    # ── Public API ────────────────────────────────────────────────────────
    def _select(self, key: str) -> None:
        self.select(key)
        if self._on_navigate:
            self._on_navigate(key)

    def select(self, key: str) -> None:
        for k, btn in self._buttons.items():
            is_active = (k == key)
            configure_nav_state(btn, active=is_active)
            self._accent_bars[k].configure(bg=Theme.ACCENT if is_active else Theme.APP_BG)
        self._active = key
