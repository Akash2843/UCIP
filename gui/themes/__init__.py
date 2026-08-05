"""
UCIP GUI
gui/themes/__init__.py -- re-exports Theme so `from gui.themes import Theme`
works alongside the fully-qualified `from gui.themes.palette import Theme`.
"""
from gui.themes.palette import Theme

__all__ = ["Theme"]
