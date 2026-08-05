"""
discovery/webgl/mesh.py — mesh count/summary, sourced from the shared
runtime locator (discovery/webgl/locator.py). See scene.py's module
docstring for why this changed from Phase 2's narrow top-level-window-only
scan, and locator.py's module docstring for the search strategy itself.
"""
from __future__ import annotations

from typing import Any, Callable

from discovery.webgl import locator as _locator
from discovery.webgl.snapshot import MeshSummary


def read(js_exec: Callable[[str], Any]) -> MeshSummary:
    """Best-effort mesh count/summary. Never raises."""
    return _locator.discover(js_exec).meshes


def get_mesh_count(js_exec: Callable[[str], Any]) -> int:
    """Convenience single-field accessor (CLAUDE.md's "Get Mesh")."""
    return read(js_exec).count
