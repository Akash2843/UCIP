"""
diagnostics/capture/performance_capture.py — generic Performance API
readout: high-resolution clock, navigation timing, and (Chrome-only,
optional) JS heap memory. No manufacturer or selector assumptions.
"""
from __future__ import annotations

from typing import Any, Dict
from pathlib import Path

_SCRIPT = """
() => {
const out = { now: performance.now() };
try {
    const nav = performance.getEntriesByType('navigation')[0];
    if (nav) {
        out.navigation = {
            domContentLoaded: nav.domContentLoadedEventEnd,
            loadEvent: nav.loadEventEnd,
            responseEnd: nav.responseEnd
        };
    }
} catch (e) {}
try {
    if (performance.memory) {
        out.memory = {
            usedJSHeapSize: performance.memory.usedJSHeapSize,
            totalJSHeapSize: performance.memory.totalJSHeapSize,
            jsHeapSizeLimit: performance.memory.jsHeapSizeLimit
        };
    }
} catch (e) {}
return out;
}
"""


def capture(driver: Any, out_dir: Path, event: Any) -> Dict[str, Any]:
    result = driver.evaluate(_SCRIPT)
    return result if result is not None else {}
