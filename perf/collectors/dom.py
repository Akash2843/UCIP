"""
perf/collectors/dom.py — DOM size slice of the single batched browser
snapshot. Never calls evaluate() itself.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from perf.collectors import Collector, SnapshotContext


class DomCollector(Collector):
    name = "dom"

    def collect(self, context: SnapshotContext) -> Optional[Dict[str, Any]]:
        if context.browser_snapshot is None:
            return None
        return context.browser_snapshot.get("dom")
