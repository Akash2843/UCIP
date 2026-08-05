"""
diagnostics/capture/network_capture.py — resource-timing snapshot via the
Performance API. Same `performance.getEntriesByType('resource')` script
family already used by utils/waits.py's SmartWait.for_network_idle;
reused here as a point-in-time read rather than a polling loop.
"""
from __future__ import annotations

from typing import Any, Dict
from pathlib import Path

_SCRIPT = """
() => {
const entries = performance.getEntriesByType('resource');
const recent = entries.slice(-100).map(e => ({
    name: e.name,
    initiatorType: e.initiatorType,
    startTime: e.startTime,
    duration: e.duration,
    transferSize: e.transferSize || 0,
    responseStatus: e.responseStatus || null
}));
return { total_count: entries.length, recent: recent };
}
"""


def capture(driver: Any, out_dir: Path, event: Any) -> Dict[str, Any]:
    result = driver.evaluate(_SCRIPT)
    return result if result is not None else {"total_count": 0, "recent": []}
