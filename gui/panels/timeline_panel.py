"""
UCIP GUI
gui/panels/timeline_panel.py — Execution Timeline (bottom panel tab).

A plain chronological list, not a fabricated Gantt chart, built from real
timestamp/duration data only:
  * discovery.pipeline.PhaseRecord (name, status, duration_s, summary, error)
    — the lifecycle phases (fingerprinting, region segmentation, discovery,
    planning, ...), in the order the pipeline actually ran them.
  * runner.execution_engine.VariantResult (variant_name, status, start_time,
    end_time) — one row per completed variant/once-per-run step.

Public API
----------
reset()
update_phases(phase_records: list)
update_variants(results: list)
"""
from __future__ import annotations

import tkinter as tk

from gui.themes.palette import Theme
from gui.widgets.stable_scroll import StableScrollableFrame

_ROW_FONT  = Theme.FONT_MONO_BODY
_HEAD_FONT = Theme.FONT_SUBHEAD


class TimelinePanel(StableScrollableFrame):
    def __init__(self, parent, **kwargs) -> None:
        kwargs.setdefault("bg", Theme.CARD_BG)
        super().__init__(parent, **kwargs)
        self._empty_lbl = tk.Label(
            self, text="No lifecycle activity yet — start a run to populate the timeline.",
            font=Theme.FONT_SMALL, bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
        )
        self._empty_lbl.pack(pady=16)

    # ── Public API ────────────────────────────────────────────────────────
    def reset(self) -> None:
        for child in self.winfo_children():
            child.destroy()
        self._empty_lbl = tk.Label(
            self, text="No lifecycle activity yet — start a run to populate the timeline.",
            font=Theme.FONT_SMALL, bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
        )
        self._empty_lbl.pack(pady=16)

    def _clear_empty(self) -> None:
        if self._empty_lbl is not None:
            self._empty_lbl.destroy()
            self._empty_lbl = None

    def update_phases(self, phase_records: list) -> None:
        if not phase_records:
            return
        self._clear_empty()
        for w in self.winfo_children():
            if getattr(w, "_ucip_section", None) == "phases":
                w.destroy()

        section = tk.Frame(self, bg=Theme.CARD_BG)
        section._ucip_section = "phases"
        section.pack(fill=tk.X, pady=(4, 8), padx=4)
        tk.Label(
            section, text="LIFECYCLE PHASES", font=_HEAD_FONT, anchor="w",
            bg=Theme.CARD_BG, fg=Theme.TEXT,
        ).pack(fill=tk.X, pady=(0, 4))

        for rec in phase_records:
            ok = getattr(rec, "status", "") == "ok"
            mark = "✔" if ok else "✘"
            detail = getattr(rec, "summary", "") or getattr(rec, "error", "") or ""
            mark_colour = Theme.SUCCESS if ok else Theme.DANGER
            row = tk.Frame(section, bg=Theme.CARD_BG)
            row.pack(fill=tk.X, pady=1)
            # Column widths match the field's own str-padding (`:<28`,
            # `:>7.2f`) rather than an unrelated, much larger tk.Label
            # `width=` (character units, not pixels) -- the previous
            # width=200/70 here measured ~1400px/~500px on this Tk build,
            # far beyond what a 28- or 7-character monospace string needs,
            # silently pushing every row's detail text off-screen.
            tk.Label(row, text=mark, font=_ROW_FONT, width=2,
                      bg=Theme.CARD_BG, fg=mark_colour).pack(side=tk.LEFT)
            tk.Label(
                row, text=f"{rec.name:<28}", font=_ROW_FONT, anchor="w", width=28,
                bg=Theme.CARD_BG, fg=Theme.TEXT,
            ).pack(side=tk.LEFT)
            tk.Label(
                row, text=f"{rec.duration_s:>7.2f}s", font=_ROW_FONT, width=8,
                bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
            ).pack(side=tk.LEFT)
            if detail:
                tk.Label(
                    row, text=str(detail), font=_ROW_FONT, anchor="w",
                    bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
                ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 0))

    def update_variants(self, results: list) -> None:
        if not results:
            return
        self._clear_empty()
        for w in self.winfo_children():
            if getattr(w, "_ucip_section", None) == "variants":
                w.destroy()

        section = tk.Frame(self, bg=Theme.CARD_BG)
        section._ucip_section = "variants"
        section.pack(fill=tk.X, pady=(4, 8), padx=4)
        tk.Label(
            section, text="VARIANT EXECUTION", font=_HEAD_FONT, anchor="w",
            bg=Theme.CARD_BG, fg=Theme.TEXT,
        ).pack(fill=tk.X, pady=(0, 4))

        ordered = sorted(results, key=lambda r: getattr(r, "start_time", 0) or 0)
        for r in ordered:
            start = r.start_time.strftime("%H:%M:%S") if r.start_time else "--:--:--"
            end   = r.end_time.strftime("%H:%M:%S") if r.end_time else "--:--:--"
            tag = " (once-per-run)" if getattr(r, "synthetic", False) else ""
            row = tk.Frame(section, bg=Theme.CARD_BG)
            row.pack(fill=tk.X, pady=1)
            # "[HH:MM:SS -> HH:MM:SS]" is 23 characters; width sized to
            # that plus a little breathing room, not an unrelated fixed
            # pixel-scale guess (see the LIFECYCLE PHASES columns above
            # for the same fix/reasoning).
            tk.Label(
                row, text=f"[{start} → {end}]", font=_ROW_FONT, width=24,
                bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
            ).pack(side=tk.LEFT)
            tk.Label(
                row, text=f"{r.status:<5}", font=_ROW_FONT, width=6,
                bg=Theme.CARD_BG, fg=Theme.TEXT,
            ).pack(side=tk.LEFT)
            tk.Label(
                row, text=f"{r.variant_name}{tag}", font=_ROW_FONT, anchor="w",
                bg=Theme.CARD_BG, fg=Theme.TEXT,
            ).pack(side=tk.LEFT, fill=tk.X, expand=True)
