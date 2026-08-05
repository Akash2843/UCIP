"""
UCIP GUI
gui/pages/settings_page.py — embedded Settings page (replaces the old modal
SettingsDialog so "Settings" is a normal sidebar destination).

Same behaviour as before: edits the live Settings singleton and flushes
config.json on Save — no application restart required. All fields are
dot-path keys already read by config/settings.py; this page adds no new
config keys, it just surfaces several that existed in config.json already
but weren't in the old dialog (developer_mode, learning_mode, flight
recorder enable + confidence threshold, report html/json toggles, log
level) — zero backend change, pure presentation.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from config.settings import Settings
from gui.themes.palette import Theme
from gui.widgets.buttons import make_button
from gui.widgets.card import cap_card_width
from gui.widgets.stable_scroll import StableScrollableFrame

_HEAD_FONT  = Theme.FONT_HEAD
_LBL_FONT   = Theme.FONT_BODY
_SMALL      = Theme.FONT_SMALL
_SUBH_FONT  = (Theme.FONT_FAMILY, 10, "bold")
_BTN_FONT   = Theme.FONT_BTN


_LOG_LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

# tk.Label's `width` is in character units of its own font, not pixels —
# the previous value (220) was ~200 characters wide, pushing every field's
# control (Entry/Checkbutton/Combobox) far outside the visible panel width.
# 28 comfortably fits the longest label here ("Include System Info") while
# still aligning every row's control into one column.
_LABEL_WIDTH = 28


class SettingsPage(tk.Frame):
    def __init__(self, parent, **kwargs) -> None:
        kwargs.setdefault("bg", Theme.APP_BG)
        super().__init__(parent, **kwargs)
        self._cfg = Settings()
        self._vars: dict = {}
        self._build()

    # ── Build ─────────────────────────────────────────────────────────────
    def _build(self) -> None:
        tk.Label(self, text="Settings", font=_HEAD_FONT, anchor="w",
                  bg=Theme.APP_BG, fg=Theme.TEXT).pack(
            fill=tk.X, padx=Theme.SPACE_XL, pady=(Theme.SPACE_XL, 4)
        )

        # Save & Apply / Reload from Disk packed BOTTOM first, before the
        # scrollable field list -- Tk's pack() cavity allocation reserves
        # this row's space up front, so the two save/reload buttons (the
        # only controls on this page with a real side effect) always stay
        # visible on-screen regardless of window height, instead of
        # competing with the scroll frame's own expand=True for whatever
        # space is left over.
        self._btn_row = tk.Frame(self, bg=Theme.APP_BG)
        self._btn_row.pack(side=tk.BOTTOM, fill=tk.X, padx=Theme.SPACE_XL, pady=(Theme.SPACE_SM, Theme.SPACE_XL - 4))

        scroll = StableScrollableFrame(self, bg=Theme.APP_BG)
        scroll.pack(fill=tk.BOTH, expand=True, padx=Theme.SPACE_XL, pady=(0, Theme.SPACE_SM))

        # This page is a form (label + single-line entry per row) -- on an
        # ultra-wide/1920px+ window, letting the field list's entries sit
        # at their fixed width inside a full-window-wide scroll area just
        # strands every row on the left in a sea of empty background
        # instead of "using the space".
        cap_card_width(scroll, self)
        cap_card_width(self._btn_row, self)

        self._heading(scroll, "Site & Browser")
        self._field(scroll, "url",         "Configurator URL", self._cfg.url)
        # "Browser Engine" was removed (config cleanup, 2026): Chrome is the
        # only supported engine — browser_manager.py always instantiates
        # webdriver.Chrome regardless of this value, so exposing it as an
        # editable field was misleading. Settings.browser is kept (still
        # read for report metadata, e.g. reports/json_reporter.py's
        # "environment" block) — just no longer presented as a live control.
        self._bool(scroll,  "headless",    "Headless Mode",    self._cfg.headless)
        self._field(scroll, "window_size", "Window Size",      self._cfg.window_size)

        self._heading(scroll, "Timing")
        self._field(scroll, "timeout",        "Page Timeout (s)",   str(self._cfg.timeout))
        self._field(scroll, "animation_wait", "Animation Wait (s)", str(self._cfg.animation_wait))
        self._field(scroll, "retry_count",    "Retry Count",        str(self._cfg.retry_count))
        # "Retry Delay" was removed (config cleanup, 2026): retry_count is
        # read by pages/environment_page.py and pages/variant_page.py, but
        # neither ever read a delay between attempts — retry_delay was
        # display-only. Not wired in here, since doing so would mean
        # editing the frozen pages/ retry loops, which isn't "absolutely
        # required" for a config-cleanup pass.

        self._heading(scroll, "Parallelism & Execution")
        self._field(scroll, "parallel_browsers",         "Parallel Browsers", str(self._cfg.parallel_browsers))
        self._field(scroll, "execution.max_workers",     "Max Workers (ceiling)", str(self._cfg.max_workers))
        self._field(scroll, "execution.variant_timeout", "Variant Timeout (s)", str(self._cfg.variant_timeout))
        # "Module Timeout" was removed (config cleanup, 2026): no runner
        # ever enforced a per-module timeout — the value was read only by
        # this settings page. Real enforcement would need a thread-based
        # timeout wrapper around each plugin.run() call, a bigger change
        # with real risk (killing a thread mid-Selenium-command can leave
        # a browser session in a bad state) that deserves its own design
        # pass rather than being bundled into config cleanup.
        self._field(scroll, "execution.debug_variant_limit", "Debug Variant Limit", str(self._cfg.debug_variant_limit))

        self._heading(scroll, "Debug & Performance")
        self._bool(scroll, "debug_mode",                  "Debug Mode",          self._cfg.debug_mode)
        self._bool(scroll, "developer_mode",              "Developer Mode",      self._cfg.developer_mode)
        self._bool(scroll, "performance_logging.enabled", "Performance Logging", self._cfg.performance_logging_enabled)

        self._heading(scroll, "On Failure")
        self._bool(scroll, "on_failure.dom_snapshot",         "Save DOM Snapshot",      self._cfg.dom_snapshot_on_failure)
        self._bool(scroll, "on_failure.browser_console_dump", "Save Console Log",       self._cfg.browser_console_dump_on_failure)
        self._bool(scroll, "on_failure.continue_on_failure",  "Continue After Failure", self._cfg.continue_on_failure)

        self._heading(scroll, "Reports")
        self._bool(scroll, "reports.html",                 "Generate HTML Report", self._cfg.report_html)
        self._bool(scroll, "reports.json",                 "Generate JSON Report", self._cfg.report_json)
        self._bool(scroll, "reports.include_system_info",  "Include System Info",  self._cfg.include_system_info)
        self._bool(scroll, "reports.include_js_errors",    "Include JS Errors",    self._cfg.include_js_errors)
        self._bool(scroll, "reports.open_on_complete",     "Auto-open Report",     self._cfg.open_on_complete)

        self._heading(scroll, "Logging")
        self._choice(scroll, "logging.level", "Log Level", self._cfg.log_level, _LOG_LEVELS)

        self._heading(scroll, "Learning Mode")
        self._bool(scroll,  "learning_mode.enabled",       "Enable Learning Mode (blueprint cache/reuse)",
                   self._cfg.learning_mode_enabled)
        self._field(scroll, "learning_mode.max_age_hours", "Cache Max Age (hours)",
                    str(self._cfg.learning_mode_max_age_hours))

        self._heading(scroll, "Flight Recorder (diagnostics)")
        self._bool(scroll, "flight_recorder.enabled", "Enable Flight Recorder",
                   self._cfg.flight_recorder_enabled)
        self._field(scroll, "flight_recorder.trigger.confidence_threshold", "Low-Confidence Threshold",
                    str(self._cfg.flight_recorder_confidence_threshold))

        btn_row = self._btn_row

        make_button(
            btn_row, text="Save & Apply", command=self._save,
            variant="primary", font=_BTN_FONT,
        ).pack(side=tk.LEFT)

        make_button(
            btn_row, text="Reload from Disk", command=self._reload,
            variant="secondary", font=_LBL_FONT,
        ).pack(side=tk.LEFT, padx=(Theme.SPACE_SM, 0))

    # ── Field helpers ─────────────────────────────────────────────────────
    def _heading(self, parent, text: str) -> None:
        tk.Frame(parent, height=1, bg=Theme.CARD_BORDER).pack(
            fill=tk.X, pady=(Theme.SPACE_MD, Theme.SPACE_SM), padx=4)
        tk.Label(
            parent, text=text, font=_SUBH_FONT, anchor="w",
            bg=Theme.APP_BG, fg=Theme.TEXT).pack(fill=tk.X, padx=4, pady=(0, 4))

    def _field(self, parent, key: str, label: str, value: str) -> None:
        row = tk.Frame(parent, bg=Theme.APP_BG)
        row.pack(fill=tk.X, padx=4, pady=3)

        # wraplength matches width=_LABEL_WIDTH's own pixel measurement --
        # without it, the one real label longer than 28 characters
        # ("Enable Learning Mode (blueprint cache/reuse)") was silently
        # clipped mid-word at the label's fixed pixel width instead of
        # wrapping to a second line (tk.Label's `width=` is a MINIMUM
        # width when wraplength is unset, but becomes the wrap boundary
        # once it is set).
        tk.Label(row, text=label, font=_LBL_FONT, width=_LABEL_WIDTH, anchor="w",
                  wraplength=200, justify=tk.LEFT,
                  bg=Theme.APP_BG, fg=Theme.TEXT).pack(
            side=tk.LEFT
        )

        var = tk.StringVar(value=value)
        self._vars[key] = var

        tk.Entry(
            row, textvariable=var, highlightthickness=1, highlightbackground=Theme.CARD_BORDER,
            font=_SMALL, width=36, bg=Theme.CARD_BG, fg=Theme.TEXT,
        ).pack(side=tk.LEFT, padx=(8, 0), ipady=6)

    def _bool(self, parent, key: str, label: str, value: bool) -> None:
        row = tk.Frame(parent, bg=Theme.APP_BG)
        row.pack(fill=tk.X, padx=4, pady=3)

        # wraplength matches width=_LABEL_WIDTH's own pixel measurement --
        # without it, the one real label longer than 28 characters
        # ("Enable Learning Mode (blueprint cache/reuse)") was silently
        # clipped mid-word at the label's fixed pixel width instead of
        # wrapping to a second line (tk.Label's `width=` is a MINIMUM
        # width when wraplength is unset, but becomes the wrap boundary
        # once it is set).
        tk.Label(row, text=label, font=_LBL_FONT, width=_LABEL_WIDTH, anchor="w",
                  wraplength=200, justify=tk.LEFT,
                  bg=Theme.APP_BG, fg=Theme.TEXT).pack(
            side=tk.LEFT
        )

        var = tk.BooleanVar(value=value)
        self._vars[key] = var

        # Plain tk.Checkbutton bound to the same tk.BooleanVar as CTkSwitch
        # used — behavior (on/off state, .get()/.set()) is identical;
        # visually a checkbox rather than a sliding switch (see final
        # report for this tradeoff). Deliberately NOT overriding
        # highlightthickness/bd here — doing so (as a prior version of this
        # page did) suppresses the checkbox indicator's own checked/
        # unchecked rendering on this Tk build, making toggles look blank
        # regardless of their actual state. text="" (no label) also
        # collapses the widget to zero visible width on this Tk build, so
        # an explicit padx/pady keeps the indicator box itself reserved
        # screen space instead of shrinking away entirely. bg/activebackground
        # are safe to set (only highlightthickness/bd/relief are the
        # documented no-render trap on this Tk build).
        tk.Checkbutton(
            row, text="", variable=var, onvalue=True, offvalue=False,
            padx=4, pady=4, bg=Theme.APP_BG, activebackground=Theme.APP_BG,
            selectcolor=Theme.CARD_BG,
        ).pack(side=tk.LEFT, padx=(8, 0))

    def _choice(self, parent, key: str, label: str, value: str, choices: list) -> None:
        row = tk.Frame(parent, bg=Theme.APP_BG)
        row.pack(fill=tk.X, padx=4, pady=3)

        # wraplength matches width=_LABEL_WIDTH's own pixel measurement --
        # without it, the one real label longer than 28 characters
        # ("Enable Learning Mode (blueprint cache/reuse)") was silently
        # clipped mid-word at the label's fixed pixel width instead of
        # wrapping to a second line (tk.Label's `width=` is a MINIMUM
        # width when wraplength is unset, but becomes the wrap boundary
        # once it is set).
        tk.Label(row, text=label, font=_LBL_FONT, width=_LABEL_WIDTH, anchor="w",
                  wraplength=200, justify=tk.LEFT,
                  bg=Theme.APP_BG, fg=Theme.TEXT).pack(
            side=tk.LEFT
        )

        var = tk.StringVar(value=value)
        self._vars[key] = var

        ttk.Combobox(
            row, textvariable=var, values=choices, state="readonly",
            font=_SMALL, width=22,
        ).pack(side=tk.LEFT, padx=(8, 0))

    # ── Save / Reload ─────────────────────────────────────────────────────
    def _save(self) -> None:
        try:
            for key, var in self._vars.items():
                raw = var.get()
                if isinstance(raw, bool):
                    self._cfg.set(key, raw)
                elif isinstance(raw, str):
                    for cast in (int, float):
                        try:
                            self._cfg.set(key, cast(raw))
                            break
                        except ValueError:
                            pass
                    else:
                        self._cfg.set(key, raw)
            self._cfg.save()
            messagebox.showinfo("Settings", "Configuration saved and applied.", parent=self)
        except Exception as exc:
            messagebox.showerror("Error", str(exc), parent=self)

    def _reload(self) -> None:
        self._cfg.reload()
        for child in self.winfo_children():
            child.destroy()
        self._vars.clear()
        self._build()
