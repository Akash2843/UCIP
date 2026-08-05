"""
UCIP GUI
gui/panels/console_panel.py — Thread-safe live log console (plain Tkinter).

Background threads enqueue (level, message) tuples via append() / write().
The main-thread _poll() loop drains the queue every 80 ms, buffers every
line (capped, so a long run can't grow memory unbounded), and renders it
through the current search filter.

Logger bridge:
    log.set_gui_callback(console.write)   # write(level, message) signature

Public API (unchanged from the original panel):
  append(message: str, level: str = "INFO")
  write(level: str, message: str)
  clear()
"""
from __future__ import annotations

import queue
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Callable, List, Optional, Tuple

from gui.themes.palette import Theme
from gui.widgets.buttons import make_button

_MAX_BUFFERED_LINES = 5000

# The log console keeps its own dark surface (terminal convention) rather
# than the app's light theme — the tag colours below were chosen against a
# dark backdrop and stay legible only there.
_CONSOLE_BG = "#1B1E26"
_CONSOLE_HDR_BG = "#20242E"

_LOG_COLOURS = {
    "PASS":     Theme.SUCCESS,
    "FAIL":     Theme.DANGER,
    "ERROR":    Theme.DANGER,
    "CRITICAL": Theme.CRITICAL,
    "WARNING":  Theme.WARNING,
    "SKIP":     Theme.WARNING,
    "INFO":     Theme.INFO_DIM,
    "DEBUG":    Theme.DEBUG_DIM,
}
_TIMING_COLOUR = Theme.TIMING
_ACCENT_COLOUR = Theme.LOG_SECTION_ACCENT


class ConsolePanel(tk.Frame):
    """Scrolling live log console driven by a thread-safe message queue."""

    _POLL_MS: int = 80

    def __init__(self, parent, on_open_logs_folder: Optional[Callable[[], None]] = None, **kwargs) -> None:
        kwargs.setdefault("bg", Theme.CARD_BG)
        kwargs.setdefault("highlightthickness", 1)
        kwargs.setdefault("highlightbackground", Theme.CARD_BORDER)
        super().__init__(parent, **kwargs)
        self._queue: queue.Queue = queue.Queue()
        self._lines: List[Tuple[str, str]] = []
        self._filter_var = tk.StringVar(value="")
        self._on_open_logs_folder = on_open_logs_folder
        self._build()
        self._poll()

    # ── Layout ────────────────────────────────────────────────────────────
    def _build(self) -> None:
        hdr = tk.Frame(self, height=36, bg=_CONSOLE_HDR_BG)
        hdr.pack(fill=tk.X, pady=(0, 4))
        hdr.pack_propagate(False)

        tk.Label(
            hdr, text="LIVE CONSOLE",
            font=Theme.FONT_SUBHEAD, bg=_CONSOLE_HDR_BG, fg="#E4E6EB",
        ).pack(side=tk.LEFT, padx=12)

        # tk.Entry has no native placeholder_text — emulate with a
        # muted-color hint shown/cleared on focus (same pattern as
        # gui/panels/topbar_panel.py's URL field).
        self._filter_placeholder = "Filter…"
        self._filter_entry = tk.Entry(
            hdr,
            textvariable=self._filter_var,
            font=Theme.FONT_SMALL,
            width=22,
            highlightthickness=1, highlightbackground=Theme.CARD_BORDER,
            bg=_CONSOLE_BG, fg="#E4E6EB", insertbackground="#E4E6EB",
        )
        self._filter_entry.pack(side=tk.LEFT, padx=(12, 0), pady=6, ipady=4)
        self._filter_entry.bind("<FocusIn>", self._on_filter_focus_in)
        self._filter_entry.bind("<FocusOut>", self._on_filter_focus_out)
        self._apply_filter_placeholder()
        self._filter_var.trace_add("write", lambda *_: self._re_render())

        make_button(hdr, text="Open Folder", command=self._open_logs_folder, variant="small").pack(
            side=tk.RIGHT, padx=(0, 8), pady=6
        )
        make_button(hdr, text="Save Log", command=self._save_log, variant="small").pack(
            side=tk.RIGHT, padx=(0, 4), pady=6
        )
        make_button(hdr, text="Copy", command=self._copy_console, variant="small").pack(
            side=tk.RIGHT, padx=(0, 4), pady=6
        )
        make_button(hdr, text="Clear", command=self.clear, variant="small").pack(
            side=tk.RIGHT, padx=(0, 4), pady=6
        )

        text_frame = tk.Frame(self, bg=_CONSOLE_BG)
        text_frame.pack(fill=tk.BOTH, expand=True)
        self._text_frame = text_frame

        self._text = tk.Text(
            text_frame,
            font=Theme.FONT_MONO_BODY,
            wrap=tk.WORD,
            state=tk.DISABLED,
            relief=tk.FLAT,
            borderwidth=0,
            padx=10,
            pady=6,
            bg=_CONSOLE_BG, fg="#E4E6EB",
            insertbackground="#E4E6EB",
        )
        vsb = ttk.Scrollbar(text_frame, orient=tk.VERTICAL, command=self._text.yview)
        self._vsb = vsb
        self._text.configure(yscrollcommand=vsb.set)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)
        self._text.pack(fill=tk.BOTH, expand=True)

        self._configure_tags()

    def _configure_tags(self) -> None:
        for level, colour in _LOG_COLOURS.items():
            self._text.tag_config(level, foreground=colour)
        self._text.tag_config("TIMING", foreground=_TIMING_COLOUR)
        self._text.tag_config("SECTION", foreground=_ACCENT_COLOUR, font=(Theme.FONT_FAMILY, 10, "bold"))

    # ── Queue polling (main-thread safe) ─────────────────────────────────
    def _poll(self) -> None:
        try:
            while True:
                level, msg = self._queue.get_nowait()
                self._buffer(level, msg)
        except queue.Empty:
            pass
        self.after(self._POLL_MS, self._poll)

    def _buffer(self, level: str, msg: str) -> None:
        self._lines.append((level, msg))
        if len(self._lines) > _MAX_BUFFERED_LINES:
            self._lines = self._lines[-_MAX_BUFFERED_LINES:]
        if self._passes_filter(msg):
            self._render(level, msg)

    def _passes_filter(self, msg: str) -> bool:
        raw = self._filter_var.get().strip()
        term = "" if raw == self._filter_placeholder else raw.lower()
        return not term or term in msg.lower()

    # ── Filter placeholder emulation (tk.Entry has no native option) ──────
    def _apply_filter_placeholder(self) -> None:
        if not self._filter_var.get():
            self._filter_entry.insert(0, self._filter_placeholder)

    def _on_filter_focus_in(self, _event=None) -> None:
        if self._filter_entry.get() == self._filter_placeholder:
            self._filter_entry.delete(0, tk.END)

    def _on_filter_focus_out(self, _event=None) -> None:
        if not self._filter_entry.get():
            self._filter_entry.insert(0, self._filter_placeholder)

    def _re_render(self) -> None:
        self._text.configure(state=tk.NORMAL)
        self._text.delete("1.0", tk.END)
        self._text.configure(state=tk.DISABLED)
        for level, msg in self._lines:
            if self._passes_filter(msg):
                self._render(level, msg)

    # ── Sticky-bottom autoscroll ──────────────────────────────────────────
    # see(END) used to run on EVERY rendered line, unconditionally — during
    # a live run (new lines every 80 ms poll tick) that snapped the view
    # back to the tail the instant the user scrolled up, making the log
    # unreadable mid-run. Standard terminal behavior instead: follow the
    # tail only while the user is already AT the tail; once they scroll up
    # to read, stay put; scrolling back down to the bottom re-engages
    # following automatically. GUI-only change — nothing about what gets
    # logged or buffered is different.
    def _at_bottom(self) -> bool:
        try:
            return self._text.yview()[1] >= 0.999
        except tk.TclError:
            return True

    def _render(self, level: str, msg: str) -> None:
        follow = self._at_bottom()
        self._text.configure(state=tk.NORMAL)
        tag = level if level in _LOG_COLOURS else "INFO"
        if "TIMING" in msg:
            tag = "TIMING"
        elif "─" in msg or "═" in msg:
            tag = "SECTION"
        self._text.insert(tk.END, msg + "\n", tag)
        if follow:
            self._text.see(tk.END)
        self._text.configure(state=tk.DISABLED)

    # ── Console actions ───────────────────────────────────────────────────
    def _copy_console(self) -> None:
        content = self._text.get("1.0", tk.END)
        self.clipboard_clear()
        self.clipboard_append(content)

    def _save_log(self) -> None:
        path = filedialog.asksaveasfilename(
            defaultextension=".log",
            filetypes=[("Log files", "*.log"), ("Text files", "*.txt")],
            title="Save Console Log",
        )
        if path:
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(self._text.get("1.0", tk.END))
            except Exception as exc:
                messagebox.showerror("Save Failed", str(exc))

    def _open_logs_folder(self) -> None:
        if self._on_open_logs_folder:
            self._on_open_logs_folder()

    # ── Public API ────────────────────────────────────────────────────────
    def append(self, message: str, level: str = "INFO") -> None:
        """Thread-safe: enqueue a message (programmatic use)."""
        self._queue.put((level, message))

    def write(self, level: str, message: str) -> None:
        """Thread-safe: logger GUI callback signature (level first)."""
        self._queue.put((level, message))

    def clear(self) -> None:
        """Wipe all text and the internal buffer (main thread only)."""
        self._lines.clear()
        self._text.configure(state=tk.NORMAL)
        self._text.delete("1.0", tk.END)
        self._text.configure(state=tk.DISABLED)
