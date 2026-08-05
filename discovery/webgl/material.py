"""
discovery/webgl/material.py — material count/summary, sourced from the
shared runtime locator (discovery/webgl/locator.py). See scene.py's module
docstring for why this changed from Phase 2's narrow top-level-window-only
scan, and locator.py's module docstring for the search strategy itself.
"""
from __future__ import annotations

from typing import Any, Callable

from discovery.webgl import locator as _locator
from discovery.webgl.snapshot import MaterialSummary


def read(js_exec: Callable[[str], Any]) -> MaterialSummary:
    """Best-effort material count/summary. Never raises."""
    return _locator.discover(js_exec).materials


def get_material_count(js_exec: Callable[[str], Any]) -> int:
    """Convenience single-field accessor (CLAUDE.md's "Get Material")."""
    return read(js_exec).count
