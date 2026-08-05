"""
perf/collectors/fps_frame.py — FPS / frame-time slice of the single batched
browser snapshot (perf.snapshot.read_browser_snapshot). Never calls
evaluate() itself.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from perf.collectors import Collector, SnapshotContext


class FpsFrameCollector(Collector):
    name = "fps_frame"

    def collect(self, context: SnapshotContext) -> Optional[Dict[str, Any]]:
        if context.browser_snapshot is None:
            return None
        return context.browser_snapshot.get("fps")
