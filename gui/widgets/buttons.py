"""
UCIP GUI
gui/widgets/buttons.py -- shared tk.Button factory. Every button in gui/
should be constructed via make_button() instead of a raw tk.Button(...) call
with a hand-rolled chrome dict, so color/relief/hover/disabled styling stays
centralized in gui.themes.palette.Theme.

Public API
----------
make_button(parent, text, command=None, variant="primary"|"secondary"|"small", **overrides) -> tk.Button
    Returns a plain tk.Button -- a bare `.configure(state=...)` call site
    still works (text just mutes), but prefer set_button_enabled() below
    so the fill visibly grays out too.

set_button_enabled(btn, enabled: bool) -> None
    Disables/enables a make_button()-made button AND swaps its fill to
    Theme.BTN_DISABLED_BG / back to its own enabled bg -- state= alone
    only mutes the text color, which barely reads as "disabled" against
    a solid-accent primary button's full-strength blue fill.

make_nav_button(parent, text, command=None, **overrides) -> tk.Button
configure_nav_state(btn, active: bool) -> None
    Separate pair for sidebar navigation buttons, which use a persistent
    selected/not-selected state model rather than press-feedback chrome.
"""
from __future__ import annotations

import tkinter as tk
from typing import Callable, Optional

from gui.themes.palette import Theme

_VARIANTS = {
    "primary": dict(
        bg=Theme.ACCENT, fg=Theme.TEXT_ON_ACCENT,
        activebackground=Theme.ACCENT_HOVER, activeforeground=Theme.TEXT_ON_ACCENT,
        disabledforeground=Theme.BTN_DISABLED_TEXT,
        font=Theme.FONT_BTN,
        relief=tk.RAISED, bd=1,
        padx=Theme.SPACE_MD, pady=Theme.SPACE_SM,
        cursor="hand2",
    ),
    "secondary": dict(
        bg=Theme.BTN_SECONDARY_BG, fg=Theme.TEXT,
        activebackground=Theme.BTN_SECONDARY_BG_HOVER, activeforeground=Theme.TEXT,
        disabledforeground=Theme.BTN_DISABLED_TEXT,
        font=Theme.FONT_BODY,
        relief=tk.RAISED, bd=1,
        highlightbackground=Theme.BTN_SECONDARY_BORDER, highlightthickness=1,
        padx=Theme.SPACE_SM, pady=Theme.SPACE_XS + 1,
        cursor="hand2",
    ),
    "small": dict(
        bg=Theme.BTN_SECONDARY_BG, fg=Theme.TEXT,
        activebackground=Theme.BTN_SECONDARY_BG_HOVER, activeforeground=Theme.TEXT,
        disabledforeground=Theme.BTN_DISABLED_TEXT,
        font=Theme.FONT_TINY,
        relief=tk.RAISED, bd=1,
        highlightbackground=Theme.BTN_SECONDARY_BORDER, highlightthickness=1,
        padx=Theme.SPACE_SM, pady=max(Theme.SPACE_XS - 1, 1),
        cursor="hand2",
    ),
}


def make_button(
    parent,
    text: str,
    command: Optional[Callable] = None,
    variant: str = "secondary",
    **overrides,
) -> tk.Button:
    """Construct a themed tk.Button. `overrides` wins over the variant
    chrome dict (e.g. a caller passing font= or state="disabled" up front)."""
    chrome = dict(_VARIANTS.get(variant, _VARIANTS["secondary"]))
    chrome.update(overrides)
    btn = tk.Button(parent, text=text, command=command, **chrome)
    # Tag with its own enabled bg so set_button_enabled() can restore it --
    # tk.Button has no `disabledbackground` option (only disabledforeground),
    # so a disabled PRIMARY button otherwise keeps its full solid accent
    # fill with only slightly muted text, reading as if it were still
    # clickable. Stashed on the widget itself rather than a second dict
    # the caller would have to keep in sync with the button by hand.
    btn._ucip_enabled_bg = chrome.get("bg", Theme.BTN_SECONDARY_BG)
    return btn


def set_button_enabled(btn: tk.Button, enabled: bool) -> None:
    """Preferred over a bare `.configure(state=...)` call for any button
    made by make_button(): also swaps the fill to Theme.BTN_DISABLED_BG
    when disabled (state= alone only mutes the text, which barely reads
    as "disabled" on a solid-accent primary button) and restores the
    button's own enabled bg (primary's accent blue, secondary's neutral
    gray, ...) when re-enabled, rather than a single shared color that
    would erase the primary/secondary distinction on every re-enable."""
    if enabled:
        btn.configure(state="normal", bg=getattr(btn, "_ucip_enabled_bg", Theme.BTN_SECONDARY_BG))
    else:
        btn.configure(state="disabled", bg=Theme.BTN_DISABLED_BG)


# ── Sidebar navigation buttons ──────────────────────────────────────────────
# Distinct state model from action buttons: persistent selected/not-selected,
# not momentary press feedback. Kept as a separate small factory pair rather
# than folding into make_button()'s variant enum.
_NAV_VARIANTS = {
    "inactive": dict(
        bg=Theme.APP_BG, fg=Theme.TEXT,
        activebackground=Theme.BTN_SECONDARY_BG_HOVER, activeforeground=Theme.TEXT,
        disabledforeground=Theme.BTN_DISABLED_TEXT,
        font=(Theme.FONT_FAMILY, 11, "normal"),
        relief=tk.FLAT, bd=0, anchor="w",
        cursor="hand2",
    ),
    "active": dict(
        bg=Theme.ACCENT_TINT, fg=Theme.ACCENT,
        activebackground=Theme.ACCENT_TINT, activeforeground=Theme.ACCENT,
        disabledforeground=Theme.BTN_DISABLED_TEXT,
        font=(Theme.FONT_FAMILY, 11, "bold"),
        relief=tk.FLAT, bd=0, anchor="w",
        cursor="hand2",
    ),
}


def make_nav_button(parent, text: str, command: Optional[Callable] = None, **overrides) -> tk.Button:
    """Construct a sidebar nav button in its default (inactive) chrome."""
    chrome = dict(_NAV_VARIANTS["inactive"])
    chrome.update(overrides)
    return tk.Button(parent, text=text, command=command, **chrome)


def configure_nav_state(btn: tk.Button, active: bool) -> None:
    """Flip an existing nav button between active/inactive chrome."""
    btn.configure(**(_NAV_VARIANTS["active"] if active else _NAV_VARIANTS["inactive"]))
