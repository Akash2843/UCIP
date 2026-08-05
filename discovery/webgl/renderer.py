"""
discovery/webgl/renderer.py — passive renderer identity + capabilities.

This is the one module in the package that works identically regardless of
3D engine (or the total absence of one) — it only ever talks to the
browser-standard WebGLRenderingContext, which every WebGL canvas has by
definition. See docs/WEBGL_RUNTIME_DESIGN.md §2 ("passive raw-GL
introspection") for why this is the layer's universal, OEM-independent
floor.

## Renderer.info bonus counters now come from the shared locator

Phase 2 had this module run its own narrow, top-level-window-only scan for
a reachable Three.js `WebGLRenderer` instance to read its `.info` object
(draw calls, triangles, geometries, textures, programs). Live validation
found that scan too narrow (see docs/WEBGL_RUNTIME_DESIGN.md's "Improved
Three.js Runtime Discovery" addendum) — it never found a renderer instance
on the real target site. That search has moved to and been broadened inside
discovery/webgl/locator.py (deep window-property graph + DOM/React-Fiber-
anchored search, shared with scene/camera/mesh/material/texture/animation
discovery). This module now gets those bonus fields from a `LocatorResult`
— either one already computed by the caller (`WebGLInspector.capture()`
computes it once and passes it in, avoiding a second full search), or, when
called standalone, by running the locator itself.

## Why vendor/renderer strings are split into a separate, opt-in call

Phase 2.5 (see docs/WEBGL_TIMEOUT_ANALYSIS.md) proved, with live evidence,
that `gl.getParameter(dbg.UNMASKED_VENDOR_WEBGL)` /
`UNMASKED_RENDERER_WEBGL` (read via the `WEBGL_debug_renderer_info`
extension) can take 14-35+ real seconds under headless Chrome's
SwiftShader software-rendering path on a complex, continuously-rendering
production scene (confirmed on the real e-vitara site, 20/20 repeated
captures) — and, critically, a follow-up check proved this delay is **not
preemptible**: configuring a much shorter client-side script timeout
(0.3s, 1.0s) did not return control any sooner (observed wall time stayed
27-35s regardless) — the browser tab is genuinely blocked processing the
call for its own real duration; Selenium's script timeout only changes when
Python is told the call failed, not how long the browser actually spends on
it. A short timeout therefore cannot bound this cost; the only real fix is
to never issue this specific call unless a caller has explicitly asked for
it and is prepared to wait.

Every other field below was proven fast (single-digit-to-low-double-digit
milliseconds) in every tested condition, including the exact production
headless+SwiftShader configuration — so only the two vendor/renderer
fields are gated; nothing else about this module's default behavior
changed.
"""
from __future__ import annotations

from typing import Any, Callable, Optional

from discovery.webgl import locator as _locator
from discovery.webgl.snapshot import RendererInfo

_RENDERER_FAST_JS = r"""
const out = {
    available: false, context_type: null,
    antialias: false, alpha: false, preserve_drawing_buffer: false,
    max_texture_size: 0, max_vertex_attribs: 0,
    drawing_buffer_width: 0, drawing_buffer_height: 0, extensions: [],
};
try {
    const canvases = [...document.querySelectorAll('canvas')];
    for (const canvas of canvases) {
        let gl = null, ctxType = null;
        try {
            gl = canvas.getContext('webgl2');
            if (gl) ctxType = 'webgl2';
            else { gl = canvas.getContext('webgl') || canvas.getContext('experimental-webgl'); ctxType = gl ? 'webgl' : null; }
        } catch (e) { continue; }
        if (!gl) continue;
        out.available = true;
        out.context_type = ctxType;
        try {
            const attrs = gl.getContextAttributes() || {};
            out.antialias = !!attrs.antialias;
            out.alpha = !!attrs.alpha;
            out.preserve_drawing_buffer = !!attrs.preserveDrawingBuffer;
        } catch (e) {}
        try { out.max_texture_size = gl.getParameter(gl.MAX_TEXTURE_SIZE) || 0; } catch (e) {}
        try { out.max_vertex_attribs = gl.getParameter(gl.MAX_VERTEX_ATTRIBS) || 0; } catch (e) {}
        out.drawing_buffer_width = gl.drawingBufferWidth || 0;
        out.drawing_buffer_height = gl.drawingBufferHeight || 0;
        try { out.extensions = gl.getSupportedExtensions() || []; } catch (e) {}
        break;  // first live WebGL context is enough for renderer-level info
    }
} catch (e) {}
return out;
"""

# Isolated on purpose (see module docstring). NEVER call this in the same
# script as anything else, and never call it by default — only when a
# caller passes include_debug_info=True to read(), knowingly accepting a
# cost that can reach tens of real seconds under headless+SwiftShader on a
# complex scene, with no way to bound it via a shorter timeout.
_RENDERER_DEBUG_INFO_JS = r"""
const out = {vendor: "", renderer_string: ""};
try {
    const canvas = document.querySelector('canvas');
    if (!canvas) return out;
    const gl = canvas.getContext('webgl2') || canvas.getContext('webgl') || canvas.getContext('experimental-webgl');
    if (!gl) return out;
    const dbg = gl.getExtension('WEBGL_debug_renderer_info');
    if (dbg) {
        out.vendor = gl.getParameter(dbg.UNMASKED_VENDOR_WEBGL) || "";
        out.renderer_string = gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) || "";
    }
} catch (e) {}
return out;
"""


def read(
    js_exec: Callable[[str], Any],
    include_debug_info: bool = False,
    _locator_result: Optional[_locator.LocatorResult] = None,
) -> RendererInfo:
    """Best-effort renderer capabilities + (if reachable) engine-maintained
    draw-call/triangle/geometry/texture/program counters. Never raises.

    include_debug_info: when True, additionally attempts the GPU
    vendor/renderer identification strings (WEBGL_debug_renderer_info).
    Off by default — see module docstring for why this specific pair of
    fields is opt-in rather than always read. Callers that do opt in should
    expect this call alone to occasionally take many real seconds under
    headless+SwiftShader on a complex scene; that cost cannot be shortened
    by a smaller timeout (confirmed non-preemptible), only avoided by not
    calling it.

    _locator_result: internal optimization — WebGLInspector.capture() runs
    the shared locator once and passes its result in here, so this call
    doesn't repeat that search. Standalone callers should leave this None;
    a fresh locator search runs automatically."""
    try:
        raw = js_exec(_RENDERER_FAST_JS)
    except Exception:
        raw = None
    if not isinstance(raw, dict):
        return RendererInfo()

    vendor, renderer_string = "", ""
    if include_debug_info:
        try:
            dbg_raw = js_exec(_RENDERER_DEBUG_INFO_JS)
        except Exception:
            dbg_raw = None
        if isinstance(dbg_raw, dict):
            vendor = str(dbg_raw.get("vendor") or "")
            renderer_string = str(dbg_raw.get("renderer_string") or "")

    loc = _locator_result if _locator_result is not None else _locator.discover(js_exec)

    return RendererInfo(
        available=bool(raw.get("available")),
        context_type=raw.get("context_type"),
        vendor=vendor,
        renderer_string=renderer_string,
        antialias=bool(raw.get("antialias")),
        alpha=bool(raw.get("alpha")),
        preserve_drawing_buffer=bool(raw.get("preserve_drawing_buffer")),
        max_texture_size=int(raw.get("max_texture_size") or 0),
        max_vertex_attribs=int(raw.get("max_vertex_attribs") or 0),
        drawing_buffer_width=int(raw.get("drawing_buffer_width") or 0),
        drawing_buffer_height=int(raw.get("drawing_buffer_height") or 0),
        extensions=list(raw.get("extensions") or []),
        draw_calls=loc.renderer_draw_calls,
        triangles=loc.renderer_triangles,
        geometries=loc.renderer_geometries,
        textures_used=loc.renderer_textures_used,
        programs=loc.renderer_programs,
        stats_source=loc.renderer_stats_source,
    )


def get_draw_calls(js_exec: Callable[[str], Any]) -> Any:
    """Convenience single-field accessor (CLAUDE.md's "Get Draw Calls").
    Returns None when unavailable — never a fabricated 0."""
    return read(js_exec).draw_calls
