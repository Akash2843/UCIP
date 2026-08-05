"""
perf/collectors/renderer.py — Three.js renderer/scene-stats slice
(triangles, draw calls, textures, geometries) of the single batched
browser snapshot. Never calls evaluate() itself. None when no known
renderer handle (window.ONE3D.renderer / window.__renderer) exposing
.info is found — a best-effort, gracefully-degrading read, never a guess.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from perf.collectors import Collector, SnapshotContext


class RendererCollector(Collector):
    name = "renderer"

    def collect(self, context: SnapshotContext) -> Optional[Dict[str, Any]]:
        if context.browser_snapshot is None:
            return None
        return context.browser_snapshot.get("renderer")
