"""
perf/collectors/memory.py — JS heap (performance.memory) slice of the
single batched browser snapshot. Never calls evaluate() itself; None when
the (Chrome-only, non-standard) API is unavailable.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from perf.collectors import Collector, SnapshotContext


class MemoryCollector(Collector):
    name = "memory"

    def collect(self, context: SnapshotContext) -> Optional[Dict[str, Any]]:
        if context.browser_snapshot is None:
            return None
        return context.browser_snapshot.get("memory")
