"""
UCIP GUI
gui/widgets/card.py -- shared "card" tk.Frame factory: consistent
highlightthickness/highlightbackground border chrome and background fill.
Promoted from gui/pages/discovery_compare_page.py's private _card() helper
(the only existing precedent for this pattern) so every gui/ file building a
bordered panel/card uses the same border color and card background instead
of each hand-rolling "#9ca3af" independently.

Public API
----------
make_card(parent, **overrides) -> tk.Frame
cap_card_width(card, host, max_width=DEFAULT_MAX_CONTENT_WIDTH) -> None
"""
from __future__ import annotations

import tkinter as tk

from gui.themes.palette import Theme

# A form/list-style card (Settings' field list, Dashboard's summary card)
# reads as a few narrow rows of labels/entries -- on an ultra-wide/1920px+
# window, letting that card pack(fill=X) all the way to the window edge
# doesn't "use the space", it just strands the content in the top-left
# corner of a huge, mostly-empty card. Pages with genuinely wide content
# (tables, progress bars, multi-column grids -- Run/Reports/Discovery)
# stay full-width; this cap is only opted into by the narrow-content pages.
DEFAULT_MAX_CONTENT_WIDTH = 980


def make_card(parent, **overrides) -> tk.Frame:
    """Construct a themed card-style tk.Frame (white fill, visible border).

    Internal content padding is a per-call-site concern (pack/grid with
    Theme.SPACE_* values) -- this factory only owns the outer chrome.
    """
    chrome = dict(
        bg=Theme.CARD_BG,
        highlightthickness=1,
        highlightbackground=Theme.CARD_BORDER,
    )
    chrome.update(overrides)
    return tk.Frame(parent, **chrome)


def cap_card_width(card: tk.Widget, host: tk.Widget, max_width: int = DEFAULT_MAX_CONTENT_WIDTH) -> None:
    """Keep `card` (already packed with fill=tk.X by the caller, unchanged)
    from growing past `max_width` on a wide window, without switching its
    geometry manager away from pack() -- achieved by shrinking its `padx`
    so the pack cavity itself never offers the card more than max_width,
    recalculated on every <Configure> of `host` (the page/section the card
    lives in). Card stays left-aligned, matching every page's left-aligned
    heading -- this is not a centering helper.

    `card` can be a plain tk widget OR a StableScrollableFrame -- the
    latter redirects .pack()/.pack_forget() to an internal `_outer` frame
    (see gui/widgets/stable_scroll.py) but has no matching pack_info()/
    pack_configure(), so this resolves to `_outer` first when present.
    """
    target = getattr(card, "_outer", card)

    def _on_resize(event=None) -> None:
        host_width = host.winfo_width()
        if host_width <= 1:
            return
        extra = max(0, host_width - max_width)
        info = target.pack_info()
        base_padx = info.get("padx", 0)
        if isinstance(base_padx, tuple):
            left_pad = base_padx[0]
        else:
            left_pad = base_padx
        try:
            left_pad = int(left_pad)
        except (TypeError, ValueError):
            left_pad = 0
        target.pack_configure(padx=(left_pad, left_pad + extra))

    host.bind("<Configure>", _on_resize, add="+")
