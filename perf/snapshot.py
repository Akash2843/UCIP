"""
perf/snapshot.py — the single batched page.evaluate() call backing the
FPS/Frame Time, Memory/Heap, DOM, Runtime, Renderer/Scene, and Device
Information collectors (UCIP Performance Monitor V1).

Hard architecture rule: never allow multiple page.evaluate() calls per
snapshot. This module is the ONLY call site that touches driver.evaluate()
for browser telemetry — every DOM-based collector receives its slice
pre-fetched via SnapshotContext.browser_snapshot instead of touching the
driver itself (see perf/collectors/__init__.py).

A tiny idempotent requestAnimationFrame frame-counter hook is installed
once per page (guarded by a window flag) and folded into this SAME
evaluate() call rather than a separate one, so repeated snapshots can
derive FPS since the previous read without a second round-trip. This is
the same technique every browser FPS meter (including Chrome DevTools'
own and the stats.js library) uses — there is no page-visible signal for
frame rate that does not involve counting rendered frames somewhere. The
counter increments on frames the application is already rendering; it does
not request, drive, or alter what appears on screen. This is a deliberate,
documented, minimal-overhead exception to "collectors are pure reads" —
tracked as the one accepted trade-off in the performance-overhead
analysis, not an oversight.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from playwright.sync_api import Error as PlaywrightError, Page

_SNAPSHOT_JS = """
() => {
    if (!window.__ucipPerfHook) {
        window.__ucipPerfHook = {
            frames: 0, startedAt: performance.now(),
            lastRead: performance.now(), lastFrames: 0,
        };
        const loop = () => {
            window.__ucipPerfHook.frames += 1;
            requestAnimationFrame(loop);
        };
        requestAnimationFrame(loop);
    }
    const hook = window.__ucipPerfHook;
    const now = performance.now();
    const framesSinceLast = hook.frames - hook.lastFrames;
    const secondsSinceLast = (now - hook.lastRead) / 1000;
    const fps = secondsSinceLast > 0 ? framesSinceLast / secondsSinceLast : null;
    hook.lastRead = now;
    hook.lastFrames = hook.frames;

    const out = {};

    out.fps = {
        fps: fps,
        frames_total: hook.frames,
        elapsed_ms: now - hook.startedAt,
    };

    out.memory = (performance.memory) ? {
        used_js_heap_size: performance.memory.usedJSHeapSize,
        total_js_heap_size: performance.memory.totalJSHeapSize,
        js_heap_size_limit: performance.memory.jsHeapSizeLimit,
    } : null;

    out.dom = {
        node_count: document.getElementsByTagName('*').length,
    };

    out.runtime = {
        url: location.href,
        ready_state: document.readyState,
        visibility_state: document.visibilityState,
    };

    let renderer = null;
    try {
        const r = (window.ONE3D && window.ONE3D.renderer) ? window.ONE3D.renderer
                 : (window.__renderer || null);
        if (r && r.info) {
            renderer = {
                triangles: r.info.render ? r.info.render.triangles : null,
                calls: r.info.render ? r.info.render.calls : null,
                textures: r.info.memory ? r.info.memory.textures : null,
                geometries: r.info.memory ? r.info.memory.geometries : null,
            };
        }
    } catch (e) { renderer = null; }
    out.renderer = renderer;

    let gpu = null;
    try {
        const canvas = document.createElement('canvas');
        const gl = canvas.getContext('webgl') || canvas.getContext('experimental-webgl');
        if (gl) {
            const dbg = gl.getExtension('WEBGL_debug_renderer_info');
            if (dbg) {
                gpu = {
                    vendor: gl.getParameter(dbg.UNMASKED_VENDOR_WEBGL),
                    renderer: gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL),
                };
            }
        }
    } catch (e) { gpu = null; }

    out.device = {
        hardware_concurrency: navigator.hardwareConcurrency || null,
        device_memory: navigator.deviceMemory || null,
        user_agent: navigator.userAgent,
        device_pixel_ratio: window.devicePixelRatio || null,
        max_touch_points: navigator.maxTouchPoints || null,
        connection_type: (navigator.connection || {}).effectiveType || null,
        connection_downlink: (navigator.connection || {}).downlink || null,
        gpu: gpu,
    };

    return out;
}
"""


def read_browser_snapshot(driver: Page) -> Optional[Dict[str, Any]]:
    """The single page.evaluate() call for one snapshot point. Returns None
    (never raises) when evaluate() itself fails — a missing signal is
    reported as None throughout the downstream collectors, never guessed."""
    try:
        result = driver.evaluate(_SNAPSHOT_JS)
    except PlaywrightError:
        return None
    return result if isinstance(result, dict) else None
