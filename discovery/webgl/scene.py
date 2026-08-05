"""
discovery/webgl/scene.py — scene-graph shape, sourced from the shared
runtime locator (discovery/webgl/locator.py).

Post-Phase-2.5 update: this module used to run its own narrow, top-level-
window-only duck-typed scan. That was proven, by live validation against
e-vitara, to find `window.THREE` (the library namespace) but never a live
`Scene` instance. It now delegates to `locator.discover()`, which searches
much more broadly (deep window-property graph + DOM/React-Fiber-anchored
search — see locator.py's module docstring) and, when successful, extracts
every facet (scene/camera/meshes/materials/textures/animations) from the
found scene graph in a single pass. This function's own signature and
return type are unchanged from Phase 2 — only what powers it changed.

Calling this function standalone (as opposed to via WebGLInspector.
capture(), which calls the locator once and reuses the result for every
facet) re-runs the full locator search each time — a deliberate, documented
trade-off; see locator.py's module docstring.
"""
from __future__ import annotations

from typing import Any, Callable

from discovery.webgl import locator as _locator
from discovery.webgl.snapshot import SceneInfo


def read(js_exec: Callable[[str], Any]) -> SceneInfo:
    """Best-effort scene-graph shape. Never raises; degrades to
    available=False when no engine Scene instance is reachable."""
    return _locator.discover(js_exec).scene
