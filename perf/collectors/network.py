"""
perf/collectors/network.py — network-activity slice, aggregated from
Playwright's own page.on("request"/"requestfailed") events accumulated by
perf.engine.PerformanceEngine. Never a page.evaluate() call: Playwright's
native request/response events already see failures and status codes,
richer than the page-side Resource Timing API for this purpose.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Dict, Optional

from perf.collectors import Collector, SnapshotContext


class NetworkCollector(Collector):
    name = "network"

    def collect(self, context: SnapshotContext) -> Optional[Dict[str, Any]]:
        events = context.network_events
        if not events:
            return {"request_count": 0, "failed_count": 0, "by_resource_type": {}}
        failed = sum(1 for e in events if e.get("failed"))
        by_type = Counter(e.get("resource_type", "unknown") for e in events)
        return {
            "request_count": len(events),
            "failed_count": failed,
            "by_resource_type": dict(by_type),
        }
