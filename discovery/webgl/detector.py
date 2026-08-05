"""
discovery/webgl/detector.py — WebGL surface + engine detection.

Read-only: reuses the exact "try each context type, guarded, never force a
context into existence beyond what document.querySelectorAll/getContext
already do" discipline discovery/framework_detector.py already established.
Engine detection is a plain typeof check against the two named 3D-web-engine
globals worth checking first (see docs/WEBGL_FUTURE_ROADMAP.md §2 for why
just these two); anything else with a live WebGL context is reported as
"generic_webgl" rather than guessed at — never invents a third-party engine
name it did not actually observe.
"""
from __future__ import annotations

from typing import Any, Callable

from discovery.webgl.snapshot import WebGLDetectionResult

_DETECT_JS = r"""
const out = {
    canvas_count: 0, webgl_canvas_count: 0, context_type: null,
    engine: "unknown", engine_confidence: 0.0,
};
try { out.canvas_count = document.querySelectorAll('canvas').length; } catch (e) {}
try {
    const canvases = [...document.querySelectorAll('canvas')];
    let foundType = null;
    out.webgl_canvas_count = canvases.filter(c => {
        try {
            if (c.getContext('webgl2')) { foundType = foundType || 'webgl2'; return true; }
            if (c.getContext('webgl') || c.getContext('experimental-webgl')) {
                foundType = foundType || 'webgl'; return true;
            }
            return false;
        } catch (e) { return false; }
    }).length;
    out.context_type = foundType;
} catch (e) {}
try {
    if (out.webgl_canvas_count > 0) {
        if (typeof window.THREE !== 'undefined') {
            out.engine = 'threejs';
            out.engine_confidence = window.THREE.REVISION ? 0.9 : 0.6;
        } else if (typeof window.BABYLON !== 'undefined') {
            out.engine = 'babylonjs';
            out.engine_confidence = 0.9;
        } else {
            out.engine = 'generic_webgl';
            out.engine_confidence = 0.3;
        }
    }
} catch (e) {}
return out;
"""


def detect(js_exec: Callable[[str], Any]) -> WebGLDetectionResult:
    """Best-effort WebGL presence + engine fingerprint. Never raises — an
    unreadable/failed probe just means 'unknown', not an error."""
    try:
        raw = js_exec(_DETECT_JS)
    except Exception:
        raw = None
    if not isinstance(raw, dict):
        return WebGLDetectionResult()
    webgl_canvases = int(raw.get("webgl_canvas_count") or 0)
    return WebGLDetectionResult(
        present=webgl_canvases > 0,
        canvas_count=int(raw.get("canvas_count") or 0),
        webgl_canvas_count=webgl_canvases,
        context_type=raw.get("context_type"),
        engine=str(raw.get("engine") or "unknown"),
        engine_confidence=float(raw.get("engine_confidence") or 0.0),
    )
