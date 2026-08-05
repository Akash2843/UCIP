"""
perf/collectors/function_duration.py — wall-clock duration of the measured
function. Pure Python timing; touches no page.evaluate() call at all,
trivially satisfying the "one evaluate() per snapshot" rule with zero.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from perf.collectors import Collector, SnapshotContext


class FunctionDurationCollector(Collector):
    name = "function_duration"

    def collect(self, context: SnapshotContext) -> Optional[Dict[str, Any]]:
        return {"duration_ms": context.elapsed_ms}
