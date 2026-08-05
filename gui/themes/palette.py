"""
UCIP GUI
gui/themes/palette.py -- single source of truth for color, font, and spacing
constants used across every gui/ file. Pure data (hex strings, font tuples,
int pixel constants) -- no tkinter import, no widget construction, so this
module can be imported from anywhere in gui/ with zero circular-import risk.

Do not hand-roll a local _HEAD_FONT/_LBL_FONT or a raw "#9ca3af" literal in
any gui/ file -- import Theme from here instead.
"""
from __future__ import annotations


class Theme:
    """Namespace class -- never instantiated. All attributes class-level."""

    # -- Surfaces ------------------------------------------------------------
    APP_BG      = "#F1F2F4"   # window/page background
    CARD_BG     = "#FFFFFF"   # card/panel fill
    CARD_BORDER = "#C7CBD1"   # replaces every raw "#9ca3af" literal

    # -- Text ------------------------------------------------------------------
    TEXT           = "#1F2430"   # primary text
    TEXT_MUTED     = "#5B6270"   # secondary/help text
    TEXT_ON_ACCENT = "#FFFFFF"   # text on filled accent buttons

    # -- Accent / brand --------------------------------------------------------
    ACCENT       = "#2F6FED"
    ACCENT_HOVER = "#2558C4"   # ~15% darker, for activebackground on primary buttons
    ACCENT_TINT  = "#E8EFFD"   # very light accent wash, for selected-nav-row background

    # -- Status (unchanged values -- already approved, just centralized) ------
    SUCCESS  = "#22c55e"
    WARNING  = "#f59e0b"
    DANGER   = "#ef4444"
    CRITICAL = "#ff2d55"   # from console_panel._LOG_COLOURS
    INFO_DIM = "#d4d4d4"   # console INFO level
    DEBUG_DIM = "#64748b"  # console DEBUG level
    TIMING   = "#67e8f9"
    LOG_SECTION_ACCENT = "#e94560"

    # -- Secondary / utility button surface ------------------------------------
    BTN_SECONDARY_BG       = "#E8E9EC"   # slightly darker than CARD_BG, tk button-face-like
    BTN_SECONDARY_BG_HOVER = "#DADCE1"
    BTN_SECONDARY_BORDER   = "#B7BBC2"
    BTN_DISABLED_BG        = "#F1F2F4"   # matches APP_BG -- visibly "sunk"/inactive
    BTN_DISABLED_TEXT      = "#9AA0AC"

    # -- Fonts (tuples: tkinter's native font spec, no Font object needed) -----
    FONT_FAMILY = "Segoe UI"
    FONT_MONO   = "Consolas"

    FONT_HEAD      = (FONT_FAMILY, 18, "bold")    # page H1 -- resolves 18/19pt split to 18
    FONT_SUBHEAD   = (FONT_FAMILY, 11, "bold")    # card headers / section titles
    FONT_BODY      = (FONT_FAMILY, 10, "normal")  # standard body/label text
    FONT_SMALL     = (FONT_FAMILY, 9, "normal")   # dense/table rows, helper text
    FONT_TINY      = (FONT_FAMILY, 8, "normal")   # micro chrome (console header buttons)
    FONT_BTN       = (FONT_FAMILY, 10, "bold")    # button label default
    FONT_BIG_STAT  = (FONT_FAMILY, 26, "bold")    # dashboard big numbers
    FONT_MONO_BODY = (FONT_MONO, 10, "normal")    # console text

    # -- Spacing scale (ints, packed as px via padx=/pady=) ---------------------
    SPACE_XS = 4
    SPACE_SM = 8
    SPACE_MD = 12
    SPACE_LG = 16
    SPACE_XL = 24

    # Card-interior horizontal padding — the left/right inset used for every
    # card's header/body content (title labels, rows, button rows). One
    # named constant so every page's cards line up identically instead of
    # each page picking its own close-but-not-equal number (18 vs 14, etc.).
    CARD_PADX = SPACE_LG + 2
