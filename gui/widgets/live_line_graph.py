"""
UCIP GUI
gui/widgets/live_line_graph.py — LiveLineGraph: a minimal-overhead, live
sparkline for the Performance Monitor Dashboard.

This project has no charting library dependency (no matplotlib in
requirements.txt) — a raw tk.Canvas polyline is drawn instead, the same
minimal-overhead spirit as the rest of the GUI. The rolling-window /
min-max-scaling math lives in _SeriesBuffer, a plain, Tk-independent class,
so it is unit-testable without a display.

Public API
----------
LiveLineGraph(parent, title, color, unit="", max_points=120)
add_point(value: float) -> None
reset() -> None
"""
from __future__ import annotations

import tkinter as tk
from collections import deque
from typing import Deque, List, Optional, Tuple


_CANVAS_BG = "#1e2533"
_GRID_COLOUR = "#2d3748"

_TITLE_FONT = ("Segoe UI", 9, "bold")
_VALUE_FONT = ("Segoe UI", 8, "normal")


class _SeriesBuffer:
    """Pure, Tk-independent rolling window + min/max scaling for a live
    series — separated out so its logic is unit-testable without a
    display."""

    def __init__(self, max_points: int = 120) -> None:
        if max_points < 2:
            raise ValueError("max_points must be >= 2")
        self.max_points = max_points
        self._values: Deque[float] = deque(maxlen=max_points)

    def add(self, value: float) -> None:
        self._values.append(float(value))

    def reset(self) -> None:
        self._values.clear()

    @property
    def values(self) -> List[float]:
        return list(self._values)

    @property
    def latest(self) -> Optional[float]:
        return self._values[-1] if self._values else None

    @property
    def minimum(self) -> Optional[float]:
        return min(self._values) if self._values else None

    @property
    def maximum(self) -> Optional[float]:
        return max(self._values) if self._values else None

    def normalized_points(self, width: int, height: int, pad: int = 4) -> List[Tuple[float, float]]:
        """Map buffered values onto (x, y) canvas coordinates, auto-scaled
        to the observed min/max. Returns [] when there are fewer than 2
        points (nothing to draw a line between). A flat series (span==0,
        e.g. a constant FPS reading) draws a flat mid-height line rather
        than dividing by zero."""
        vals = self.values
        if len(vals) < 2:
            return []
        lo, hi = min(vals), max(vals)
        span = hi - lo
        usable_w = max(width - 2 * pad, 1)
        usable_h = max(height - 2 * pad, 1)
        step = usable_w / (len(vals) - 1)
        points: List[Tuple[float, float]] = []
        for i, v in enumerate(vals):
            x = pad + i * step
            if span <= 0:
                y = pad + usable_h / 2
            else:
                y = pad + usable_h * (1 - (v - lo) / span)
            points.append((x, y))
        return points


class LiveLineGraph(tk.Frame):
    """Dashboard card: title + latest value + a live-updating line chart
    over a bounded rolling window of the last `max_points` samples.

    graph_height (default raised from an earlier 60px to 150px, V1.2):
    graphs are the Dashboard's primary visual element per this redesign —
    this widget is used exclusively by gui/pages/performance_page.py (no
    other page imports it), so enlarging it here cannot affect Validation
    Mode. Public API (constructor signature, add_point()/reset()) is
    unchanged."""

    def __init__(self, parent, title: str, color: str, unit: str = "",
                 max_points: int = 120, graph_height: int = 150, **kwargs) -> None:
        kwargs.setdefault("highlightthickness", 1)
        kwargs.setdefault("highlightbackground", _GRID_COLOUR)
        kwargs.setdefault("highlightcolor", _GRID_COLOUR)
        super().__init__(parent, **kwargs)
        self._color = color
        self._unit = unit
        self._graph_height = graph_height
        self.buffer = _SeriesBuffer(max_points=max_points)
        self._build(title)

    def _build(self, title: str) -> None:
        head = tk.Frame(self)
        head.pack(fill=tk.X, padx=12, pady=(10, 0))
        tk.Label(head, text=title, font=_TITLE_FONT, anchor="w").pack(side=tk.LEFT)

        readout = tk.Frame(head)
        readout.pack(side=tk.RIGHT)
        self._peak_lbl = tk.Label(readout, text="Peak —", font=("Segoe UI", 8), anchor="e")
        self._peak_lbl.pack(side=tk.RIGHT, padx=(8, 0))
        self._value_lbl = tk.Label(readout, text="—", font=_VALUE_FONT, anchor="e")
        self._value_lbl.pack(side=tk.RIGHT)

        self._canvas = tk.Canvas(
            self, height=self._graph_height, bg=_CANVAS_BG, highlightthickness=0, bd=0,
        )
        self._canvas.pack(fill=tk.BOTH, expand=True, padx=10, pady=(6, 10))
        self._canvas.bind("<Configure>", lambda _e: self._redraw())

    # ── Public API ────────────────────────────────────────────────────────
    def add_point(self, value: float) -> None:
        self.buffer.add(value)
        suffix = f" {self._unit}" if self._unit else ""
        self._value_lbl.configure(text=f"{value:.1f}{suffix}")
        if self.buffer.maximum is not None:
            self._peak_lbl.configure(text=f"Peak {self.buffer.maximum:.1f}{suffix}")
        self._redraw()

    def reset(self) -> None:
        self.buffer.reset()
        try:
            self._value_lbl.configure(text="—")
            self._peak_lbl.configure(text="Peak —")
        except tk.TclError:
            pass
        self._redraw()

    # ── Drawing ───────────────────────────────────────────────────────────
    def _redraw(self) -> None:
        try:
            self._canvas.delete("all")
            w = self._canvas.winfo_width()
            h = self._canvas.winfo_height()
            if w <= 1 or h <= 1:
                return
            # Three faint horizontal reference lines (25/50/75% height) —
            # a plain, professional line-chart convention (no gridline
            # labels, no glow) that makes the trace's relative movement
            # readable at a glance instead of floating in empty space.
            for frac in (0.25, 0.5, 0.75):
                y = h * frac
                self._canvas.create_line(0, y, w, y, fill=_GRID_COLOUR, width=1)

            points = self.buffer.normalized_points(w, h)
            if len(points) < 2:
                return
            flat = [coord for point in points for coord in point]
            self._canvas.create_line(*flat, fill=self._color, width=2.5, smooth=True)
        except tk.TclError:
            pass
