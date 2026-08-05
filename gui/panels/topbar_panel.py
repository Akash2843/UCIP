"""
UCIP GUI
gui/panels/topbar_panel.py — global top bar (plain Tkinter).

Replaces the old ToolbarPanel + URLPanel with a single row, per the
redesigned enterprise shell: Configurator URL · Browser · Parallel Workers ·
Run · Stop. Always visible, regardless of which sidebar page is active.

"Browser" is intentionally a plain, honestly-labelled field rather than a
multi-choice dropdown: runner/browser_manager.py only ever launches Chrome
today, so offering Edge/Firefox options would imply capability that doesn't
exist.

Public API
----------
get_url() -> str / set_url(url) / set_enabled(enabled)
get_parallel_workers() -> int
set_running(running: bool)
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from gui.themes.palette import Theme
from gui.widgets.buttons import make_button, set_button_enabled

_BTN_FONT = Theme.FONT_BTN
_LBL_FONT = Theme.FONT_BODY


class TopbarPanel(tk.Frame):
    def __init__(
        self,
        parent,
        initial_url: str = "",
        initial_browser: str = "chrome",
        initial_workers: int = 1,
        on_start:  Optional[Callable] = None,
        on_stop:   Optional[Callable] = None,
        **kwargs,
    ) -> None:
        kwargs.setdefault("height", 56)
        kwargs.setdefault("bg", Theme.CARD_BG)
        super().__init__(parent, **kwargs)
        self.pack_propagate(False)

        self._cbs = {"start": on_start, "stop": on_stop}
        self._btns: dict[str, tk.Button] = {}

        self._url_var     = tk.StringVar(value=initial_url)
        self._browser_var = tk.StringVar(value=initial_browser or "chrome")
        self._workers_var = tk.StringVar(value=str(initial_workers or 1))

        self._build()

    # ── Layout ────────────────────────────────────────────────────────────
    def _build(self) -> None:
        tk.Label(
            self, text="URL:", font=_LBL_FONT, bg=Theme.CARD_BG, fg=Theme.TEXT,
        ).pack(side=tk.LEFT, padx=(12, 4), pady=10)

        # tk.Entry has no native placeholder-text option (CTkEntry's
        # placeholder_text was a CTk-only convenience) — emulate it with a
        # muted-color hint shown/cleared on focus, same visible behavior
        # without a third-party widget.
        self._url_placeholder = "https://example.com/configurator"
        self._url_entry = tk.Entry(
            self,
            textvariable=self._url_var,
            font=_LBL_FONT,
            width=1,  # shrinks freely; fill=X+expand still grows it to fill leftover space
            highlightthickness=1, highlightbackground=Theme.CARD_BORDER,
            bg=Theme.CARD_BG, fg=Theme.TEXT,
        )
        self._url_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8), pady=10, ipady=6)
        self._url_entry.bind("<FocusIn>", self._on_url_focus_in)
        self._url_entry.bind("<FocusOut>", self._on_url_focus_out)
        self._apply_url_placeholder()

        self._vsep()

        tk.Label(
            self, text="Browser:", font=_LBL_FONT, bg=Theme.CARD_BG, fg=Theme.TEXT,
        ).pack(side=tk.LEFT, padx=(6, 4))
        # "Browser" is a fixed, disabled field (runner only ever launches
        # Chrome today) — a readonly ttk.Combobox with a single value is
        # the plain-Tkinter equivalent of CTkOptionMenu(state="disabled").
        browser_box = ttk.Combobox(
            self,
            textvariable=self._browser_var,
            values=["chrome"],
            state="disabled",
            font=_LBL_FONT,
            width=10,
        )
        browser_box.pack(side=tk.LEFT, padx=(0, 8))

        self._vsep()

        tk.Label(
            self, text="Workers:", font=_LBL_FONT, bg=Theme.CARD_BG, fg=Theme.TEXT,
        ).pack(side=tk.LEFT, padx=(6, 4))
        self._workers_entry = tk.Entry(
            self,
            textvariable=self._workers_var,
            font=_LBL_FONT,
            width=4,
            justify="center",
            highlightthickness=1, highlightbackground=Theme.CARD_BORDER,
            bg=Theme.CARD_BG, fg=Theme.TEXT,
        )
        self._workers_entry.pack(side=tk.LEFT, padx=(0, 8), ipady=5)

        self._vsep()

        # Run/Stop are the primary actions of the whole application — the
        # only buttons that get the solid accent fill everywhere.
        _primaries = [
            ("start", "Run"),
            ("stop",  "Stop"),
        ]
        for key, label in _primaries:
            btn = make_button(
                self,
                text=label,
                command=self._cbs.get(key),
                variant="primary",
                font=_BTN_FONT,
            )
            btn.pack(side=tk.LEFT, padx=2)
            self._btns[key] = btn

        self.set_running(False)

    def _vsep(self) -> None:
        tk.Frame(self, width=1, height=30, bg=Theme.CARD_BORDER).pack(
            side=tk.LEFT, padx=2
        )

    # ── URL placeholder emulation ────────────────────────────────────────
    def _apply_url_placeholder(self) -> None:
        if not self._url_var.get():
            self._url_entry.insert(0, self._url_placeholder)

    def _on_url_focus_in(self, _event=None) -> None:
        if self._url_entry.get() == self._url_placeholder:
            self._url_entry.delete(0, tk.END)

    def _on_url_focus_out(self, _event=None) -> None:
        if not self._url_entry.get():
            self._url_entry.insert(0, self._url_placeholder)

    # ── URL / config accessors ────────────────────────────────────────────
    def get_url(self) -> str:
        text = self._url_var.get().strip()
        return "" if text == self._url_placeholder else text

    def set_url(self, url: str) -> None:
        self._url_var.set(url)
        if not url:
            self._apply_url_placeholder()

    def get_parallel_workers(self) -> int:
        try:
            n = int(self._workers_var.get())
            return max(1, n)
        except ValueError:
            return 1

    def set_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        self._url_entry.configure(state=state)
        self._workers_entry.configure(state=state)

    # ── Run state ─────────────────────────────────────────────────────────
    def set_running(self, running: bool) -> None:
        set_button_enabled(self._btns["start"], not running)
        set_button_enabled(self._btns["stop"], running)
        self.set_enabled(not running)

    def set_stopping(self) -> None:
        """Stop-button fix (2026-08): transitional state between "Stop
        clicked" and "worker thread actually exited" — stop is cooperative
        (runner/execution_engine.py re-checks its stop_event at module/
        variant boundaries, not instantly), so the browser session can
        keep running for a while after the click. Disabling BOTH Run and
        Stop here prevents a double stop-click and prevents starting a new
        run while the old browser session is still shutting down; the
        caller re-enables Run via set_running(False) once the worker
        thread has actually finished."""
        set_button_enabled(self._btns["start"], False)
        set_button_enabled(self._btns["stop"], False)
