"""
perf/collectors/device.py — device/GPU identity slice (hardware
concurrency, device memory, user agent, WEBGL_debug_renderer_info GPU
vendor/renderer) of the single batched browser snapshot. Never calls
evaluate() itself. Static identity only — no browser API exposes live
CPU/GPU utilization.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from perf.collectors import Collector, SnapshotContext


class DeviceInfoCollector(Collector):
    name = "device_info"

    def collect(self, context: SnapshotContext) -> Optional[Dict[str, Any]]:
        if context.browser_snapshot is None:
            return None
        return context.browser_snapshot.get("device")
