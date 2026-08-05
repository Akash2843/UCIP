"""
discovery/webgl/runtime.py — aggregate runtime statistics.

Three independent, bounded reads, none of which leave anything behind on
the page:

  * FPS — a single bounded requestAnimationFrame sample (8 frames). This is
    NOT installed instrumentation: nothing is registered that outlives the
    call. It has to be an async script (see bridge.py::call_async) because
    JS is single-threaded — a synchronous execute_script() call blocks the
    browser's own render/rAF loop for its whole duration, so rAF callbacks
    physically cannot fire until a synchronous script returns. An async
    script hands control back to the browser between the call and the
    callback, which is the only way to observe consecutive real frames.
  * Memory — `performance.memory` (Chrome/V8-specific, JS heap only — the
    browser does not expose actual GPU/texture memory to JS at all, ever,
    for any engine; this is reported honestly as JS heap usage, not GPU
    memory, to avoid the reader assuming it is more than it is).
  * Context-lost — `gl.isContextLost()`, a standard, always-available,
    read-only WebGL method requiring no event listener.
"""
from __future__ import annotations

from typing import Any, Callable, Optional

from discovery.webgl.snapshot import RuntimeStatistics

_SYNC_JS = r"""
const out = { js_heap_used_bytes: null, js_heap_total_bytes: null, context_lost: null };
try {
    if (typeof performance !== 'undefined' && performance.memory) {
        out.js_heap_used_bytes = performance.memory.usedJSHeapSize || null;
        out.js_heap_total_bytes = performance.memory.totalJSHeapSize || null;
    }
} catch (e) {}
try {
    const canvas = document.querySelector('canvas');
    if (canvas) {
        const gl = canvas.getContext('webgl2') || canvas.getContext('webgl') || canvas.getContext('experimental-webgl');
        if (gl) out.context_lost = !!gl.isContextLost();
    }
} catch (e) {}
return out;
"""

_ASYNC_FPS_JS = r"""
const callback = arguments[arguments.length - 1];
try {
    const canvas = document.querySelector('canvas');
    if (!canvas) { callback({ fps_estimate: null, frames_sampled: 0 }); return; }
    let gl = null;
    try { gl = canvas.getContext('webgl2') || canvas.getContext('webgl') || canvas.getContext('experimental-webgl'); } catch (e) {}
    if (!gl) { callback({ fps_estimate: null, frames_sampled: 0 }); return; }

    const SAMPLE_FRAMES = 8;
    let count = 0, start = null;
    function tick(t) {
        if (start === null) start = t;
        count++;
        if (count < SAMPLE_FRAMES) {
            requestAnimationFrame(tick);
        } else {
            const elapsedMs = t - start;
            const fps = elapsedMs > 0 ? ((count - 1) * 1000.0 / elapsedMs) : null;
            callback({ fps_estimate: fps, frames_sampled: count });
        }
    }
    requestAnimationFrame(tick);
} catch (e) {
    callback({ fps_estimate: null, frames_sampled: 0 });
}
"""


def read(
    js_exec: Callable[[str], Any],
    js_exec_async: Optional[Callable[[str], Any]] = None,
) -> RuntimeStatistics:
    """Best-effort runtime statistics. `js_exec_async` is optional — when
    omitted, fps_estimate stays None/unavailable rather than attempting a
    synchronous rAF sample (which cannot work — see module docstring).
    Never raises."""
    try:
        raw = js_exec(_SYNC_JS)
    except Exception:
        raw = None
    if not isinstance(raw, dict):
        raw = {}

    stats = RuntimeStatistics(
        js_heap_used_bytes=raw.get("js_heap_used_bytes"),
        js_heap_total_bytes=raw.get("js_heap_total_bytes"),
        memory_source=(
            "performance.memory (JS heap, not GPU)"
            if raw.get("js_heap_used_bytes") is not None else "unavailable"
        ),
        context_lost=raw.get("context_lost"),
    )

    if js_exec_async is not None:
        try:
            fps_raw = js_exec_async(_ASYNC_FPS_JS)
        except Exception:
            fps_raw = None
        if isinstance(fps_raw, dict):
            stats.fps_estimate = fps_raw.get("fps_estimate")
            stats.frames_sampled = int(fps_raw.get("frames_sampled") or 0)
            stats.fps_source = "raf_sample" if stats.fps_estimate is not None else "unavailable"

    return stats


def get_runtime_stats(
    js_exec: Callable[[str], Any],
    js_exec_async: Optional[Callable[[str], Any]] = None,
) -> RuntimeStatistics:
    """Convenience alias (CLAUDE.md's "Get Runtime Stats"), same as read()."""
    return read(js_exec, js_exec_async)
