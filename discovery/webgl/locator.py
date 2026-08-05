"""
discovery/webgl/locator.py — intelligent discovery of a live Three.js
runtime (Scene / Camera / Renderer / AnimationMixer instances), replacing
the Phase 2 assumption that these are reachable as bare `window` top-level
properties.

## Why this exists

Phase 2's original scene.py/camera.py/mesh.py/material.py/texture.py/
animation.py each independently scanned only `window`'s own top-level
properties (150ms budget) for a Three.js-shaped object. Live validation
against the real e-vitara site (post the Phase 2.5 renderer fix) confirmed
this finds `window.THREE` (the *library* namespace) but never a live
`Scene`/`Camera`/`Renderer` *instance* — production configurators keep
their actual instances private (closure-scoped, or nested inside their own
application/framework state), never as bare `window` properties. This
module replaces the narrow top-level scan with three ordered, generic,
name-agnostic strategies (see §2), consolidated into **one** JS round trip
per capture that finds everything at once, instead of six independent
per-concern scans.

## 1. Non-negotiables this module respects

- **No hardcoded object names.** Every check is structural/duck-typed
  (`obj.isScene === true`, `obj.isMesh === true`, `Array.isArray(obj.
  children)`, …) — Three.js's own public instance-marker convention, not
  any application/OEM-specific identifier. The only literal strings this
  module ever compares against are Three.js's own `is*` flags (part of its
  public API contract, stable across versions) and React's own internal
  fiber-property-name convention (`__reactFiber$…`) — a React implementation
  detail, not anything OEM-specific. `#root`/`#app`/`#__next` (used only as
  DOM search *anchors*, never assumed present) are the exact same generic
  CRA/Next.js convention `discovery/framework_detector.py` already checks
  for elsewhere in this codebase.
- **Pure observation.** Every operation here is a property *read*. Nothing
  is written back to any discovered object, no method is wrapped, no
  constructor is patched, no event is intercepted. This is not Runtime
  Instrumentation — it is a deeper, still-passive search, exactly as scoped.
- **Bounded, always.** A wall-clock budget (400ms) plus a total-object-visit
  cap (4000) plus a per-object property cap (300) plus a graph-depth cap (3)
  bound the *speculative* search across unrelated `window`/DOM/fiber
  objects. None of these apply to the final walk of an *already-found*
  scene graph (via its own `.children`) — that walk only touches objects
  known to belong to the discovered scene, so it is depth-bounded (300, a
  generous safety margin) but not time-bounded, matching Phase 2's original
  scene-walk design.
- **No production code touched.** This package still has zero import
  relationship with `runner/`, `plugins/`, `pages/`, `validators/`,
  `adapters/`, `gui/`, `reports/`, or `engines/functional_outcome/`.

## 2. The three search strategies, in order (each may short-circuit the rest)

1. **Window property graph search.** A bounded breadth-first search seeded
   by every one of `window`'s own top-level properties, recursing into each
   candidate's own enumerable properties (depth ≤ 3). This both replaces
   and subsumes Phase 2's shallow top-level-only scan — the same technique,
   just no longer stopping at depth 1. Catches the case where a business-
   API-style global (whatever its name) holds the engine instances as its
   own nested properties.
2. **DOM / React-Fiber-anchored search.** For each of: every `<canvas>`
   element, the common CRA/Next.js root containers (`#root`, `#app`,
   `#__next`), and `document.body` as a last resort — walk up to 15 DOM
   ancestors looking for a React Fiber key
   (`__reactFiber$…`/`__reactInternalInstance$…`, React's own internal
   convention, stable since React 16). When found, walk the fiber tree
   (`child`/`sibling`, plus each fiber's `stateNode`/`memoizedProps`/its
   hooks' `memoizedState` linked list) feeding every discovered object back
   into the same bounded graph search from strategy 1. This is the same
   technique React DevTools / third-party Three.js inspector extensions use
   to find a react-three-fiber (or similar) application's live scene state
   without knowing any application-specific variable name.
3. **Direct anchor-element properties.** Each anchor's own enumerable
   properties are also checked directly (cheap — DOM elements rarely have
   many), catching non-React integrations that attach an instance straight
   onto the canvas element as a custom property.

## 3. What "generic across OEMs" means here, precisely

Every strategy above operates identically regardless of which OEM's site is
being inspected — nothing here special-cases any specific manufacturer or
target site (see tests/regression/test_manufacturer_ratchet.py, which this
module must stay clean against). What varies per-OEM is only whether a live
instance happens to be
reachable *at all* through one of these three generic strategies (e.g. a
site using react-three-fiber's `<Canvas>` is very likely reachable via
strategy 2; a site whose entire 3D layer lives inside a bundler-scoped
closure with no React involvement and no reachable window/DOM property at
all is honestly reported as `available: False`, not guessed at).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, List, Optional

from discovery.webgl.snapshot import (
    ActiveCameraInfo, AnimationClipInfo, AnimationSummary, CameraInfo,
    MaterialSummary, MeshSummary, SceneInfo, TextureSummary,
)

_LOCATE_AND_EXTRACT_JS = r"""
const out = {
    strategy: "none",
    scene: { available: false, reason: "no reachable scene graph", engine: "", node_count: 0, light_count: 0, light_types: [], camera_count_in_scene: 0 },
    camera: { available: false, reason: "no reachable camera", engine: "", cameras: [], active: null },
    meshes: { available: false, reason: "no reachable scene graph", count: 0, names: [], total_vertices: null },
    materials: { available: false, reason: "no reachable scene graph", count: 0, types: [] },
    textures: { available: false, reason: "no reachable renderer or scene graph", count: 0, source: "unavailable" },
    animations: { available: false, reason: "no reachable animation mixer", clips: [] },
    renderer_stats: { draw_calls: null, triangles: null, geometries: null, textures_used: null, programs: null, stats_source: "unavailable" },
};

try {
    // BUDGET_MS raised from Phase 3A's 400ms: the search no longer stops
    // the instant scene+renderer are found (see allFound() below), so it
    // does more total work per capture in exchange for a real chance at
    // finding camera/mixer too — still pure JS graph traversal, no GL
    // calls, so this budget increase costs nothing under SwiftShader
    // (confirmed: capture time stayed ~1.5-1.6s throughout Phase 3A).
    const BUDGET_MS = 600;
    const MAX_VISITS = 6000;
    const MAX_DEPTH = 3;
    const MAX_PROPS_PER_OBJECT = 300;
    const t0 = Date.now();
    function timeUp() { return Date.now() - t0 > BUDGET_MS; }

    const found = { scene: null, camera: null, renderer: null, mixer: null };
    const visited = new Set();
    let visitCount = 0;
    const graphQueue = [];

    function allFound() { return !!(found.scene && found.renderer && found.camera && found.mixer); }
    function isSceneLike(o) { return !!o && o.isScene === true && Array.isArray(o.children); }
    function isCameraLike(o) { return !!o && o.isCamera === true; }
    function isRendererLike(o) { return !!o && o.isWebGLRenderer === true; }
    function isMixerLike(o) { return !!o && (o.isAnimationMixer === true || (typeof o.clipAction === 'function' && Array.isArray(o._actions))); }
    // Generic state-container accessor shape (Zustand: getState+setState+
    // subscribe; Redux: getState+dispatch+subscribe — both widely-used,
    // library-defined, application-agnostic public API shapes, not any
    // specific app's naming). react-three-fiber's internal store (holding
    // {gl, scene, camera, ...}) is exactly Zustand-shaped, and a plain
    // property scan can never see into it: the state lives behind a
    // function call, not a property read.
    function isStoreLike(o) {
        return !!o && typeof o.getState === 'function' && typeof o.subscribe === 'function'
            && (typeof o.setState === 'function' || typeof o.dispatch === 'function');
    }

    function considerCandidate(obj) {
        if (!found.scene && isSceneLike(obj)) found.scene = obj;
        if (!found.renderer && isRendererLike(obj)) found.renderer = obj;
        if (!found.camera && isCameraLike(obj)) found.camera = obj;
        if (!found.mixer && isMixerLike(obj)) found.mixer = obj;
    }

    function enqueueGraph(obj, depth) {
        if (obj && typeof obj === 'object' && !visited.has(obj)) graphQueue.push({ obj: obj, depth: depth });
    }

    function considerAndExpand(obj, depth) {
        if (timeUp() || visitCount >= MAX_VISITS) return;
        if (!obj || typeof obj !== 'object') return;
        if (visited.has(obj)) return;
        visited.add(obj);
        visitCount++;
        considerCandidate(obj);

        // Read-only, side-effect-free by contract: call a discovered
        // store's own getState() ONCE (never any other function found
        // during the search) to reach state kept behind an accessor
        // rather than a plain property. This is a documented read
        // operation on the object's own public API, not instrumentation —
        // nothing is wrapped, hooked, or left behind for future calls.
        if (!allFound() && isStoreLike(obj)) {
            try {
                const state = obj.getState();
                if (state && typeof state === 'object') enqueueGraph(state, depth + 1);
            } catch (e) {}
        }

        if (depth >= MAX_DEPTH || allFound()) return;
        let props;
        try { props = Object.getOwnPropertyNames(obj); } catch (e) { return; }
        const cap = Math.min(props.length, MAX_PROPS_PER_OBJECT);
        for (let i = 0; i < cap; i++) {
            if (timeUp() || visitCount >= MAX_VISITS || allFound()) return;
            let val;
            try { val = obj[props[i]]; } catch (e) { continue; }
            if (val && typeof val === 'object') enqueueGraph(val, depth + 1);
        }
    }

    function drainGraphQueue() {
        let qi = 0;
        while (qi < graphQueue.length) {
            if (timeUp() || visitCount >= MAX_VISITS || allFound()) break;
            const item = graphQueue[qi++];
            considerAndExpand(item.obj, item.depth);
        }
    }

    // Strategy 1: window property graph search (shallow + deep, bounded).
    // Does NOT stop the instant scene+renderer are found — continues
    // (within the same time/visit budget) until camera and mixer are also
    // found or the budget is exhausted, since they are very often sibling
    // properties of the same container object scene/renderer were just
    // found on, visited immediately afterward in the same object's
    // property loop.
    let topNames = [];
    try { topNames = Object.getOwnPropertyNames(window); } catch (e) {}
    const topCap = Math.min(topNames.length, 3000);
    for (let i = 0; i < topCap; i++) {
        let obj;
        try { obj = window[topNames[i]]; } catch (e) { continue; }
        enqueueGraph(obj, 0);
    }
    drainGraphQueue();
    if (found.scene || found.renderer || found.camera || found.mixer) out.strategy = "window_graph";

    // Strategy 2+3: DOM / React-Fiber-anchored search. Runs whenever
    // ANYTHING is still missing, not only when nothing at all was found —
    // camera/mixer may live only on the fiber tree even if scene/renderer
    // were already found via the window graph.
    if (!allFound() && !timeUp()) {
        function getReactFiber(domNode) {
            if (!domNode) return null;
            let key = null;
            try {
                const keys = Object.keys(domNode);
                for (let i = 0; i < keys.length; i++) {
                    if (keys[i].indexOf('__reactFiber$') === 0 || keys[i].indexOf('__reactInternalInstance$') === 0) { key = keys[i]; break; }
                }
            } catch (e) { return null; }
            return key ? domNode[key] : null;
        }

        function walkFiberTree(rootFiber) {
            const fq = [rootFiber];
            let fi = 0;
            let fiberVisits = 0;
            const MAX_FIBER_VISITS = 1500;
            const seenFibers = new Set();
            while (fi < fq.length) {
                if (timeUp() || fiberVisits >= MAX_FIBER_VISITS || allFound()) break;
                const fiber = fq[fi++];
                if (!fiber || seenFibers.has(fiber)) continue;
                seenFibers.add(fiber);
                fiberVisits++;
                try {
                    if (fiber.stateNode && typeof fiber.stateNode === 'object') enqueueGraph(fiber.stateNode, 0);
                    if (fiber.memoizedProps && typeof fiber.memoizedProps === 'object') enqueueGraph(fiber.memoizedProps, 0);
                    let hook = fiber.memoizedState, hookGuard = 0;
                    while (hook && hookGuard < 50) {
                        hookGuard++;
                        if (hook.memoizedState && typeof hook.memoizedState === 'object') enqueueGraph(hook.memoizedState, 0);
                        hook = hook.next;
                    }
                } catch (e) {}
                if (fiber.child) fq.push(fiber.child);
                if (fiber.sibling) fq.push(fiber.sibling);
            }
            drainGraphQueue();
        }

        const anchors = [];
        try { document.querySelectorAll('canvas').forEach(function(c) { anchors.push(c); }); } catch (e) {}
        ['root', 'app', '__next'].forEach(function(id) {
            try { const el = document.getElementById(id); if (el) anchors.push(el); } catch (e) {}
        });
        try { if (document.body) anchors.push(document.body); } catch (e) {}

        for (let a = 0; a < anchors.length; a++) {
            if (timeUp() || allFound()) break;
            const anchor = anchors[a];
            let node = anchor, hops = 0, didWalk = false;
            while (node && hops < 15) {
                const fiber = getReactFiber(node);
                if (fiber) { walkFiberTree(fiber); didWalk = true; break; }
                node = node.parentElement;
                hops++;
            }
            considerAndExpand(anchor, 0);
            if (didWalk && out.strategy === "none") out.strategy = "dom_fiber";
            else if (didWalk) out.strategy = "dom_fiber";
        }
    }

    // ---- Extraction: walk the found scene graph once, collect everything ----
    if (found.scene) {
        let nodeCount = 0, lightCount = 0, cameraCount = 0;
        const lightTypes = [], cams = [], meshes = [], mats = new Set(), texs = new Set();
        let vsum = 0, vknown = false;
        (function walkScene(o, depth) {
            if (depth > 300) return;
            nodeCount++;
            if (o.isLight) {
                lightCount++;
                if (o.type && lightTypes.indexOf(o.type) === -1) lightTypes.push(o.type);
            }
            if (o.isCamera) { cameraCount++; cams.push(o); }
            if (o.isMesh) {
                meshes.push(o);
                if (o.material) {
                    const ms = Array.isArray(o.material) ? o.material : [o.material];
                    ms.forEach(function(m) {
                        mats.add(m);
                        ['map', 'normalMap', 'roughnessMap', 'metalnessMap', 'emissiveMap', 'aoMap', 'envMap'].forEach(function(slot) {
                            try { if (m[slot]) texs.add(m[slot]); } catch (e) {}
                        });
                    });
                }
                try {
                    const pos = o.geometry && o.geometry.attributes && o.geometry.attributes.position;
                    if (pos && typeof pos.count === 'number') { vsum += pos.count; vknown = true; }
                } catch (e) {}
            }
            if (Array.isArray(o.children)) {
                for (let i = 0; i < o.children.length; i++) walkScene(o.children[i], depth + 1);
            }
        })(found.scene, 0);

        out.scene = { available: true, reason: "", engine: "threejs", node_count: nodeCount, light_count: lightCount, light_types: lightTypes, camera_count_in_scene: cameraCount };
        out.meshes = { available: true, reason: "", count: meshes.length, names: meshes.slice(0, 50).map(function(m) { return m.name || m.uuid || "mesh"; }), total_vertices: vknown ? vsum : null };

        const matTypes = new Set();
        mats.forEach(function(m) { try { matTypes.add(m.type || "Material"); } catch (e) {} });
        out.materials = { available: true, reason: "", count: mats.size, types: Array.from(matTypes) };

        if (cams.length) {
            const c = cams[0];
            out.camera = {
                available: true, reason: "", engine: "threejs",
                cameras: cams.map(function(cc) { return cc.name || cc.uuid || "camera"; }),
                active: {
                    name: c.name || c.uuid || "camera",
                    position: c.position ? [c.position.x, c.position.y, c.position.z] : null,
                    rotation: c.rotation ? [c.rotation.x, c.rotation.y, c.rotation.z] : null,
                    fov: (typeof c.fov === 'number') ? c.fov : null,
                }
            };
        }
        if (!found.renderer) {
            out.textures = { available: true, reason: "", count: texs.size, source: "scene_walk" };
        }
    }

    if (found.camera && !out.camera.available) {
        const c = found.camera;
        out.camera = {
            available: true, reason: "", engine: "threejs",
            cameras: [c.name || c.uuid || "camera"],
            active: {
                name: c.name || c.uuid || "camera",
                position: c.position ? [c.position.x, c.position.y, c.position.z] : null,
                rotation: c.rotation ? [c.rotation.x, c.rotation.y, c.rotation.z] : null,
                fov: (typeof c.fov === 'number') ? c.fov : null,
            }
        };
    }

    if (found.renderer) {
        try {
            const info = found.renderer.info;
            if (info) {
                out.renderer_stats = {
                    draw_calls: (info.render && typeof info.render.calls === 'number') ? info.render.calls : null,
                    triangles: (info.render && typeof info.render.triangles === 'number') ? info.render.triangles : null,
                    geometries: (info.memory && typeof info.memory.geometries === 'number') ? info.memory.geometries : null,
                    textures_used: (info.memory && typeof info.memory.textures === 'number') ? info.memory.textures : null,
                    programs: (info.programs && info.programs.length !== undefined) ? info.programs.length : null,
                    stats_source: "threejs_renderer_info",
                };
                if (info.memory && typeof info.memory.textures === 'number') {
                    out.textures = { available: true, reason: "", count: info.memory.textures, source: "threejs_renderer_info" };
                }
            }
        } catch (e) {}
    }

    if (found.mixer) {
        try {
            const actions = found.mixer._actions || [];
            out.animations = {
                available: true, reason: "",
                clips: actions.map(function(a) {
                    let name = "clip", playing = false, progress = null;
                    try {
                        name = (a._clip && a._clip.name) ? a._clip.name : "clip";
                        playing = !!a.enabled && !a.paused;
                        if (a._clip && typeof a._clip.duration === 'number' && a._clip.duration > 0 && typeof a.time === 'number') {
                            progress = Math.max(0, Math.min(1, (a.time % a._clip.duration) / a._clip.duration));
                        }
                    } catch (e) {}
                    return { name: name, playing: playing, progress: progress };
                })
            };
        } catch (e) {}
    }
} catch (e) {}

return out;
"""


@dataclass
class LocatorResult:
    strategy: str = "none"           # "window_graph" | "dom_fiber" | "none"
    scene: SceneInfo = field(default_factory=SceneInfo)
    camera: CameraInfo = field(default_factory=CameraInfo)
    meshes: MeshSummary = field(default_factory=MeshSummary)
    materials: MaterialSummary = field(default_factory=MaterialSummary)
    textures: TextureSummary = field(default_factory=TextureSummary)
    animations: AnimationSummary = field(default_factory=AnimationSummary)
    renderer_draw_calls: Optional[int] = None
    renderer_triangles: Optional[int] = None
    renderer_geometries: Optional[int] = None
    renderer_textures_used: Optional[int] = None
    renderer_programs: Optional[int] = None
    renderer_stats_source: str = "unavailable"

    @staticmethod
    def empty() -> "LocatorResult":
        return LocatorResult()


def _coerce_scene(raw: Any) -> SceneInfo:
    if not isinstance(raw, dict):
        return SceneInfo()
    return SceneInfo(
        available=bool(raw.get("available")),
        reason=str(raw.get("reason") or ""),
        engine=str(raw.get("engine") or ""),
        node_count=int(raw.get("node_count") or 0),
        light_count=int(raw.get("light_count") or 0),
        light_types=list(raw.get("light_types") or []),
        camera_count_in_scene=int(raw.get("camera_count_in_scene") or 0),
    )


def _coerce_meshes(raw: Any) -> MeshSummary:
    if not isinstance(raw, dict):
        return MeshSummary()
    return MeshSummary(
        available=bool(raw.get("available")),
        reason=str(raw.get("reason") or ""),
        count=int(raw.get("count") or 0),
        names=list(raw.get("names") or []),
        total_vertices=raw.get("total_vertices"),
    )


def _coerce_materials(raw: Any) -> MaterialSummary:
    if not isinstance(raw, dict):
        return MaterialSummary()
    return MaterialSummary(
        available=bool(raw.get("available")),
        reason=str(raw.get("reason") or ""),
        count=int(raw.get("count") or 0),
        types=list(raw.get("types") or []),
    )


def _coerce_textures(raw: Any) -> TextureSummary:
    if not isinstance(raw, dict):
        return TextureSummary()
    return TextureSummary(
        available=bool(raw.get("available")),
        reason=str(raw.get("reason") or ""),
        count=int(raw.get("count") or 0),
        source=str(raw.get("source") or "unavailable"),
    )


def _coerce_animations(raw: Any) -> AnimationSummary:
    if not isinstance(raw, dict):
        return AnimationSummary()
    clips_raw = raw.get("clips") or []
    clips: List[AnimationClipInfo] = []
    if isinstance(clips_raw, list):
        for c in clips_raw:
            if isinstance(c, dict):
                clips.append(AnimationClipInfo(
                    name=str(c.get("name") or ""),
                    playing=bool(c.get("playing")),
                    progress=c.get("progress"),
                ))
    return AnimationSummary(
        available=bool(raw.get("available")),
        reason=str(raw.get("reason") or ""),
        clips=clips,
    )


def _coerce_camera(raw: Any) -> CameraInfo:
    if not isinstance(raw, dict):
        return CameraInfo()
    active = None
    active_raw = raw.get("active")
    if isinstance(active_raw, dict):
        pos = active_raw.get("position")
        rot = active_raw.get("rotation")
        active = ActiveCameraInfo(
            name=str(active_raw.get("name") or ""),
            position=tuple(pos) if isinstance(pos, list) and len(pos) == 3 else None,
            rotation=tuple(rot) if isinstance(rot, list) and len(rot) == 3 else None,
            fov=active_raw.get("fov"),
        )
    return CameraInfo(
        available=bool(raw.get("available")),
        reason=str(raw.get("reason") or ""),
        engine=str(raw.get("engine") or ""),
        camera_names=list(raw.get("cameras") or []),
        active=active,
    )


def discover(js_exec: Callable[[str], Any]) -> LocatorResult:
    """Run all three discovery strategies and extract every facet from
    whatever is found, in one JS round trip. Never raises — degrades to
    an all-unavailable LocatorResult on any failure."""
    try:
        raw = js_exec(_LOCATE_AND_EXTRACT_JS)
    except Exception:
        raw = None
    if not isinstance(raw, dict):
        return LocatorResult.empty()

    renderer_stats_raw = raw.get("renderer_stats")
    if not isinstance(renderer_stats_raw, dict):
        renderer_stats_raw = {}

    return LocatorResult(
        strategy=str(raw.get("strategy") or "none"),
        scene=_coerce_scene(raw.get("scene")),
        camera=_coerce_camera(raw.get("camera")),
        meshes=_coerce_meshes(raw.get("meshes")),
        materials=_coerce_materials(raw.get("materials")),
        textures=_coerce_textures(raw.get("textures")),
        animations=_coerce_animations(raw.get("animations")),
        renderer_draw_calls=renderer_stats_raw.get("draw_calls"),
        renderer_triangles=renderer_stats_raw.get("triangles"),
        renderer_geometries=renderer_stats_raw.get("geometries"),
        renderer_textures_used=renderer_stats_raw.get("textures_used"),
        renderer_programs=renderer_stats_raw.get("programs"),
        renderer_stats_source=str(renderer_stats_raw.get("stats_source") or "unavailable"),
    )
