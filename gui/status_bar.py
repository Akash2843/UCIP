"""
UCIP GUI
gui/status_bar.py — Bottom status bar (plain Tkinter).

Displays: Framework Status | Variant | Module | Progress % | Timer | Clock |
Version. Timer uses after() on the main thread — no daemon threads.

Public API (unchanged):
  update(variant, module, pct)
  start_timer()
  stop_timer()
  reset_timer()
"""
from __future__ import annotations

import tkinter as tk
from datetime import datetime

from gui.themes.palette import Theme

_FONT  = Theme.FONT_SMALL
_BOLD  = (Theme.FONT_FAMILY, 9, "bold")
_MUTED = Theme.FONT_TINY

_VERSION = "v2.0"


class StatusBar(tk.Frame):
    """Slim status bar docked to the bottom of the main window."""

    def __init__(self, parent, **kwargs) -> None:
        kwargs.setdefault("height", 28)
        kwargs.setdefault("bg", Theme.CARD_BG)
        kwargs.setdefault("highlightthickness", 1)
        kwargs.setdefault("highlightbackground", Theme.CARD_BORDER)
        super().__init__(parent, **kwargs)
        self.pack_propagate(False)
        self._elapsed  = 0
        self._running  = False
        self._labels: dict[str, tk.Label] = {}
        self._build()
        self._clock_tick()

    # ── Layout ────────────────────────────────────────────────────────────
    def _build(self) -> None:
        # Left section: framework status indicator
        left = tk.Frame(self, bg=Theme.CARD_BG)
        left.pack(side=tk.LEFT, padx=(10, 0))

        self._status_dot = tk.Label(
            left, text="●",
            font=(Theme.FONT_FAMILY, 10, "bold"),
            bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
        )
        self._status_dot.pack(side=tk.LEFT, padx=(0, 4))

        self._state_lbl = tk.Label(
            left, text="READY",
            font=_BOLD, bg=Theme.CARD_BG, fg=Theme.TEXT,
        )
        self._state_lbl.pack(side=tk.LEFT)

        self._sep()

        # Variant / Module / Pct
        fields = [
            ("variant", "Variant: —"),
            ("module",  "Module: —"),
            ("pct",     "0%"),
        ]
        for key, default in fields:
            lbl = tk.Label(
                self, text=default,
                font=_FONT, bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
            )
            lbl.pack(side=tk.LEFT, padx=(0, 4))
            self._labels[key] = lbl
            self._sep()

        # Right section: version | clock | timer
        right = tk.Frame(self, bg=Theme.CARD_BG)
        right.pack(side=tk.RIGHT, padx=(0, 12))

        tk.Label(
            right, text=f"UCIP  ·  MCAP {_VERSION}",
            font=_MUTED, bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
        ).pack(side=tk.RIGHT, padx=(10, 0))

        self._sep_right(right)

        self._timer_lbl = tk.Label(
            right, text="00:00:00",
            font=_BOLD, bg=Theme.CARD_BG, fg=Theme.TEXT,
        )
        self._timer_lbl.pack(side=tk.RIGHT, padx=(0, 4))

        tk.Label(
            right, text="Elapsed:",
            font=_FONT, bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
        ).pack(side=tk.RIGHT)

        self._sep_right(right)

        self._clock_lbl = tk.Label(
            right, text="",
            font=_FONT, bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
        )
        self._clock_lbl.pack(side=tk.RIGHT, padx=(0, 8))

    def _sep(self) -> None:
        tk.Label(
            self, text=" │ ",
            font=_FONT, bg=Theme.CARD_BG, fg=Theme.CARD_BORDER,
        ).pack(side=tk.LEFT)

    def _sep_right(self, parent) -> None:
        tk.Label(
            parent, text=" │ ",
            font=_FONT, bg=Theme.CARD_BG, fg=Theme.CARD_BORDER,
        ).pack(side=tk.RIGHT)

    # ── Clock (always ticking) ────────────────────────────────────────────
    def _clock_tick(self) -> None:
        try:
            self._clock_lbl.configure(text=datetime.now().strftime("%H:%M:%S"))
        except tk.TclError:
            return
        self.after(1000, self._clock_tick)

    # ── Public API ────────────────────────────────────────────────────────
    def set_state(self, running: bool) -> None:
        """Framework Status indicator (dot + label) — call alongside
        start_timer()/stop_timer() so it actually reflects Running vs Idle
        instead of staying frozen on its construction-time default."""
        text = "RUNNING" if running else "READY"
        self._state_lbl.configure(text=text)
        self._status_dot.configure(fg=Theme.SUCCESS if running else Theme.TEXT_MUTED)

    def set_stopping(self) -> None:
        """Stop-button fix (2026-08): a stop request is cooperative — the
        worker thread can take a while to actually exit (see
        runner/execution_engine.py's own module/variant-boundary check-ins).
        Flipping straight to READY the instant Stop is clicked (the old
        set_state(False) call) told the user the run had ended when the
        browser/thread were often still working, which is exactly what
        made Stop look broken even on runs where it eventually worked.
        This is a distinct third visual state — caller still calls
        set_state(False) once the worker thread has actually finished."""
        self._state_lbl.configure(text="STOPPING…")
        self._status_dot.configure(fg=Theme.WARNING)

    def update(
        self,
        variant: str = "",
        module: str = "",
        pct: float = 0.0,
    ) -> None:
        """Bulk update — safe to call on main thread only."""
        if variant:
            self._labels["variant"].configure(text=f"Variant: {variant}")
        if module:
            self._labels["module"].configure(text=f"Module: {module}")
        self._labels["pct"].configure(text=f"{pct:.1f}%")

    def start_timer(self) -> None:
        self._elapsed = 0
        self._running = True
        self._tick()

    def stop_timer(self) -> None:
        self._running = False

    def reset_timer(self) -> None:
        self._running = False
        self._elapsed = 0
        try:
            self._timer_lbl.configure(text="00:00:00")
        except tk.TclError:
            pass

    # ── Timer (main-thread after() loop) ─────────────────────────────────
    def _tick(self) -> None:
        if not self._running:
            return
        self._elapsed += 1
        h, rem = divmod(self._elapsed, 3600)
        m, s   = divmod(rem, 60)
        try:
            self._timer_lbl.configure(text=f"{h:02d}:{m:02d}:{s:02d}")
        except tk.TclError:
            return
        self.after(1000, self._tick)
