"""
discovery/webgl/camera.py — active camera + camera list, sourced from the
shared runtime locator (discovery/webgl/locator.py). See scene.py's module
docstring for why this changed from Phase 2's narrow top-level-window-only
scan, and locator.py's module docstring for the search strategy itself.
"""
from __future__ import annotations

from typing import Any, Callable

from discovery.webgl import locator as _locator
from discovery.webgl.snapshot import CameraInfo


def read(js_exec: Callable[[str], Any]) -> CameraInfo:
    """Best-effort active camera + camera list. Never raises."""
    return _locator.discover(js_exec).camera


def get_active_camera(js_exec: Callable[[str], Any]) -> CameraInfo:
    """Convenience alias (CLAUDE.md's "Get Active Camera")."""
    return read(js_exec)
