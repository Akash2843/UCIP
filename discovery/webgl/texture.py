"""
discovery/webgl/texture.py — texture count, sourced from the shared
runtime locator (discovery/webgl/locator.py). See scene.py's module
docstring for why this changed from Phase 2's narrow top-level-window-only
scan, and locator.py's module docstring for the search strategy itself.
Prefers a found renderer's own `.info.memory.textures` count; falls back to
a scene-walk over materials' texture-map slots when no renderer instance
was found but a scene was — both paths are handled inside locator.py.
"""
from __future__ import annotations

from typing import Any, Callable

from discovery.webgl import locator as _locator
from discovery.webgl.snapshot import TextureSummary


def read(js_exec: Callable[[str], Any]) -> TextureSummary:
    """Best-effort texture count. Never raises."""
    return _locator.discover(js_exec).textures


def get_texture_count(js_exec: Callable[[str], Any]) -> int:
    """Convenience single-field accessor (CLAUDE.md's "Get Texture")."""
    return read(js_exec).count
