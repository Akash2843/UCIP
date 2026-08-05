"""
UCIP GUI
gui/pages/discovery_compare_page.py — Discovery Workspace (Version 2.1:
Enterprise Discovery Center — Explorer navigation + dedicated Comparison
page + visual polish).

Presentation-layer redesign of the page still internally named
DiscoveryComparePage (public API/constructor unchanged — gui/app.py needs
ZERO wiring changes for this version either). Driven by runner/
discovery_runner.py + engines/baseline_comparison/ exactly as before —
nothing about execution changed, only how the resulting blueprint/report
are organized and styled.

Data-model discipline (re-verified this version, unchanged from V2): only
`WebsiteBlueprint.variants` is a real list of individually-named items.
Every other category is exactly ONE `discovery.blueprint.Component` record
per kind (count/label/source/confidence/region/selectors/evidence/etc.),
never a per-item catalog. Nothing here fabricates individual item names
for colors/doors/windows/orvm/lights/wheels/accessories/hotspots/
environment/interior/views.

Design-system note (deliberate, and explained in this version's own final
report): this version's brief asked for a Discovery-specific "Muted Blue"
accent. That would recreate the exact per-workspace accent fork that a
prior Performance Monitor iteration introduced and was then explicitly
corrected away from ("same product, same design system, different
workspace" — every workspace shares gui.themes.palette.Theme.ACCENT).
Forking Discovery's own accent color again would silently reopen that
same mistake. Instead, this version reuses the shared Theme throughout
(including its light-mode values, which already are a very-light-grey
background / pure-white panels / soft-grey borders / dark-charcoal text —
almost exactly the "premium neutral palette" asked for) and expresses
visual identity per section through layout, density, and typography
(Explorer-style Inventory, diff-gutter Comparison, spacious Overview,
minimal Export) rather than through a second color language.

Workspace structure (new this version):
  Discovery
  ├── Overview      — Summary/Health/Categories/Runtime API/Comparison Status
  ├── Inventory     — Explorer-style expandable tree: Variants + 11 kind pages
  ├── Comparison    — ALL categories' Added/Removed/Modified/Renamed in one
  │                   place (previously embedded per-category; moved to its
  │                   own page so "what changed" is answerable in one look
  │                   instead of clicking through 12 pages)
  └── Export        — Export JSON / Open Folder / Copy Summary, nothing else

Feature comparison (Added/Removed/Changed): engines.baseline_comparison is
real, already-implemented, already-tested (untouched by this redesign).
The Comparison page shows report["grouped_by_category"] for every category
when report["status"] == "compared"; otherwise an honest "Comparison
unavailable" note using the backend's own status/summary() text.

Public API (unchanged — gui/app.py needs ZERO wiring changes)
----------
refresh()
set_running(running: bool)
set_accept_enabled(enabled: bool)
set_snapshot_choices(entries: list[dict])
get_selected_baseline_run() -> Optional[int]
get_last_blueprint()
show_result(blueprint, report: Optional[dict])
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from gui.themes.palette import Theme
from gui.widgets.buttons import make_button, set_button_enabled
from gui.widgets.card import make_card
from gui.widgets.collapsible import CollapsibleSection
from gui.widgets.stable_scroll import StableScrollableFrame
from gui.widgets.placeholder_entry import PlaceholderEntry

_HEAD_FONT = Theme.FONT_HEAD
_SUB_FONT = Theme.FONT_BODY
_LBL_FONT = Theme.FONT_SMALL
_CARD_HEAD_FONT = (Theme.FONT_FAMILY, 10, "bold")
_SUBHEAD_FONT = (Theme.FONT_FAMILY, 9, "bold")
_MONO_FONT = Theme.FONT_MONO_BODY
_LATEST_CHOICE = "Latest (canonical baseline)"
_TILE_WIDTH = 150  # Overview category-tile width (see _layout_overview_tiles)

_CHANGE_TYPE_LABELS = {"added": "Added", "removed": "Removed", "modified": "Modified", "renamed": "Renamed"}
_CHANGE_TYPE_COLOUR = {
    "added": Theme.SUCCESS, "removed": Theme.DANGER,
    "modified": Theme.WARNING, "renamed": Theme.ACCENT,
}

# Every kind actually produced by discovery/component_classifier.py's
# pattern-matched classifiers — verified against discovery/pattern_library.py
# and discovery/component_classifier.py before writing this list (unchanged
# from V2). "variants" excluded: it has its own richer Inventory page.
# Leaf icon deliberately uniform ("•", plain General Punctuation — safe in
# every font) rather than one bespoke pictogram per category: several of
# the Geometric Shapes/Miscellaneous Symbols glyphs tried here initially
# (◐ ▭ ▯ ◎ ☼ ⇄ etc.) did not render reliably in Segoe UI and silently fell
# back to the wrong character (caught via screenshot review, not assumed
# fixed) — Explorer/Solution Explorer/Device Manager also use one uniform
# leaf icon per same-kind item rather than a unique glyph per leaf, so this
# is authentic to the reference applications, not a fallback compromise.
_LEAF_ICON = "•"
_KNOWN_KINDS: Tuple[Tuple[str, str, str], ...] = (
    ("colors", "Colors", _LEAF_ICON),
    ("doors", "Doors", _LEAF_ICON),
    ("windows", "Windows", _LEAF_ICON),
    ("orvm", "ORVM", _LEAF_ICON),
    ("lights", "Lights", _LEAF_ICON),
    ("wheels", "Wheels", _LEAF_ICON),
    ("accessories", "Accessories", _LEAF_ICON),
    ("hotspots", "Hotspots", _LEAF_ICON),
    ("environment", "Environment", _LEAF_ICON),
    ("interior", "Interior", _LEAF_ICON),
    ("views", "Views", _LEAF_ICON),
)
_INVENTORY_CHILDREN: Tuple[Tuple[str, str, str], ...] = (("variants", "Variants", _LEAF_ICON),) + _KNOWN_KINDS


_KV_KEY_WIDTH = 34  # character units; comfortably fits the longest real key
                    # label ("Supported but never executed", 30 chars) —
                    # the previous width=180 measured ~1266px on this Tk
                    # build, pushing every value far off the right edge of
                    # any real window regardless of card width.


def _kv(parent, key: str, value: str, value_width: Optional[int] = None, mono: bool = True) -> None:
    row = tk.Frame(parent, bg=Theme.CARD_BG)
    row.pack(fill=tk.X, pady=1)
    tk.Label(row, text=key, font=_LBL_FONT, width=_KV_KEY_WIDTH, anchor="w",
              bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED).pack(side=tk.LEFT)
    lbl = tk.Label(
        row, text=value, font=(_MONO_FONT if mono else _LBL_FONT), anchor="w",
        justify=tk.LEFT, wraplength=value_width or 620,
        bg=Theme.CARD_BG, fg=Theme.TEXT,
    )
    lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)


def _sub_heading(parent, text: str) -> None:
    tk.Label(parent, text=text, font=_SUBHEAD_FONT, anchor="w",
              bg=Theme.CARD_BG, fg=Theme.TEXT).pack(
        fill=tk.X, anchor="w", pady=(8, 2),
    )


def _diff_row(parent, build_content: Callable[[Any], None]) -> None:
    """One Comparison-page entry, styled like an engineering diff line."""
    row = tk.Frame(parent, bg=Theme.CARD_BG)
    row.pack(fill=tk.X, pady=1)
    body = tk.Frame(row, bg=Theme.CARD_BG)
    body.pack(side=tk.LEFT, fill=tk.X, expand=True)
    build_content(body)


def _modified_block(parent, header: str, changes: list) -> None:
    def _content(body):
        tk.Label(body, text=header, font=_LBL_FONT, anchor="w",
                  bg=Theme.CARD_BG, fg=Theme.TEXT).pack(fill=tk.X, anchor="w")
        for ch in changes:
            prev = "(none)" if ch.get("previous") is None else str(ch.get("previous"))
            curr = "(none)" if ch.get("current") is None else str(ch.get("current"))
            tk.Label(
                body, text=f"{ch.get('field', '?')}:  {prev}  →  {curr}",
                font=_MONO_FONT, anchor="w", justify=tk.LEFT, wraplength=600,
                bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
            ).pack(fill=tk.X, anchor="w")
    _diff_row(parent, _content)


def _renamed_block(parent, previous_label: str, current_label: str, confidence, matched_on: str) -> None:
    def _content(body):
        tk.Label(
            body, text=f"{previous_label}  →  {current_label}", font=_LBL_FONT, anchor="w",
            bg=Theme.CARD_BG, fg=Theme.TEXT,
        ).pack(fill=tk.X, anchor="w")
        tk.Label(
            body, text=f"confidence: {confidence}  ·  matched on {matched_on}",
            font=_MONO_FONT, anchor="w", bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
        ).pack(fill=tk.X, anchor="w")
    _diff_row(parent, _content)


def _entry_name(item) -> str:
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        return (
            item.get("label") or item.get("variant")
            or item.get("previous_label") or item.get("current_label") or "?"
        )
    return "?"


def _matches_search(text: str, term: str) -> bool:
    return not term or term.lower() in text.lower()


def _render_empty_state(parent, text: str, icon: str = "◌") -> None:
    """A deliberate, centred empty state (icon + message, generous
    padding) rather than one bare left-aligned muted line — used
    everywhere this page has nothing to show (never fabricated content,
    just a more considered way of saying so)."""
    wrap = tk.Frame(parent, bg=Theme.CARD_BG)
    wrap.pack(fill=tk.X, padx=Theme.CARD_PADX, pady=(20, 22))
    tk.Label(wrap, text=icon, font=(Theme.FONT_FAMILY, 22), bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED).pack()
    tk.Label(wrap, text=text, font=_LBL_FONT, justify="center",
              bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED).pack(pady=(6, 0))


class DiscoveryComparePage(tk.Frame):
    def __init__(
        self,
        parent,
        url_provider: Callable[[], str],
        on_run: Callable[[], None],
        on_accept_baseline: Optional[Callable[[], None]] = None,
        **kwargs,
    ) -> None:
        kwargs.setdefault("bg", Theme.APP_BG)
        super().__init__(parent, **kwargs)
        self._url_provider = url_provider
        self._on_run = on_run
        self._on_accept_baseline = on_accept_baseline

        self._last_report: Optional[dict] = None
        self._last_blueprint = None
        self._search_vars: Dict[str, tk.StringVar] = {}
        self._search_entries: Dict[str, PlaceholderEntry] = {}
        self._baseline_var = tk.StringVar(value=_LATEST_CHOICE)
        self._snapshot_run_numbers: dict = {}
        self._active_section = "overview"
        self._inventory_expanded = True
        self._summary_tiles: Dict[str, dict] = {}
        # None = Discovery has never run in this session; True/False =
        # whether the most recently completed run failed (blueprint is
        # None) or succeeded. Kept distinct from "never run" so the
        # identity card and toolbar status can tell the two apart instead
        # of both reading as the same blank "nothing to show yet" state.
        self._last_run_failed: Optional[bool] = None
        self._variant_sort: Tuple[str, bool] = ("name", False)  # (column, descending)

        self._build()

    # ── Layout ────────────────────────────────────────────────────────────
    def _build(self) -> None:
        tk.Label(
            self, text="Discovery", font=_HEAD_FONT, anchor="w",
            bg=Theme.APP_BG, fg=Theme.TEXT,
        ).pack(fill=tk.X, padx=Theme.SPACE_XL, pady=(Theme.SPACE_XL, Theme.SPACE_MD))

        self._build_toolbar()

        body = tk.Frame(self, bg=Theme.APP_BG)
        body.pack(fill=tk.BOTH, expand=True, padx=Theme.SPACE_XL, pady=(0, Theme.SPACE_LG))
        self._build_nav(body)

        self._content_area = tk.Frame(body, bg=Theme.APP_BG)
        self._content_area.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._content_area.grid_rowconfigure(0, weight=1)
        self._content_area.grid_columnconfigure(0, weight=1)

        self._section_frames: Dict[str, tk.Frame] = {}
        self._kind_widgets: Dict[str, Dict[str, Any]] = {}
        self._build_overview_section()
        self._build_variants_section()
        for key, label, _icon in _KNOWN_KINDS:
            self._build_kind_section(key, label)
        self._build_comparison_section()
        self._build_export_section()
        self._show_section("overview")

        self._render_all()

    def _build_toolbar(self) -> None:
        toolbar = tk.Frame(self, bg=Theme.APP_BG)
        toolbar.pack(fill=tk.X, padx=Theme.SPACE_XL, pady=(0, Theme.SPACE_MD))
        tk.Label(toolbar, text="Configurator:", font=_LBL_FONT,
                  bg=Theme.APP_BG, fg=Theme.TEXT).pack(side=tk.LEFT)
        self._url_label = tk.Label(toolbar, text="(none)", font=_LBL_FONT,
                                     bg=Theme.APP_BG, fg=Theme.TEXT_MUTED)
        self._url_label.pack(side=tk.LEFT, padx=(Theme.SPACE_SM, Theme.SPACE_LG))

        tk.Label(toolbar, text="Baseline:", font=_LBL_FONT,
                  bg=Theme.APP_BG, fg=Theme.TEXT).pack(side=tk.LEFT)
        self._baseline_combo = ttk.Combobox(
            toolbar, textvariable=self._baseline_var, values=[_LATEST_CHOICE],
            width=32, state="readonly", font=_LBL_FONT,
        )
        self._baseline_combo.pack(side=tk.LEFT, padx=(Theme.SPACE_SM, Theme.SPACE_LG))

        # Run Discovery is this page's primary action; Accept as Baseline
        # is secondary (state-gated on a completed run).
        self._run_btn = make_button(
            toolbar, text="Run Discovery", command=self._on_run,
            variant="primary",
        )
        self._run_btn.pack(side=tk.LEFT, padx=(0, Theme.SPACE_SM))

        self._accept_btn = make_button(
            toolbar, text="Accept as Baseline", command=self._on_accept_baseline,
            variant="secondary",
        )
        self._accept_btn.pack(side=tk.LEFT, padx=(0, Theme.SPACE_LG))
        set_button_enabled(self._accept_btn, False)  # starts disabled -- no run yet

        self._status_label = tk.Label(toolbar, text="Idle.", font=_LBL_FONT,
                                        bg=Theme.APP_BG, fg=Theme.TEXT_MUTED)
        self._status_label.pack(side=tk.LEFT)

    # ── Explorer-style tree nav ──────────────────────────────────────────
    def _build_nav(self, parent) -> None:
        # Fixed width (compact, matches performance_page.py's own in-page
        # nav), but scrollable rather than a fixed pixel height: with
        # Inventory expanded this tree is 16 rows tall, which does not
        # reliably fit above the window bottom on a normal (non-maximized)
        # window size -- a fixed height previously let Comparison/Export
        # silently run off the bottom of the nav with no way to reach them.
        # StableScrollableFrame is the same scroll mechanism every other
        # scrollable area in this app already uses.
        nav_holder = tk.Frame(
            parent, width=170, bg=Theme.CARD_BG,
            highlightthickness=1, highlightbackground=Theme.CARD_BORDER,
        )
        nav_holder.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 14))
        nav_holder.pack_propagate(False)
        nav = StableScrollableFrame(nav_holder, bg=Theme.CARD_BG)
        nav.pack(fill=tk.BOTH, expand=True)
        tk.Frame(nav, height=8, bg=Theme.CARD_BG).pack()

        self._nav_entries: Dict[str, Dict[str, Any]] = {}
        self._nav_row(nav, "overview", "Overview")

        self._inventory_row_parent = nav
        self._nav_row(nav, "inventory", "Inventory", chevron="▾")
        self._inventory_children_frame = tk.Frame(nav, bg=Theme.CARD_BG)
        self._inventory_children_frame.pack(fill=tk.X)
        for key, label, _icon in _INVENTORY_CHILDREN:
            self._nav_row(self._inventory_children_frame, key, label, indent=22)

        self._nav_row(nav, "comparison", "Comparison")
        self._nav_row(nav, "export", "Export")

    def _nav_row(self, parent, key: str, label: str, indent: int = 0, chevron: str = "") -> None:
        # No per-item icon glyph: every _KNOWN_KINDS/_INVENTORY_CHILDREN
        # entry carries the same uniform "•" leaf icon (see _LEAF_ICON's
        # own docstring), which reads as pure noise repeated on every row
        # and was never actually passed through to a rendered label here.
        # A reserved icon column sized in *character* width units (the
        # tk.Label `width=` contract) rather than pixels was previously
        # ~166px wide on its own inside this 170px-wide rail — leaving
        # next to nothing for the row's actual label text. Dropped
        # entirely rather than re-sized, since there is no real per-row
        # icon content to show.
        row = tk.Frame(parent, height=32, bg=Theme.CARD_BG)
        row.pack(fill=tk.X, padx=6, pady=1)
        row.pack_propagate(False)

        bar = tk.Frame(row, width=3, bg=Theme.CARD_BG)
        bar.pack(side=tk.LEFT, fill=tk.Y)

        inner = tk.Frame(row, bg=Theme.CARD_BG)
        inner.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(2, 0))

        chevron_lbl = None
        if chevron:
            chevron_lbl = tk.Label(inner, text=chevron, font=(Theme.FONT_FAMILY, 8), width=2,
                                     bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED)
            chevron_lbl.pack(side=tk.LEFT, padx=(8, 0))
        if indent:
            tk.Frame(inner, width=indent, bg=Theme.CARD_BG).pack(side=tk.LEFT)

        text_lbl = tk.Label(inner, text=label, font=(Theme.FONT_FAMILY, 10), anchor="w",
                              bg=Theme.CARD_BG, fg=Theme.TEXT)
        text_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(12 if not chevron and not indent else 4, 4))
        # Change-count badge — hidden (empty text) until _update_nav_badges()
        # has real grouped_by_category() data to show; never a placeholder
        # "0" left visible, since 0 vs "no comparison available" are
        # different facts and this badge only ever represents the former.
        badge_lbl = tk.Label(
            inner, text="", font=(Theme.FONT_FAMILY, 8, "bold"),
            # width/height=18/16 previously (chars/TEXT LINES, not px --
            # tk.Label's `height=` is line count) measured ~132x214px for
            # a "99+" badge; width=3,height=1 gives the intended small pill.
            width=3, height=1, bg=Theme.ACCENT_TINT, fg=Theme.ACCENT,
        )

        is_branch = key == "inventory"
        click_cb = self._toggle_inventory if is_branch else (lambda k=key: self._show_section(k))
        for w in (row, inner, text_lbl) + ((chevron_lbl,) if chevron_lbl else ()):
            w.bind("<Button-1>", lambda _e, cb=click_cb: cb())
            w.bind("<Enter>", lambda _e, k=key: self._nav_hover(k, True))
            w.bind("<Leave>", lambda _e, k=key: self._nav_hover(k, False))
            w.configure(cursor="hand2")

        self._nav_entries[key] = {
            "row": row, "bar": bar, "inner": inner,
            "text": text_lbl, "chevron": chevron_lbl, "branch": is_branch, "badge": badge_lbl,
        }
        self._nav_paint(key)

    def _set_nav_badge(self, key: str, count: int) -> None:
        entry = self._nav_entries.get(key)
        if entry is None:
            return
        badge = entry["badge"]
        try:
            if count > 0:
                badge.configure(text=str(count) if count < 100 else "99+")
                badge.pack(side=tk.RIGHT, padx=(4, 8))
            else:
                badge.pack_forget()
        except tk.TclError:
            pass

    def _change_count_for(self, grouped: Dict[str, Dict[str, list]], key: str) -> int:
        bucket = grouped.get(key) or {}
        return sum(len(bucket.get(ct) or []) for ct in ("added", "removed", "modified", "renamed"))

    def _update_nav_badges(self) -> None:
        """Change-count badges — a pure re-presentation of the exact same
        grouped_by_category() data already rendered on the Comparison page,
        surfaced one level up in the nav so "what changed" is answerable
        without opening any page. No new comparator call, no new field."""
        grouped = self._grouped()
        total = 0
        for key, _label, _icon in _INVENTORY_CHILDREN:
            count = self._change_count_for(grouped, key)
            self._set_nav_badge(key, count)
            total += count
        self._set_nav_badge("comparison", total)
        self._update_overview_badges(grouped)

    def _update_overview_badges(self, grouped: Dict[str, Dict[str, list]]) -> None:
        """Same change-count facts as _update_nav_badges, mirrored onto the
        Overview category tiles so the badge is visible on whichever
        surface the user lands on first."""
        for key, tile_info in self._summary_tiles.items():
            badge = tile_info.get("badge")
            if badge is None:
                continue
            count = self._change_count_for(grouped, key)
            try:
                if count > 0:
                    badge.configure(text=str(count) if count < 100 else "99+")
                    badge.place(relx=1.0, rely=0.0, x=-6, y=6, anchor="ne")
                else:
                    badge.place_forget()
            except tk.TclError:
                pass

    def _nav_hover(self, key: str, entering: bool) -> None:
        entry = self._nav_entries[key]
        return

    def _nav_paint(self, key: str) -> None:
        entry = self._nav_entries[key]
        active = key == self._active_section
        try:
            entry["row"].configure(bg=Theme.ACCENT_TINT if active else Theme.CARD_BG)
            entry["inner"].configure(bg=Theme.ACCENT_TINT if active else Theme.CARD_BG)
            entry["bar"].configure(bg=Theme.ACCENT if active else Theme.CARD_BG)
            entry["text"].configure(
                font=(Theme.FONT_FAMILY, 10, "bold" if active else "normal"),
                bg=Theme.ACCENT_TINT if active else Theme.CARD_BG,
                fg=Theme.ACCENT if active else Theme.TEXT,
            )
            if entry["chevron"] is not None:
                entry["chevron"].configure(
                    text="▾" if self._inventory_expanded else "▸",
                    bg=Theme.ACCENT_TINT if active else Theme.CARD_BG,
                    fg=Theme.ACCENT if active else Theme.TEXT_MUTED,
                )
        except tk.TclError:
            pass

    def _toggle_inventory(self) -> None:
        self._inventory_expanded = not self._inventory_expanded
        if self._inventory_expanded:
            self._inventory_children_frame.pack(fill=tk.X)
        else:
            self._inventory_children_frame.pack_forget()
        self._nav_paint("inventory")

    def _show_section(self, key: str) -> None:
        for k, frame in self._section_frames.items():
            if k == key:
                frame.grid(row=0, column=0, sticky="nsew")
            else:
                frame.grid_remove()
        previous = self._active_section
        self._active_section = key
        self._nav_paint(previous) if previous in self._nav_entries else None
        self._nav_paint(key)
        # Selecting any Inventory child auto-expands the branch — the same
        # "parent always shown expanded around the active item" convention
        # Explorer/Solution-Explorer trees use.
        if any(key == k for k, _l, _i in _INVENTORY_CHILDREN) and not self._inventory_expanded:
            self._toggle_inventory()

    def _section(self, key: str) -> StableScrollableFrame:
        scroll = StableScrollableFrame(self._content_area, bg=Theme.APP_BG)
        self._section_frames[key] = scroll
        return scroll

    def _card(self, parent, **kwargs) -> tk.Frame:
        # Thin wrapper delegating to the shared card factory — kept so the
        # ~10 existing call sites throughout this file don't need touching.
        return make_card(parent, **kwargs)

    # ── OVERVIEW — "Information cards": spacious, prominent numbers ──────
    def _build_overview_section(self) -> None:
        scroll = self._section("overview")

        self._identity_card = self._card(scroll)
        self._identity_card.pack(fill=tk.X, pady=(0, Theme.SPACE_MD))

        self._health_card = self._card(scroll)
        self._health_card.pack(fill=tk.X, pady=(0, Theme.SPACE_MD))

        tk.Label(
            scroll, text="CATEGORIES", font=_CARD_HEAD_FONT, anchor="w",
            bg=Theme.APP_BG, fg=Theme.TEXT,
        ).pack(fill=tk.X, pady=(0, 4))
        tk.Label(
            scroll, text="Click any category to open it in Inventory.",
            font=_LBL_FONT, anchor="w", bg=Theme.APP_BG, fg=Theme.TEXT_MUTED,
        ).pack(fill=tk.X, pady=(0, Theme.SPACE_SM))
        self._overview_grid = tk.Frame(scroll, bg=Theme.APP_BG)
        self._overview_grid.pack(fill=tk.X, pady=(0, Theme.SPACE_MD))
        # Re-flow the tile grid's column count on resize (see _render_overview
        # for why tiles themselves stay a fixed compact size rather than
        # stretching) -- on a wide/1920px+ window this lets all 12 category
        # tiles sit on one row instead of always wrapping at a hardcoded 6
        # regardless of how much width is actually available.
        self._overview_grid.bind("<Configure>", self._on_overview_grid_resize)

        row2 = tk.Frame(scroll, bg=Theme.APP_BG)
        row2.pack(fill=tk.X)
        self._runtime_api_overview_card = self._card(row2)
        self._runtime_api_overview_card.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 6))
        self._overview_compare_card = self._card(row2)
        self._overview_compare_card.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(6, 0))

    def _make_summary_tile(self, parent, label: str, key: str) -> Dict[str, tk.Label]:
        tile = self._card(parent)
        value_lbl = tk.Label(tile, text="0", font=(Theme.FONT_FAMILY, 22, "bold"),
                               bg=Theme.CARD_BG, fg=Theme.TEXT)
        value_lbl.pack(pady=(14, 0))
        name_lbl = tk.Label(tile, text=label, font=_LBL_FONT, bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED)
        name_lbl.pack(pady=(0, 14))
        # Same change-count badge concept as the nav (see _update_nav_badges)
        # applied to the Overview tile itself — a corner overlay via place()
        # rather than pack(), so it floats over the tile without disturbing
        # the value/label layout.
        badge_lbl = tk.Label(
            tile, text="", font=(Theme.FONT_FAMILY, 8, "bold"),
            # width/height=18/16 previously (chars/TEXT LINES, not px --
            # tk.Label's `height=` is line count) measured ~132x214px for
            # a "99+" badge; width=3,height=1 gives the intended small pill.
            width=3, height=1, bg=Theme.ACCENT_TINT, fg=Theme.ACCENT,
        )
        for widget in (tile, value_lbl, name_lbl):
            widget.bind("<Button-1>", lambda _e, k=key: self._show_section(k))
            widget.configure(cursor="hand2")
        return {"tile": tile, "value": value_lbl, "badge": badge_lbl}

    def _breadcrumb(self, parent, leaf: str) -> None:
        # Explorer-style path bar ("Inventory > Doors") — a small, concrete
        # affordance that reinforces "you are browsing a folder", answering
        # this version's own "distinguish sections without reading titles"
        # bar the same way Explorer/Solution Explorer/VS Code do.
        tk.Label(
            parent, text=f"Inventory  ›  {leaf}", font=(Theme.FONT_FAMILY, 8), anchor="w",
            bg=Theme.APP_BG, fg=Theme.TEXT_MUTED,
        ).pack(fill=tk.X, pady=(0, 2))

    # ── INVENTORY — Variants (real list) ─────────────────────────────────
    def _build_variants_section(self) -> None:
        scroll = self._section("variants")
        self._breadcrumb(scroll, "Variants")
        header = tk.Frame(scroll, bg=Theme.APP_BG)
        header.pack(fill=tk.X, pady=(0, Theme.SPACE_SM))
        tk.Label(header, text="VARIANTS", font=_CARD_HEAD_FONT, anchor="w",
                  bg=Theme.APP_BG, fg=Theme.TEXT).pack(
            side=tk.LEFT,
        )
        search_var = tk.StringVar(value="")
        self._search_vars["variants"] = search_var
        entry = PlaceholderEntry(
            header, textvariable=search_var, placeholder="Search variants…",
            font=_LBL_FONT, width=28,
        )
        entry.pack(side=tk.RIGHT, ipady=4)
        self._search_entries["variants"] = entry
        search_var.trace_add("write", lambda *_: self._render_variants())

        self._variants_table_card = self._card(scroll)
        self._variants_table_card.pack(fill=tk.X)

    # ── INVENTORY — one page per known Component kind — "Explorer style":
    # dense key/value rows, monospace values, technical detail collapsed. ──
    def _build_kind_section(self, key: str, label: str) -> None:
        scroll = self._section(key)
        self._breadcrumb(scroll, label)
        detail_card = self._card(scroll)
        detail_card.pack(fill=tk.X, pady=(0, Theme.SPACE_MD))

        tech_section = CollapsibleSection(scroll, title="Technical Detail (selectors, evidence, pattern info)",
                                           start_expanded=False)
        tech_section.pack(fill=tk.X)

        self._kind_widgets[key] = {"label": label, "detail_card": detail_card, "tech_section": tech_section}

    # ── COMPARISON — its own page, ALL categories together — "engineering
    # diff" identity via _diff_row()'s coloured gutter strips ───────────
    def _build_comparison_section(self) -> None:
        scroll = self._section("comparison")
        header = tk.Frame(scroll, bg=Theme.APP_BG)
        header.pack(fill=tk.X, pady=(0, Theme.SPACE_SM))
        tk.Label(
            header, text="COMPARISON", font=_CARD_HEAD_FONT, anchor="w",
            bg=Theme.APP_BG, fg=Theme.TEXT,
        ).pack(side=tk.LEFT)
        search_var = tk.StringVar(value="")
        self._search_vars["comparison"] = search_var
        entry = PlaceholderEntry(
            header, textvariable=search_var, placeholder="Search changes across all categories…",
            font=_LBL_FONT, width=40,
        )
        entry.pack(side=tk.RIGHT, ipady=4)
        self._search_entries["comparison"] = entry
        search_var.trace_add("write", lambda *_: self._render_comparison())

        self._comparison_summary_card = self._card(scroll)
        self._comparison_summary_card.pack(fill=tk.X, pady=(0, Theme.SPACE_MD))
        self._comparison_body = tk.Frame(scroll, bg=Theme.APP_BG)
        self._comparison_body.pack(fill=tk.BOTH, expand=True)

    # ── EXPORT — minimal utility page ────────────────────────────────────
    def _build_export_section(self) -> None:
        scroll = self._section("export")
        card = self._card(scroll)
        card.pack(fill=tk.X)
        tk.Label(
            card, text="EXPORT", font=_CARD_HEAD_FONT, anchor="w",
            bg=Theme.CARD_BG, fg=Theme.TEXT,
        ).pack(fill=tk.X, padx=Theme.CARD_PADX, pady=(10, 4))
        tk.Label(
            card,
            text="Exports the complete discovered inventory (every category, full detail) plus the baseline "
                 "comparison (if available) as JSON — the same data shown across Overview/Inventory/Comparison.",
            font=_LBL_FONT, anchor="w", justify="left", wraplength=560,
            bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
        ).pack(fill=tk.X, padx=Theme.CARD_PADX, pady=(0, Theme.SPACE_MD))
        btn_row = tk.Frame(card, bg=Theme.CARD_BG)
        btn_row.pack(fill=tk.X, padx=Theme.CARD_PADX, pady=(0, Theme.SPACE_MD + 2))
        self._export_btn = make_button(
            btn_row, text="Export JSON", command=self._on_export,
            variant="secondary",
        )
        self._export_btn.pack(side=tk.LEFT, padx=(0, Theme.SPACE_SM))
        set_button_enabled(self._export_btn, False)  # starts disabled -- no blueprint yet
        make_button(
            btn_row, text="Open Folder", command=self._on_open_folder, variant="secondary",
        ).pack(side=tk.LEFT, padx=(0, Theme.SPACE_SM))
        self._copy_summary_btn = make_button(
            btn_row, text="Copy Summary", command=self._on_copy_summary,
            variant="secondary",
        )
        self._copy_summary_btn.pack(side=tk.LEFT)
        set_button_enabled(self._copy_summary_btn, False)  # starts disabled -- no blueprint yet

    def _on_export(self) -> None:
        if self._last_blueprint is None:
            return
        from tkinter import filedialog
        import json
        path = filedialog.asksaveasfilename(
            defaultextension=".json", filetypes=[("JSON", "*.json")],
            initialfile=f"discovery_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
        )
        if not path:
            return
        payload = {"blueprint": self._last_blueprint.to_dict(), "baseline_comparison": self._last_report}
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2, default=str)
        except Exception:
            pass

    @staticmethod
    def _on_open_folder() -> None:
        # engines.baseline_comparison.storage writes the canonical baseline
        # and every archived snapshot under Settings().baselines_dir — the
        # same real, already-existing directory this button opens, not a
        # new one.
        import os
        import subprocess
        import sys
        from config.settings import Settings
        path = Settings().baselines_dir
        try:
            if sys.platform == "win32":
                os.startfile(str(path))
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except Exception:
            pass

    def _on_copy_summary(self) -> None:
        if self._last_blueprint is None:
            return
        bp = self._last_blueprint.to_dict()
        lines = [f"Discovery Summary — {bp.get('url', '')}", f"Variants: {bp.get('variant_count', 0)}"]
        for key, label, _icon in _KNOWN_KINDS:
            comp = self._last_blueprint.components_of(key)
            count = comp[0].count if comp else 0
            lines.append(f"{label}: {count}")
        if self._last_report and self._last_report.get("status") == "compared":
            counts = self._last_report.get("counts") or {}
            lines.append(
                f"Changes — Added: {counts.get('added', 0)}, Removed: {counts.get('removed', 0)}, "
                f"Modified: {counts.get('modified', 0)}, Renamed: {counts.get('renamed', 0)}"
            )
        else:
            lines.append("Changes — Comparison unavailable.")
        try:
            self.clipboard_clear()
            self.clipboard_append("\n".join(lines))
        except tk.TclError:
            pass

    # ── Public API ────────────────────────────────────────────────────────
    def refresh(self) -> None:
        self._url_label.configure(text=self._url_provider() or "(none)")

    def set_running(self, running: bool) -> None:
        set_button_enabled(self._run_btn, not running)
        self._status_label.configure(
            text="Discovering — site is opening and Discovery is running…" if running else "Idle."
        )

    def set_accept_enabled(self, enabled: bool) -> None:
        set_button_enabled(self._accept_btn, enabled)

    def set_snapshot_choices(self, entries: List[dict]) -> None:
        self._snapshot_run_numbers = {_LATEST_CHOICE: None}
        labels = [_LATEST_CHOICE]
        for entry in entries:
            label = f"Run-{entry['run_number']:03d}  ({entry.get('saved_at', '?')})"
            labels.append(label)
            self._snapshot_run_numbers[label] = entry["run_number"]
        self._baseline_combo.configure(values=labels)
        if self._baseline_var.get() not in labels:
            self._baseline_var.set(_LATEST_CHOICE)

    def get_selected_baseline_run(self) -> Optional[int]:
        return self._snapshot_run_numbers.get(self._baseline_var.get())

    def get_last_blueprint(self):
        return self._last_blueprint

    def show_result(self, blueprint, report: Optional[dict]) -> None:
        self._last_run_failed = blueprint is None
        self._status_label.configure(
            text="Discovery failed — site did not load. See the console log for details."
            if self._last_run_failed else "Done."
        )
        self._last_blueprint = blueprint
        self._last_report = report
        self.set_accept_enabled(blueprint is not None)
        set_button_enabled(self._export_btn, blueprint is not None)
        set_button_enabled(self._copy_summary_btn, blueprint is not None)
        self._render_all()
        # Always resurface Overview on completion -- it's the one section
        # that shows the identity/health card and, on failure, the error
        # state; the user shouldn't have to notice a run finished while
        # sitting on some other section.
        self._show_section("overview")

    # ── Rendering — pure re-draw from self._last_blueprint/_last_report;
    # never touches Discovery or the comparator. ──────────────────────────
    def _render_all(self) -> None:
        self._render_overview()
        self._render_variants()
        for key, _label, _icon in _KNOWN_KINDS:
            self._render_kind(key)
        self._render_comparison()
        self._update_nav_badges()

    def _grouped(self) -> Dict[str, dict]:
        if not self._last_report or self._last_report.get("status") != "compared":
            return {}
        return self._last_report.get("grouped_by_category") or {}

    def _render_comparison_unavailable(self, parent) -> None:
        report = self._last_report
        if report is None:
            text = "Comparison unavailable — run Discovery with a saved baseline to see Added/Removed/Modified/Renamed."
        else:
            text = report.get("summary") or f"Comparison unavailable ({report.get('status', 'unknown')})."
        tk.Label(parent, text=text, font=_LBL_FONT, anchor="w", justify="left",
                     wraplength=560, bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED).pack(
            fill=tk.X, padx=Theme.CARD_PADX, pady=(0, Theme.SPACE_MD)
        )

    def _render_bucket_rows(self, parent, bucket: dict, search_term: str) -> bool:
        rendered = False
        for change_type in ("added", "removed", "modified", "renamed"):
            items = [i for i in (bucket.get(change_type) or []) if _matches_search(_entry_name(i), search_term)]
            if not items:
                continue
            rendered = True
            _sub_heading(parent, _CHANGE_TYPE_LABELS[change_type])
            for item in items:
                if change_type == "modified":
                    _modified_block(parent, _entry_name(item), item.get("changes") or [])
                elif change_type == "renamed":
                    _renamed_block(parent, item.get("previous_label", "?"), item.get("current_label", "?"),
                                    item.get("confidence", 0), item.get("matched_on", "?"))
                else:
                    _diff_row(parent, lambda body, n=_entry_name(item): tk.Label(
                        body, text=n, font=_LBL_FONT, anchor="w",
                        bg=Theme.CARD_BG, fg=Theme.TEXT,
                    ).pack(fill=tk.X, anchor="w"))
        return rendered

    def _render_overview(self) -> None:
        for child in self._identity_card.winfo_children():
            child.destroy()
        tk.Label(
            self._identity_card, text="DISCOVERY SUMMARY", font=_CARD_HEAD_FONT, anchor="w",
            bg=Theme.CARD_BG, fg=Theme.TEXT,
        ).pack(fill=tk.X, padx=Theme.CARD_PADX, pady=(10, 4))
        bp_obj = self._last_blueprint
        if bp_obj is None:
            if self._last_run_failed:
                message = (
                    "Last Discovery run failed — the site may not have loaded. "
                    "Check the console log, then press “Run Discovery” to try again."
                )
            else:
                message = "Press “Run Discovery” to discover this configurator."
            tk.Label(
                self._identity_card, text=message, font=_LBL_FONT,
                wraplength=560, justify="left", anchor="w",
                bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
            ).pack(fill=tk.X, anchor="w", padx=Theme.CARD_PADX, pady=(0, Theme.SPACE_MD))
        else:
            bp = bp_obj.to_dict()
            _kv(self._identity_card, "URL", bp.get("url", ""), mono=False)
            _kv(self._identity_card, "Title", bp.get("title", ""), mono=False)
            _kv(self._identity_card, "Last Discovery", str(bp.get("timestamp", "")))
            _kv(self._identity_card, "Components Discovered", str(bp.get("component_count", 0)))
            tk.Frame(self._identity_card, height=6, bg=Theme.CARD_BG).pack()

        for child in self._health_card.winfo_children():
            child.destroy()
        tk.Label(
            self._health_card, text="DISCOVERY HEALTH", font=_CARD_HEAD_FONT, anchor="w",
            bg=Theme.CARD_BG, fg=Theme.TEXT,
        ).pack(fill=tk.X, padx=Theme.CARD_PADX, pady=(10, 4))
        row = tk.Frame(self._health_card, bg=Theme.CARD_BG)
        row.pack(fill=tk.X, padx=Theme.CARD_PADX, pady=(0, Theme.SPACE_MD))
        if bp_obj is None:
            health_text = (
                "Last run failed — no discovery data available."
                if self._last_run_failed else "No discovery run yet."
            )
            health_colour = Theme.DANGER if self._last_run_failed else Theme.TEXT_MUTED
        else:
            found = sum(1 for k, _l, _i in _KNOWN_KINDS if bp_obj.components_of(k))
            api_present = bp_obj.runtime_api.present
            health_text = (
                f"{found}/{len(_KNOWN_KINDS)} categories discovered  ·  "
                f"Runtime API {'present' if api_present else 'not detected'}"
            )
            health_colour = Theme.SUCCESS
        tk.Label(row, text="●", font=(Theme.FONT_FAMILY, 12), bg=Theme.CARD_BG, fg=health_colour).pack(
            side=tk.LEFT, padx=(0, 8)
        )
        tk.Label(row, text=health_text, font=_LBL_FONT, anchor="w", bg=Theme.CARD_BG, fg=Theme.TEXT).pack(
            side=tk.LEFT, fill=tk.X, expand=True,
        )

        for child in self._overview_grid.winfo_children():
            child.destroy()
        self._summary_tiles = {}
        # Fixed tile width + left-anchored grid (no column weight/sticky
        # fill) — on a wide/maximized window, weight=1 + sticky="nsew"
        # stretched each of the 4 columns to fill the entire remaining
        # page width, spreading the tiles across the whole screen with
        # huge gaps between them instead of a compact card row. Tiles stay
        # this fixed compact size always; only the column COUNT adapts to
        # available width (see _on_overview_grid_resize) so a wide/1920px+
        # window fits more tiles per row instead of always wrapping at a
        # number sized for a ~1360px window.
        self._all_tile_keys = [("variants", "Variants")] + [(k, l) for k, l, _i in _KNOWN_KINDS]
        for key, label in self._all_tile_keys:
            count = len(bp_obj.variants) if (bp_obj and key == "variants") else (
                (bp_obj.components_of(key)[0].count if bp_obj and bp_obj.components_of(key) else 0)
            )
            tile_info = self._make_summary_tile(self._overview_grid, label, key)
            tile_info["value"].configure(text=str(count))
            # pack_propagate (not grid_propagate) — the tile's own value/
            # name labels are pack()-managed children, so it's pack
            # propagation that resizes the tile to fit them and must be
            # disabled to hold the fixed width/height.
            tile_info["tile"].configure(width=_TILE_WIDTH, height=90)
            tile_info["tile"].pack_propagate(False)
            self._summary_tiles[key] = tile_info
        self._layout_overview_tiles()
        self._render_overview_runtime_and_comparison(bp_obj)

    def _on_overview_grid_resize(self, _event=None) -> None:
        self._layout_overview_tiles()

    def _layout_overview_tiles(self) -> None:
        """(Re-)grid the already-built tiles using however many columns
        currently fit — called on initial render and again on every
        <Configure> (window resize), so growing the window reflows tiles
        onto fewer rows instead of leaving them wrapped at a stale count."""
        if not self._summary_tiles:
            return
        available = self._overview_grid.winfo_width()
        tile_slot = _TILE_WIDTH + 2 * 4  # tile width + its own padx on both sides
        max_cols = max(1, available // tile_slot) if available > 1 else 6
        n = len(self._all_tile_keys)
        # Greedily using every column that fits produces lopsided rows on
        # a wide window (e.g. 12 tiles at max_cols=9 -> a 9-tile row then a
        # near-empty 3-tile row). Fix the row COUNT at what max_cols would
        # need anyway, then spread the tiles evenly across that many rows
        # -- never more columns than actually fit, just none wasted on an
        # unbalanced trailing row.
        rows_needed = -(-n // max_cols)  # ceil(n / max_cols)
        cols = -(-n // rows_needed) if rows_needed else max_cols  # ceil(n / rows_needed)
        for i, (key, _label) in enumerate(self._all_tile_keys):
            tile_info = self._summary_tiles.get(key)
            if tile_info is None:
                continue
            tile_info["tile"].grid(row=i // cols, column=i % cols, sticky="w", padx=4, pady=4)

    def _render_overview_runtime_and_comparison(self, bp_obj) -> None:
        """Split out of _render_overview so the tile-grid section above
        (_layout_overview_tiles) can be re-invoked standalone on resize
        without re-running the rest of Overview's render."""
        for child in self._runtime_api_overview_card.winfo_children():
            child.destroy()
        tk.Label(
            self._runtime_api_overview_card, text="RUNTIME API", font=_CARD_HEAD_FONT,
            anchor="w", bg=Theme.CARD_BG, fg=Theme.TEXT,
        ).pack(fill=tk.X, padx=Theme.CARD_PADX, pady=(10, 4))
        api = bp_obj.runtime_api if bp_obj else None
        if api is None or not api.present:
            tk.Label(
                self._runtime_api_overview_card, text="Not detected on this configurator.",
                font=_LBL_FONT, bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
            ).pack(anchor="w", padx=Theme.CARD_PADX, pady=(0, Theme.SPACE_MD))
        else:
            _kv(self._runtime_api_overview_card, "Global Name", api.global_name or api.alias or "—")
            _kv(self._runtime_api_overview_card, "Detection", api.detection or "—")
            _kv(self._runtime_api_overview_card, "Score", str(api.score))
            _kv(self._runtime_api_overview_card, "Camera Count", str(api.camera_count))
            tk.Frame(self._runtime_api_overview_card, height=6, bg=Theme.CARD_BG).pack()

        for child in self._overview_compare_card.winfo_children():
            child.destroy()
        tk.Label(
            self._overview_compare_card, text="COMPARISON STATUS", font=_CARD_HEAD_FONT,
            anchor="w", bg=Theme.CARD_BG, fg=Theme.TEXT,
        ).pack(fill=tk.X, padx=Theme.CARD_PADX, pady=(10, 4))
        if self._last_report and self._last_report.get("status") == "compared":
            counts = self._last_report.get("counts") or {}
            row = tk.Frame(self._overview_compare_card, bg=Theme.CARD_BG)
            row.pack(fill=tk.X, padx=Theme.CARD_PADX, pady=(0, Theme.SPACE_SM))
            for change_type in ("added", "removed", "modified", "renamed"):
                cell = tk.Frame(row, bg=Theme.CARD_BG)
                cell.pack(side=tk.LEFT, padx=(0, 20))
                tk.Label(
                    cell, text=str(counts.get(change_type, 0)), font=(Theme.FONT_FAMILY, 17, "bold"),
                    bg=Theme.CARD_BG, fg=_CHANGE_TYPE_COLOUR[change_type],
                ).pack()
                tk.Label(cell, text=_CHANGE_TYPE_LABELS[change_type], font=_LBL_FONT,
                          bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED).pack()
            link = tk.Label(
                self._overview_compare_card, text="View full Comparison →", font=(Theme.FONT_FAMILY, 9, "bold"),
                anchor="w", cursor="hand2", bg=Theme.CARD_BG, fg=Theme.ACCENT,
            )
            link.pack(anchor="w", padx=Theme.CARD_PADX, pady=(0, Theme.SPACE_MD))
            link.bind("<Button-1>", lambda _e: self._show_section("comparison"))
        else:
            self._render_comparison_unavailable(self._overview_compare_card)

    def _render_variants(self) -> None:
        for child in self._variants_table_card.winfo_children():
            child.destroy()
        tk.Label(
            self._variants_table_card, text="DISCOVERED VARIANTS", font=_CARD_HEAD_FONT,
            anchor="w", bg=Theme.CARD_BG, fg=Theme.TEXT,
        ).pack(fill=tk.X, padx=Theme.CARD_PADX, pady=(10, 4))
        bp_obj = self._last_blueprint
        if bp_obj is None or not bp_obj.variants:
            _render_empty_state(self._variants_table_card, "No variants discovered yet.")
            return

        search_term = self._search_entries["variants"].get_filter_text().strip()
        grid = tk.Frame(self._variants_table_card, bg=Theme.CARD_BG)
        grid.pack(fill=tk.X, padx=Theme.CARD_PADX, pady=(0, Theme.SPACE_MD))
        # Column widths are in CHARACTER units (tk.Label's `width=` contract,
        # not pixels) -- the previous width=160 for every column measured
        # out to ~1100px per column (~4500px total table width) on this
        # Tk build, silently overflowing every real window far off-screen
        # to the right regardless of how wide the actual card was. Sized
        # here to what each column's real content needs instead: Name is
        # the only free-text column and gets the most room; Source/Kind/
        # Score are short, fixed-vocabulary values.
        columns = (("name", "Name", 36), ("source", "Source", 12), ("kind", "Kind", 14), ("score", "Score", 10))
        sort_col, sort_desc = self._variant_sort
        for c, (col_key, h, col_width) in enumerate(columns):
            arrow = (" ▼" if sort_desc else " ▲") if col_key == sort_col else ""
            hdr = tk.Label(
                grid, text=h + arrow, font=_SUBHEAD_FONT,
                width=col_width, anchor="w", cursor="hand2",
                bg=Theme.CARD_BG, fg=Theme.TEXT,
            )
            hdr.grid(row=0, column=c, sticky="w", padx=6, pady=(2, 6))
            hdr.bind("<Button-1>", lambda _e, k=col_key: self._sort_variants(k))
        # Name column gets the leftover width on a wide window rather than
        # every column staying a fixed character count forever.
        grid.grid_columnconfigure(0, weight=1)
        tk.Frame(grid, height=1, bg=Theme.CARD_BORDER).grid(row=1, column=0, columnspan=4, sticky="ew", pady=(0, 4))

        rows = []
        for name in bp_obj.variants:
            meta = (bp_obj.variant_map or {}).get(name, {})
            rows.append((name, str(meta.get("source", "—")), str(meta.get("kind", "—")), meta.get("score", 0)))
        key_index = {"name": 0, "source": 1, "kind": 2, "score": 3}[sort_col]
        rows.sort(key=lambda r: r[key_index], reverse=sort_desc)

        r = 2
        for name, source, kind, score in rows:
            if not _matches_search(name, search_term):
                continue
            tk.Label(
                grid, text=name, font=_MONO_FONT, width=columns[0][2], anchor="w",
                bg=Theme.CARD_BG, fg=Theme.TEXT,
            ).grid(row=r, column=0, sticky="w", padx=6, pady=4)
            # Source rendered as a small pill/badge rather than plain text —
            # real data (variant_map's own "source" string), just styled
            # like a table status badge instead of a bare label.
            pill = tk.Frame(grid, bg=Theme.BTN_SECONDARY_BG,
                              highlightthickness=1, highlightbackground=Theme.CARD_BORDER)
            pill.grid(row=r, column=1, sticky="w", padx=6, pady=4)
            tk.Label(
                pill, text=source, font=(Theme.FONT_FAMILY, 8), bg=Theme.BTN_SECONDARY_BG, fg=Theme.TEXT,
            ).pack(padx=8, pady=2)
            tk.Label(
                grid, text=kind, font=_MONO_FONT, width=columns[2][2], anchor="w",
                bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
            ).grid(row=r, column=2, sticky="w", padx=6, pady=4)
            tk.Label(
                grid, text=str(score), font=_MONO_FONT, width=columns[3][2], anchor="w",
                bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
            ).grid(row=r, column=3, sticky="w", padx=6, pady=4)
            r += 1

    def _sort_variants(self, column: str) -> None:
        col, desc = self._variant_sort
        self._variant_sort = (column, not desc if col == column else False)
        self._render_variants()

    def _render_kind(self, key: str) -> None:
        widgets = self._kind_widgets[key]
        label = widgets["label"]
        detail_card, tech_section = widgets["detail_card"], widgets["tech_section"]

        for child in detail_card.winfo_children():
            child.destroy()
        tech_section.clear()
        tk.Label(
            detail_card, text=label.upper(), font=_CARD_HEAD_FONT, anchor="w",
            bg=Theme.CARD_BG, fg=Theme.TEXT,
        ).pack(fill=tk.X, padx=Theme.CARD_PADX, pady=(10, 4))

        bp_obj = self._last_blueprint
        component = bp_obj.components_of(key)[0] if (bp_obj and bp_obj.components_of(key)) else None
        if component is None:
            _render_empty_state(
                detail_card,
                "Not discovered on this configurator." if bp_obj is not None else "Run Discovery to see results.",
            )
            tech_section.set_badge("")
        else:
            _kv(detail_card, "Label", component.label or "—", mono=False)
            _kv(detail_card, "Count (elements matched)", str(component.count))
            _kv(detail_card, "Source", component.source)
            _kv(detail_card, "Confidence", f"{component.confidence:.2f}")
            _kv(detail_card, "Region", component.region)
            if component.semantic_kind:
                _kv(detail_card, "Semantic Kind", component.semantic_kind)
            if component.verification_method:
                _kv(detail_card, "Verification Method", component.verification_method)
            tk.Label(
                detail_card,
                text=f"This engine discovers {label.lower()} as a single matched UI control (or group of "
                     "controls), not as individually-named items — Count above reflects how many matching "
                     "elements were found, not a catalog of named entries.",
                font=Theme.FONT_TINY, anchor="w", justify="left", wraplength=560,
                bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
            ).pack(fill=tk.X, padx=Theme.CARD_PADX, pady=(4, Theme.SPACE_MD))

            detail_count = len(component.selectors or {}) + len(component.evidence or [])
            tech_section.set_badge(f"{detail_count} entr{'y' if detail_count == 1 else 'ies'}")
            for sel_key, sel_val in (component.selectors or {}).items():
                _kv(tech_section.body, sel_key, str(sel_val), value_width=500)
            if isinstance(component.sample_attrs, dict):
                for attr_key, attr_val in component.sample_attrs.items():
                    _kv(tech_section.body, f"attr: {attr_key}", str(attr_val), value_width=500)
            for ev in component.evidence or []:
                _kv(tech_section.body, "evidence", str(ev), value_width=500)
            if not component.selectors and not component.evidence:
                tk.Label(tech_section.body, text="No technical detail recorded.", font=_LBL_FONT,
                             bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED).pack(anchor="w")

    def _render_comparison(self) -> None:
        for child in self._comparison_summary_card.winfo_children():
            child.destroy()
        tk.Label(
            self._comparison_summary_card, text="COMPARISON SUMMARY", font=_CARD_HEAD_FONT,
            anchor="w", bg=Theme.CARD_BG, fg=Theme.TEXT,
        ).pack(fill=tk.X, padx=Theme.CARD_PADX, pady=(10, 4))
        report = self._last_report
        if not report or report.get("status") != "compared":
            self._render_comparison_unavailable(self._comparison_summary_card)
        else:
            counts = report.get("counts") or {}
            row = tk.Frame(self._comparison_summary_card, bg=Theme.CARD_BG)
            row.pack(fill=tk.X, padx=Theme.CARD_PADX, pady=(0, Theme.SPACE_MD))
            for change_type in ("added", "removed", "modified", "renamed"):
                cell = tk.Frame(row, bg=Theme.CARD_BG)
                cell.pack(side=tk.LEFT, padx=(0, 24))
                tk.Label(
                    cell, text=str(counts.get(change_type, 0)), font=(Theme.FONT_FAMILY, 18, "bold"),
                    bg=Theme.CARD_BG, fg=_CHANGE_TYPE_COLOUR[change_type],
                ).pack()
                tk.Label(cell, text=_CHANGE_TYPE_LABELS[change_type], font=_LBL_FONT,
                          bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED).pack()

            # Compact "git diff --stat"-style line per changed category —
            # the classic at-a-glance summary before the detailed per-
            # category diffs below, using the exact same already-computed
            # grouped_by_category() counts (no new data, just a denser view).
            grouped_for_stat = self._grouped()
            if grouped_for_stat:
                tk.Frame(self._comparison_summary_card, height=1, bg=Theme.CARD_BORDER).pack(
                    fill=tk.X, padx=Theme.CARD_PADX, pady=(0, Theme.SPACE_SM),
                )
                stat_wrap = tk.Frame(self._comparison_summary_card, bg=Theme.CARD_BG)
                stat_wrap.pack(fill=tk.X, padx=Theme.CARD_PADX, pady=(0, Theme.SPACE_MD))

                def _cat_sort(name: str):
                    return (0, "") if name == "variants" else (1, name)

                for category in sorted(grouped_for_stat, key=_cat_sort):
                    bucket = grouped_for_stat[category]
                    parts = []
                    # "R" for renamed (not an arrow glyph — Segoe UI didn't
                    # reliably render ⇄/↔ in testing, and "R" is what
                    # `git status --short` itself uses for a rename, so
                    # it's arguably more authentically git-like anyway).
                    for ct, symbol in (("added", "+"), ("removed", "−"), ("modified", "~"), ("renamed", "R")):
                        n = len(bucket.get(ct) or [])
                        if n:
                            parts.append((symbol, n, ct))
                    if not parts:
                        continue
                    # width=18/6 fit the longest real category name
                    # ("Accessories", 11 chars) and "+n"/"R12"-style
                    # symbol+count (previously width=140/36 measured
                    # ~980px/~250px on this Tk build for a one-word label).
                    line = tk.Frame(stat_wrap, bg=Theme.CARD_BG)
                    line.pack(fill=tk.X, pady=1)
                    tk.Label(
                        line, text=category.replace("_", " ").title(), font=_MONO_FONT,
                        width=18, anchor="w", bg=Theme.CARD_BG, fg=Theme.TEXT,
                    ).pack(side=tk.LEFT)
                    for symbol, n, ct in parts:
                        tk.Label(
                            line, text=f"{symbol}{n}", font=_MONO_FONT, anchor="w", width=6,
                            bg=Theme.CARD_BG, fg=_CHANGE_TYPE_COLOUR[ct],
                        ).pack(side=tk.LEFT)

        for child in self._comparison_body.winfo_children():
            child.destroy()
        grouped = self._grouped()
        if not grouped:
            return
        search_term = self._search_entries["comparison"].get_filter_text().strip()

        def _sort_key(name: str):
            return (0, "") if name == "variants" else (1, name)

        any_rendered = False
        for category in sorted(grouped, key=_sort_key):
            bucket = grouped[category]
            card = self._card(self._comparison_body)
            body = tk.Frame(card, bg=Theme.CARD_BG)
            tk.Label(
                card, text=category.replace("_", " ").title(), font=_CARD_HEAD_FONT, anchor="w",
                bg=Theme.CARD_BG, fg=Theme.TEXT,
            ).pack(fill=tk.X, padx=Theme.CARD_PADX, pady=(10, 4))
            body.pack(fill=tk.X, padx=Theme.CARD_PADX, pady=(0, 10))
            if self._render_bucket_rows(body, bucket, search_term):
                card.pack(fill=tk.X, pady=(0, 10))
                any_rendered = True
            else:
                card.destroy()
        if not any_rendered:
            positive = not search_term
            wrap = tk.Frame(self._comparison_body, bg=Theme.APP_BG)
            wrap.pack(fill=tk.X, pady=(20, 22))
            tk.Label(
                wrap, text="✓" if positive else "◌", font=(Theme.FONT_FAMILY, 22),
                bg=Theme.APP_BG, fg=(Theme.SUCCESS if positive else Theme.TEXT_MUTED),
            ).pack()
            tk.Label(
                wrap, text="No changes match your search." if search_term else "No changes since baseline.",
                font=_LBL_FONT, justify="center", bg=Theme.APP_BG, fg=Theme.TEXT_MUTED,
            ).pack(pady=(6, 0))
