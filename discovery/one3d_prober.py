"""
discovery/one3d_prober.py — runtime-API discovery step (module name
retained for import compatibility; the probing itself is vendor-agnostic
as of Phase 3).

Detection is the universal heuristic scan (discovery/runtime_api/detector):
any window global whose method surface matches generic vehicle-configurator
verb–noun vocabulary qualifies — no alias list, no required method. The
winner's real surface is enumerated into the API Inventory, and the few
read-only seed getters (variant/color/camera lists) are called ONLY when
the inventory proves they exist — by exact name or by a generic
getter-name pattern — never assumed (audit L6).

This module no longer imports the legacy validator: detection knowledge
now lives entirely inside the discovery layer (audit W3 layering fix).
"""
from __future__ import annotations

import json
import re
import time
from typing import Callable, Optional

from discovery import one3d_inventory
from discovery.blueprint import RuntimeApiInfo
from discovery.runtime_api import detector

_CALL_GETTER_JS = (
    "/* __UCIP_API_GETTER__ */ "
    "try { return window[__GLOBAL_NAME__][__METHOD_NAME__](); } "
    "catch (e) { return null; }"
)


def _call_getter(js_exec: Callable[[str], object], global_name: str, method_name: str) -> object:
    script = (_CALL_GETTER_JS
              .replace("__GLOBAL_NAME__", json.dumps(global_name))
              .replace("__METHOD_NAME__", json.dumps(method_name)))
    return js_exec(script)


_HAS_WEBGL_CANVAS_JS = (
    "/* __UCIP_API_CANVAS_HINT__ */ "
    "try {"
    "  var cs = document.querySelectorAll('canvas');"
    "  for (var i = 0; i < cs.length; i++) {"
    "    try {"
    "      if (cs[i].getContext('webgl2') || cs[i].getContext('webgl')"
    "          || cs[i].getContext('experimental-webgl')) return true;"
    "    } catch (e) {}"
    "  }"
    "  return false;"
    "} catch (e) { return false; }"
)

# High Priority #5 (2026-08): a <canvas> element alone is not evidence of a
# WebGL/3D engine -- a 2D chart, signature pad, or any other ordinary
# canvas use would trigger the SAME retry below with zero chance of ever
# finding a runtime API. Gated on an actual WebGL context per canvas
# instead (the identical getContext('webgl2')||getContext('webgl')||
# getContext('experimental-webgl') technique already established in
# discovery/framework_detector.py and discovery/webgl/detector.py, and
# already run unconditionally on every page earlier in the SAME discovery
# pipeline via framework_detector.detect() -- so this introduces no new
# getContext exposure, only reuses a check the page has already been
# subjected to). Confirmed live: two other detectors already report
# webgl_canvases=0 on a synthetic 2D-canvas-only page while the OLD
# any-canvas gate below still burned its full retry budget there.
#
# A canvas that looks visually stable (SmartWait.for_canvas_stable's own
# pixel-diff signal, already satisfied before this phase runs) is not proof
# the engine's JS API has finished attaching — confirmed live: a real
# runtime API populated its full method surface roughly 10-12s AFTER the
# canvas first appeared, well past the earlier visual-stability wait. A
# single detect()-and-give-up call was a false "no runtime API" on exactly
# that kind of slow-streaming page. Retrying costs nothing on the (far more
# common) DOM-only or non-WebGL-canvas site: no WebGL canvas means no
# retry, same instant behavior as before.
#
# 15.0 was calibrated against that headed-mode observation only. A live
# headless run against the same URL (2026-07-16) showed the whole load
# timeline running ~5x slower under headless's software-rendered WebGL
# path (--use-gl=angle --use-angle=swiftshader in runner/browser_manager.py)
# than headed Chrome -- 139s vs 27s to reach "configurator ready" -- and
# the engine's window global still hadn't attached after the full 15s
# retry allowance, though detection had been instant (zero retries) in the
# headed capture of the exact same site. Widened to keep pace with that
# slower path; still zero cost on a DOM-only site (no canvas, no retry).
_RETRY_BUDGET_S = 45.0
_RETRY_INTERVAL_S = 1.5


def _retry_if_canvas_present(js_exec: Callable[[str], object]) -> list:
    """A bounded second look, only when a canvas with an actual WebGL
    context exists — the cheap signal that a 3D engine may still be
    streaming in. Never raises; a check failure is treated as "no WebGL
    canvas" (no retry), never as a reason to retry blindly."""
    try:
        has_webgl_canvas = bool(js_exec(_HAS_WEBGL_CANVAS_JS))
    except Exception:
        has_webgl_canvas = False
    if not has_webgl_canvas:
        return []

    deadline = time.monotonic() + _RETRY_BUDGET_S
    candidates: list = []
    while not candidates and time.monotonic() < deadline:
        time.sleep(_RETRY_INTERVAL_S)
        candidates = detector.detect(js_exec)
    return candidates


def _find_getter(inventory, exact: str, pattern: str) -> Optional[str]:
    """Inventory-gated getter lookup: the exact conventional name first,
    else the first method matching a generic pattern. None = don't call."""
    if inventory is None:
        return None
    if inventory.has(exact) and exact in inventory.methods:
        return exact
    rx = re.compile(pattern, re.I)
    for m in sorted(inventory.methods):
        if rx.search(m):
            return m
    return None


def probe(js_exec: Callable[[str], object]) -> RuntimeApiInfo:
    """Detect and lightly query a runtime configurator API, if one exists."""
    info = RuntimeApiInfo()

    candidates = detector.detect(js_exec)
    if not candidates:
        candidates = _retry_if_canvas_present(js_exec)
    if not candidates:
        return info

    best = candidates[0]
    info.present = True
    info.global_name = best.name
    info.alias = best.name
    info.detection = "heuristic_scan"
    info.score = best.score

    # Transitional shim for pre-Phase-3 consumers addressing the literal.
    detector.ensure_legacy_alias(js_exec, best.name)

    info.inventory = one3d_inventory.enumerate_api(js_exec, global_name=best.name)

    variant_getter = _find_getter(info.inventory, "getVariantList",
                                  r"^get.*variant.*(list|s$)")
    if variant_getter:
        try:
            vlist = _call_getter(js_exec, best.name, variant_getter)
            if isinstance(vlist, list):
                info.variant_list = [
                    v if isinstance(v, str) else (v.get("name") or v.get("id") or str(v))
                    for v in vlist
                ]
        except Exception:
            pass

    color_getter = _find_getter(info.inventory, "getColorList",
                                r"^get.*colou?r.*(list|s$)")
    if color_getter:
        try:
            clist = _call_getter(js_exec, best.name, color_getter)
            if isinstance(clist, list):
                info.color_list = clist
        except Exception:
            pass

    camera_getter = _find_getter(info.inventory, "getCameraList",
                                 r"^get.*(camera|view).*(list|s$)")
    if camera_getter:
        try:
            cams = _call_getter(js_exec, best.name, camera_getter)
            if isinstance(cams, (dict, list)):
                info.camera_count = len(cams)
        except Exception:
            pass

    return info
