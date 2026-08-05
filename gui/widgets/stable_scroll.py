"""
UCIP GUI
gui/widgets/stable_scroll.py — StableScrollableFrame: a plain-Tkinter
scrollable frame with the scroll-jitter fixed.

This used to subclass customtkinter's CTkScrollableFrame. That dependency
has been removed; this is now a from-scratch plain Tkinter implementation
that reproduces the same "self is the content frame, embedded in a canvas;
self's own geometry-manager methods are redirected to a sibling outer
container" trick CTkScrollableFrame used, plus the same jitter fix:

  * an inner-frame <Configure> binding that rewrites the canvas
    scrollregion from bbox("all")
  * a canvas <Configure> binding that re-stretches the inner frame to the
    canvas width via itemconfigure

When a relayout nudges either side by even a pixel (fractional-DPI
scaling at 125%/150%, a scrollbar mapping in/out, an entry re-rendering),
each binding can re-trigger the other and the content visibly shakes/jumps
while scrolling — the "page not stable" symptom.

This class keeps the widget API identical (callers construct it, add
children with it as `master`, then call `.pack(...)`) and fixes only the
scroll mechanics:
  * scrollregion updates are DEBOUNCED (coalesced via after()) and
    CHANGE-GUARDED (skipped when the bbox is unchanged) — the loop can't
    sustain itself;
  * the inner-frame stretch only fires when the canvas width actually
    changed;
  * Windows mouse-wheel scrolling moves a fixed pixel step per notch
    (smooth, monotonic) and is skipped entirely when the content already
    fits the viewport.

Pure GUI change: no backend/execution behaviour is touched.
"""
from __future__ import annotations

import sys
import tkinter as tk
from tkinter import ttk


class StableScrollableFrame(tk.Frame):
    """Drop-in plain-Tkinter replacement for the old CTk-based scrollable
    frame. Construct with a parent; place the WHOLE scrollable area into
    the caller's layout via `.pack(...)` on the instance itself; construct
    child widgets with the instance as their `master` — they land inside
    the scrollable region.
    """

    _SYNC_DELAY_MS = 40      # coalescing window for scrollregion updates
    _WHEEL_PIXELS = 48       # per wheel notch (canvas yscrollincrement is 1px on Windows)

    def __init__(self, parent, fg_color=None, bg=None, orientation="vertical",
                 width=200, height=200, **kwargs) -> None:
        # Accept CTk-flavored kwargs for call-site compatibility.
        color = bg
        if color is None and fg_color not in (None, "transparent"):
            color = fg_color
        color_kwargs = {"bg": color} if color is not None else {}

        self._orientation = orientation
        self._shift_pressed = False
        self._sync_job: str | None = None
        self._last_scrollregion: tuple | None = None
        self._last_fit_size: int = -1

        # 1. Outer container (holds canvas + scrollbar) — this is what
        #    actually gets packed/gridded into the caller's layout.
        self._outer = tk.Frame(parent, highlightthickness=0, **color_kwargs)

        # 2. Canvas + scrollbar inside the outer frame.
        self._parent_canvas = tk.Canvas(
            self._outer, highlightthickness=0,
            width=width, height=height, **color_kwargs,
        )
        self._set_scroll_increments()

        if self._orientation == "horizontal":
            self._scrollbar = ttk.Scrollbar(
                self._outer, orient="horizontal", command=self._parent_canvas.xview
            )
            self._parent_canvas.configure(xscrollcommand=self._scrollbar.set)
            self._parent_canvas.pack(side="top", fill="both", expand=True)
            self._scrollbar.pack(side="bottom", fill="x")
        else:
            self._scrollbar = ttk.Scrollbar(
                self._outer, orient="vertical", command=self._parent_canvas.yview
            )
            self._parent_canvas.configure(yscrollcommand=self._scrollbar.set)
            self._parent_canvas.pack(side="left", fill="both", expand=True)
            self._scrollbar.pack(side="right", fill="y")

        # 3. `self` is created INSIDE the canvas — the actual scrollable
        #    content area that children get added to.
        tk.Frame.__init__(self, self._parent_canvas, highlightthickness=0, **color_kwargs, **kwargs)

        # 4. Embed self into the canvas via create_window.
        self._create_window_id = self._parent_canvas.create_window(0, 0, window=self, anchor="nw")

        # Replace (not add to) the feedback-prone bindings with guarded versions.
        self.bind("<Configure>", self._on_inner_configure)
        self._parent_canvas.bind("<Configure>", self._on_canvas_configure)

        if "linux" in sys.platform:
            self.bind_all("<Button-4>", self._mouse_wheel_all, add=True)
            self.bind_all("<Button-5>", self._mouse_wheel_all, add=True)
        else:
            self.bind_all("<MouseWheel>", self._mouse_wheel_all, add=True)

        self.bind_all("<KeyPress-Shift_L>", self._keyboard_shift_press_all, add=True)
        self.bind_all("<KeyPress-Shift_R>", self._keyboard_shift_press_all, add=True)
        self.bind_all("<KeyRelease-Shift_L>", self._keyboard_shift_release_all, add=True)
        self.bind_all("<KeyRelease-Shift_R>", self._keyboard_shift_release_all, add=True)

    # ── Redirected geometry management: acting on `self` places the OUTER
    #    frame (canvas + scrollbar), not the inner content frame. ─────────
    def pack(self, **kwargs) -> None:
        self._outer.pack(**kwargs)

    def pack_forget(self) -> None:
        self._outer.pack_forget()

    def grid(self, **kwargs) -> None:
        self._outer.grid(**kwargs)

    def grid_forget(self) -> None:
        self._outer.grid_forget()

    def grid_remove(self) -> None:
        self._outer.grid_remove()

    def place(self, **kwargs) -> None:
        self._outer.place(**kwargs)

    def place_forget(self) -> None:
        self._outer.place_forget()

    def lift(self, aboveThis=None) -> None:
        self._outer.lift(aboveThis)

    def lower(self, belowThis=None) -> None:
        self._outer.lower(belowThis)

    # ── Debounced, change-guarded scrollregion sync ───────────────────────
    def _on_inner_configure(self, _event=None) -> None:
        if self._sync_job is None:
            try:
                self._sync_job = self.after(self._SYNC_DELAY_MS, self._sync_scrollregion)
            except tk.TclError:
                pass  # widget being destroyed

    def _sync_scrollregion(self) -> None:
        self._sync_job = None
        try:
            bbox = self._parent_canvas.bbox("all")
            if bbox is None or bbox == self._last_scrollregion:
                return
            self._last_scrollregion = bbox
            self._parent_canvas.configure(scrollregion=bbox)
        except tk.TclError:
            pass

    # ── Width-guarded inner-frame stretch ─────────────────────────────────
    def _on_canvas_configure(self, _event=None) -> None:
        try:
            if self._orientation == "vertical":
                size = self._parent_canvas.winfo_width()
                if size > 0 and size != self._last_fit_size:
                    self._last_fit_size = size
                    self._parent_canvas.itemconfigure(self._create_window_id, width=size)
            else:
                size = self._parent_canvas.winfo_height()
                if size > 0 and size != self._last_fit_size:
                    self._last_fit_size = size
                    self._parent_canvas.itemconfigure(self._create_window_id, height=size)
        except tk.TclError:
            pass

    # ── Smooth, clamped wheel scrolling (Windows) ─────────────────────────
    def _mouse_wheel_all(self, event) -> None:
        try:
            if not self._check_if_valid_scroll(event.widget):
                return
        except Exception:
            return

        canvas = self._parent_canvas
        view = canvas.xview if self._shift_pressed else canvas.yview
        first, last = view()
        if first <= 0.0 and last >= 1.0:
            return  # content fits the viewport — nothing to scroll

        if sys.platform.startswith("win"):
            # event.delta is +-120 per notch on standard wheels; precision
            # touchpads deliver smaller deltas. Fixed pixels-per-notch keeps
            # every step identical and monotonic (yscrollincrement=1 on
            # Windows, so a "unit" is exactly one pixel); the fallback keeps
            # sub-notch touchpad deltas from truncating to zero movement.
            step = -int(event.delta / 120 * self._WHEEL_PIXELS)
            if step == 0:
                step = -1 if event.delta > 0 else 1
        elif sys.platform == "darwin":
            step = -event.delta
        else:
            step = -1 if getattr(event, "num", None) == 4 else 1

        try:
            if self._shift_pressed:
                canvas.xview("scroll", step, "units")
            else:
                canvas.yview("scroll", step, "units")
        except tk.TclError:
            pass

    def _keyboard_shift_press_all(self, event) -> None:
        self._shift_pressed = True

    def _keyboard_shift_release_all(self, event) -> None:
        self._shift_pressed = False

    def _check_if_valid_scroll(self, widget) -> bool:
        if widget == self._parent_canvas:
            return True
        elif isinstance(widget, ttk.Scrollbar):
            return False
        elif isinstance(widget, StableScrollableFrame):
            return widget._parent_canvas == self._parent_canvas
        elif getattr(widget, "master", None) is not None:
            return self._check_if_valid_scroll(widget.master)
        else:
            return False

    def _set_scroll_increments(self) -> None:
        if sys.platform.startswith("win"):
            self._parent_canvas.configure(xscrollincrement=1, yscrollincrement=1)
        elif sys.platform == "darwin":
            self._parent_canvas.configure(xscrollincrement=4, yscrollincrement=8)
        else:
            self._parent_canvas.configure(xscrollincrement=30, yscrollincrement=30)

    # ── Cleanup ───────────────────────────────────────────────────────────
    def destroy(self) -> None:
        if self._sync_job is not None:
            try:
                self.after_cancel(self._sync_job)
            except Exception:
                pass
            self._sync_job = None
        tk.Frame.destroy(self)
        try:
            self._outer.destroy()
        except Exception:
            pass
