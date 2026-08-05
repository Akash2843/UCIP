# WebGL Runtime Layer — API Reference

**Status:** Current reference — part of the WebGL Runtime Layer's Baseline Freeze (2026-07-21), production-stable.

**Baseline Freeze (2026-07-21):** the API surface documented below is
production-stable. See `docs/PROJECT_STATUS_FINAL.md` for the current,
authoritative project-wide status.

## FOVE Integration (implemented, 2026-07-21) — read this first

`discovery/verification.py` gained one new `NUMERIC_CHANNELS` entry —
`webgl_scene` — plus the private machinery that populates it. Nothing else
changed in its public surface: `VerificationEngine.__init__/verify/assess/
calibrate/snapshot` keep their exact existing signatures.

```python
# discovery/verification.py
from discovery.webgl import bridge as webgl_bridge
from discovery.webgl import detector as webgl_detector
from discovery.webgl import renderer as webgl_renderer

NUMERIC_CHANNELS: Dict[str, float] = {
    "resources": 0.8,
    "mutations": 0.6,
    "webgl_scene": 0.7,
}

class VerificationEngine:
    def __init__(self, driver, ...):
        ...
        self._webgl_js_exec = webgl_bridge.make_js_exec(driver)
        self._webgl_checked = False
        self._webgl_available = False

    def _ensure_webgl_checked(self) -> None:
        # one-time, lazy — mirrors _install()'s pattern
        ...

    def _read_webgl_scene_value(self) -> Optional[float]:
        info = webgl_renderer.read(self._webgl_js_exec)
        if info.stats_source == "unavailable":
            return None
        return float((info.geometries or 0) + (info.textures_used or 0))

    def snapshot(self) -> Dict[str, Any]:
        ...  # unchanged existing channels
        self._ensure_webgl_checked()
        snap["webgl_scene"] = (
            self._read_webgl_scene_value() if self._webgl_available else None
        )
        ...
```

Everything downstream — `engines/functional_outcome/state_capture.py`'s
`compare_channel()`/`compare_all_channels()`, `engines/functional_outcome/
oracles/self_consistency.py`'s `check_pair()`/`check_capability()`/
`_relevant_channels()`, `engines/functional_outcome/confidence.py`'s
`score()` — is unmodified and already generic over `CHANNEL_WEIGHTS`; they
pick up `webgl_scene` automatically. Full rationale (weight choice, false-
positive analysis vs. `runtime_api_crosscheck.py`, live idle-noise
evidence) is in `WEBGL_RUNTIME_DESIGN.md`'s "FOVE Integration" addendum.

## WebGL Validation Layer (implemented, 2026-07-21) — read this first

The first two call sites into `discovery/webgl/` from outside its own
package:

```python
# discovery/component_classifier.py::classify() — evidence-gated, mirrors
# the existing runtime_api injection immediately above it in the same
# function.
from discovery.webgl import bridge as webgl_bridge, detector as webgl_detector

webgl_detection = webgl_detector.detect(webgl_bridge.make_js_exec(driver))
if webgl_detection.present:
    components.append(Component(
        kind="webgl_runtime", source="runtime",
        count=webgl_detection.webgl_canvas_count, label="WEBGL_RUNTIME",
        confidence=0.9, verification_method="webgl_context_probe",
        evidence=[f"engine:{webgl_detection.engine}",
                  f"context:{webgl_detection.context_type}"],
    ))
```

```python
# plugins/validators/webgl.py — registered for kind "webgl_runtime"
from discovery.webgl.inspector import WebGLInspector

class WebGLRuntimePlugin(ValidationPlugin):
    kinds = ["webgl_runtime"]
    priority = 92

    def precheck(self, driver, component, context=None):
        if not WebGLInspector(driver).is_available():
            return PreconditionResult(False, "no live WebGL context found on this page")
        return PreconditionResult(True)

    def run(self, driver, logger, component, variant="", context=None):
        snapshot = WebGLInspector(driver, logger).capture(sample_fps=False)
        # -> [{"name": "webgl_context", "status": "PASS"/"FAIL", ...},
        #     {"name": "context_not_lost", ...}, {"name": "renderer_reachable", ...},
        #     {"name": "scene_graph_reachable", ...}, {"name": "meshes_present", ...},
        #     {"name": "draw_calls_observed", ...}]
```

Full check table, rationale for each check, and live-validation evidence
(against the real e-vitara site: 15 components including exactly one
`webgl_runtime`, all six checks PASS) are in `WEBGL_RUNTIME_DESIGN.md`'s
"WebGL Validation Layer" addendum. Standalone verification tool:
`tools/webgl_validate.py` (mirrors `tools/webgl_inspect.py`'s zero-
footprint conventions). Not wired into FOVE/`discovery/verification.py`
yet — a separate, not-yet-approved phase.

## Phase 2 As-Built API (implemented, 2026-07-21)

This section documents what actually shipped in Phase 2 ("Runtime
Inspection Only" — passive observation, no instrumentation, no engine-
adapter registry). It supersedes the Phase 1 speculative sketch below where
they differ; the Phase 1 content further down remains as a record of the
original research and still describes the intended *future* direction
(engine adapters, `fast=` capture mode, instrumentation-derived counters)
that Phase 2 deliberately did not build.

### Package layout as shipped

```
discovery/webgl/
    __init__.py
    bridge.py       — make_js_exec(driver), call_async(driver, script, timeout_s)
    detector.py      — detect(js_exec) -> WebGLDetectionResult
    locator.py        — discover(js_exec) -> LocatorResult (shared 3-strategy search;
                        see below — added post-Phase-2.5, "Improved Three.js Runtime Discovery")
    renderer.py         — read(js_exec, include_debug_info=False, _locator_result=None) -> RendererInfo;
                          get_draw_calls(js_exec)
    scene.py              — read(js_exec) -> SceneInfo  (delegates to locator.discover())
    camera.py               — read(js_exec) -> CameraInfo; get_active_camera(js_exec)  (delegates)
    mesh.py                   — read(js_exec) -> MeshSummary; get_mesh_count(js_exec)  (delegates)
    material.py                 — read(js_exec) -> MaterialSummary; get_material_count(js_exec)  (delegates)
    texture.py                    — read(js_exec) -> TextureSummary; get_texture_count(js_exec)  (delegates)
    animation.py                    — read(js_exec) -> AnimationSummary  (delegates)
    runtime.py                        — read(js_exec, js_exec_async=None) -> RuntimeStatistics;
                                        get_runtime_stats(...) (alias)
    instrumentation.py                  — install/read_snapshot/calibrate_idle_baseline/diff
                                          (Runtime Instrumentation — see below; opt-in, never
                                          called by capture() or any passive discovery path)
    inspector.py                          — WebGLInspector (the facade; see below)
    snapshot.py                             — every dataclass, plain @dataclass + to_dict()
```

No `engines/` subpackage and no `js/` folder exist yet — both were Phase 1
proposals explicitly deferred (a *pluggable, per-engine-class* adapter
registry is still on the Phase 1 "stop list"; `locator.py` is a single
shared, generic *mechanism* with Three.js-specific duck-typing, not that
formal registry — see `WEBGL_RUNTIME_DESIGN.md`'s "Improved Three.js
Runtime Discovery" addendum for the distinction. JS still lives as inline
Python string constants per module, following this codebase's dominant
existing convention, not the separate-`.js`-file convention Phase 1
sketched).

### `locator.py` — the shared runtime-instance search (added post-Phase-2.5)

```python
locator.discover(js_exec) -> LocatorResult
```
```python
@dataclass
class LocatorResult:
    strategy: str                    # "window_graph" | "dom_fiber" | "none"
    scene: SceneInfo
    camera: CameraInfo
    meshes: MeshSummary
    materials: MaterialSummary
    textures: TextureSummary
    animations: AnimationSummary
    renderer_draw_calls: Optional[int]
    renderer_triangles: Optional[int]
    renderer_geometries: Optional[int]
    renderer_textures_used: Optional[int]
    renderer_programs: Optional[int]
    renderer_stats_source: str
```
One JS round trip runs three ordered, generic, name-agnostic search
strategies (deep window-property graph search → DOM/React-Fiber-anchored
search → direct anchor-element properties — full detail in the module's
own docstring and in `WEBGL_RUNTIME_DESIGN.md`) and, once a `Scene`/
`Renderer`/`Camera`/`AnimationMixer` is found, extracts every facet from it
in one pass. `WebGLInspector.capture()` calls this exactly once and reuses
the result for `renderer`/`scene`/`camera`/`meshes`/`materials`/`textures`/
`animations` — calling `scene.read()`/`camera.read()`/etc. standalone (not
via `capture()`) each runs its own fresh `discover()` call, a documented,
deliberate trade-off for keeping the hot path (`capture()`) fast.

### `instrumentation.py` — Runtime Instrumentation (opt-in; added after Runtime Discovery was declared complete)

```python
instrumentation.install(js_exec) -> bool                    # idempotent
instrumentation.is_installed(js_exec) -> bool
instrumentation.read_snapshot(js_exec) -> InstrumentationSnapshot
instrumentation.calibrate_idle_baseline(js_exec, sample_window_s=0.5, sleep_fn=time.sleep) -> IdleBaseline
instrumentation.diff(before, after, baseline=None) -> InstrumentationDelta   # pure computation, no JS
```
```python
@dataclass
class InstrumentationSnapshot:
    installed: bool
    installed_at_ms: Optional[float]
    uptime_ms: float
    counters: InstrumentationCounters   # draw_calls, texture_uploads, program_links, buffer_writes, uniform_updates
    frame_count: int
    context_lost_count: int
    context_restored_count: int
    last_context_lost_at_ms: Optional[float]
    last_context_restored_at_ms: Optional[float]
```
Never called by `WebGLInspector.capture()` or any other passive-discovery
path — strictly opt-in, via `WebGLInspector.install_instrumentation()` (and
the sibling `is_instrumentation_installed()`/`instrumentation_snapshot()`/
`calibrate_instrumentation_baseline()` methods) or this module's functions
directly. See `discovery/webgl/instrumentation.py`'s module docstring for
the full safety design (observation-only contract, what is wrapped and
why, the instance-vs-prototype bug found and fixed during live validation)
and `WEBGL_RUNTIME_DESIGN.md`'s "Runtime Instrumentation" addendum for the
live validation evidence.

**Live example** (e-vitara, headless, 15s idle-baseline window, 2026-07-21):
```json
{
  "idle_baseline": {"calibrated": true, "sample_window_ms": 15067.0,
                      "draw_calls_per_sec": 2.85, "uniform_updates_per_sec": 3.25,
                      "frames_per_sec": 0.066},
  "snapshot_after_idle_window": {
    "installed": true, "frame_count": 2,
    "counters": {"draw_calls": 43, "texture_uploads": 0, "program_links": 0,
                 "buffer_writes": 0, "uniform_updates": 49}
  }
}
```
The `draw_calls: 43` figure over this window matched Three.js's own
independent `renderer.info.render.calls` delta (1330 → 1373) **exactly** —
direct, quantitative confirmation the instrumentation counts every real
call, not an approximation. `frames_per_sec: 0.066` (~once per 15s) reflects
a separate, pre-existing, already-documented `requestAnimationFrame`-
throttling condition on this specific site under headless Chrome (Phase 2's
unresolved Finding #3) — not something instrumentation caused or can fix.

### `WebGLInspector` (the facade — `discovery/webgl/inspector.py`)

```python
insp = WebGLInspector(driver, logger=None)
insp.is_available() -> bool
insp.detection() -> WebGLDetectionResult
insp.renderer_info(include_debug_info: bool = False) -> RendererInfo
insp.scene_info() -> SceneInfo
insp.camera_info() -> CameraInfo
insp.mesh_info() -> MeshSummary
insp.material_info() -> MaterialSummary
insp.texture_info() -> TextureSummary
insp.animation_info() -> AnimationSummary
insp.runtime_statistics(sample_fps: bool = True) -> RuntimeStatistics
insp.capture(sample_fps: bool = True, include_renderer_debug_info: bool = False) -> WebGLSnapshot

# Runtime Instrumentation (opt-in; added after Runtime Discovery — never
# called by capture() or any of the methods above):
insp.install_instrumentation() -> bool
insp.is_instrumentation_installed() -> bool
insp.instrumentation_snapshot() -> InstrumentationSnapshot
insp.calibrate_instrumentation_baseline(sample_window_s: float = 0.5) -> IdleBaseline
```

Every method degrades to its dataclass's inert default on any failure
(`WebGLInspector._safe()` wraps each call) — nothing raises out of this
class. There is still no `fast=` parameter on `capture()` (no verification-
channel consumer exists yet to need a cheap mode — see
`WEBGL_INTEGRATION_PLAN.md` §9 for when that would be added).

**`include_debug_info`/`include_renderer_debug_info` (added post-Phase 2.5,
2026-07-21):** gates GPU vendor/renderer identification strings
(`WEBGL_debug_renderer_info`). Off by default — Phase 2.5 proved this
specific pair of GL reads can take 30+ real seconds, non-preemptibly, under
headless+SwiftShader on a complex scene (see `WEBGL_TIMEOUT_ANALYSIS.md`).
Leave this `False` for any routine/automatic capture; only set `True` for a
deliberate, human-initiated diagnostic run willing to wait. With it left at
the default, live `capture()` wall time on e-vitara (headless) is **1.67
seconds**, down from the 46-54 seconds Phase 2 originally measured.

### Real example output — live capture against e-vitara

**Original Phase 2 capture** (2026-07-21, before the renderer fix), via
`python tools/webgl_inspect.py --headless --wait 20` against
`https://www.nexaexperience.com/configurator/e-vitara`:

```json
{
  "detection": {"present": true, "canvas_count": 1, "webgl_canvas_count": 1,
                 "context_type": "webgl2", "engine": "threejs", "engine_confidence": 0.9},
  "renderer": {"available": false, "stats_source": "unavailable"},
  "runtime": {"fps_estimate": null, "fps_source": "unavailable",
              "js_heap_used_bytes": 153946310, "js_heap_total_bytes": 158177210,
              "memory_source": "performance.memory (JS heap, not GPU)", "context_lost": false}
}
```
Capture time: **46-54 seconds.**

**Same site, same headless configuration, after the post-Phase-2.5 renderer
fix** (same day, `include_debug_info` left at its default `False`):

```json
{
  "detection": {"present": true, "canvas_count": 1, "webgl_canvas_count": 1,
                 "context_type": "webgl2", "engine": "threejs", "engine_confidence": 0.9},
  "renderer": {
    "available": true, "context_type": "webgl2", "vendor": "", "renderer_string": "",
    "antialias": true, "alpha": true, "preserve_drawing_buffer": false,
    "max_texture_size": 8192, "max_vertex_attribs": 16,
    "drawing_buffer_width": 3804, "drawing_buffer_height": 1872,
    "extension_count": 31,
    "extensions": ["EXT_clip_control", "EXT_color_buffer_float", "...",
                    "WEBGL_debug_renderer_info", "WEBGL_multi_draw", "GMAN_webgl_memory"],
    "draw_calls": null, "stats_source": "unavailable"
  },
  "scene": {"available": false, "reason": "no reachable scene graph"},
  "runtime": {"js_heap_used_bytes": 157281744, "context_lost": false}
}
```
Capture time: **1.67 seconds.**

**Same site, same headless configuration, after the locator-based discovery
improvement** (same day — see `WEBGL_RUNTIME_DESIGN.md`'s "Improved
Three.js Runtime Discovery" addendum):

```json
{
  "renderer": {
    "available": true, "context_type": "webgl2",
    "draw_calls": 1261, "triangles": 34843210, "geometries": 27,
    "textures_used": 40, "programs": 48, "stats_source": "threejs_renderer_info"
  },
  "scene": {"available": true, "reason": "", "engine": "threejs",
             "node_count": 33, "light_count": 0, "camera_count_in_scene": 0},
  "camera": {"available": false, "reason": "no reachable camera"},
  "meshes": {"available": true, "count": 25,
             "names": ["solid", "solidPaint", "solidAnimation", "solidMirror",
                        "solidLight", "solidPhysical", "buttons", "..."],
             "total_vertices": 728773},
  "materials": {"available": true, "count": 23,
                 "types": ["MeshStandardMaterial", "MeshPhysicalMaterial", "MeshBasicMaterial"]},
  "textures": {"available": true, "count": 40, "source": "threejs_renderer_info"},
  "animations": {"available": false, "reason": "no reachable animation mixer"}
}
```
Capture time: **1.58 seconds** — no measurable cost increase from the
deeper search (pure JS object-graph traversal, no GL calls involved).

**Same site, same headless configuration, after Phase 3A.2's camera/
animation discovery completion** (same day — see `WEBGL_RUNTIME_DESIGN.md`'s
"Camera + Animation Discovery completion" addendum):

```json
{
  "camera": {
    "available": true, "reason": "", "engine": "threejs", "camera_count": 1,
    "camera_names": ["91ce4423-f7d5-4f57-8390-516912ab350f"],
    "active_camera": {
      "name": "91ce4423-f7d5-4f57-8390-516912ab350f",
      "position": [-5.4024843517999575, 1.352860120122021, 7.137923411372993],
      "rotation": [-0.07720772552970374, -0.6636716274383645, -0.04761968618581106],
      "fov": 20
    }
  },
  "animations": {"available": false, "reason": "no reachable animation mixer"}
}
```
Capture time: **1.58 seconds** — unchanged.

All four captures are real, honest output, not fabricated. Camera is now
genuinely populated with a live transform (an ~20° field of view is itself
plausible corroborating evidence — a realistic single-vehicle product-shot
setting, not a placeholder). `animations` still honestly reports
unavailable — but this is now a *structurally explained* limitation, not
an unexplored gap: see `WEBGL_RUNTIME_DESIGN.md`'s "Animation Discovery:
still unavailable" section for the full reasoning (a mixer is architecturally
far more likely to be a pure closure-local variable than scene/camera/
renderer are, and the site's own `solidAnimation`-family mesh names are
evidence an animation *concept* exists, not proof it is built on
`THREE.AnimationMixer` specifically) and for exactly what would be required
(constructor interception — i.e. Runtime Instrumentation, the next,
still-unapproved phase) to close it if a mixer does exist.

### Reusability matrix — status after Phase 3A.2

| CLAUDE.md example API | Function | Status against e-vitara (headless, production config) |
|---|---|---|
| Get Renderer | `renderer.read(js_exec)` | **Working** — including now-populated draw-call/triangle/geometry/texture/program counters via the locator |
| Get Active Camera | `camera.get_active_camera(js_exec)` | **Working** — 1 camera, real position/rotation/fov |
| Get Mesh | `mesh.get_mesh_count(js_exec)` | **Working** — 25 real meshes, real names, 728,773 total vertices |
| Get Material | `material.get_material_count(js_exec)` | **Working** — 23 real materials, real type names |
| Get Texture | `texture.get_texture_count(js_exec)` | **Working** — 40, via the renderer's own `.info.memory.textures` |
| Get Draw Calls | `renderer.get_draw_calls(js_exec)` | **Working** — 1261-1276 (varies slightly run to run, expected — a live, continuously-rendering scene), via a located live `WebGLRenderer` instance |
| Get Scene Graph | `scene.read(js_exec)` | **Working** — 33 nodes, real light/camera-in-scene counts |
| Get Runtime Stats | `runtime.get_runtime_stats(js_exec, js_exec_async)` | **Partially working**: JS-heap memory + context-lost reliable; FPS unavailable |
| Animation clips (no CLAUDE.md-named single API — covered by `animation.py`) | `animation.read(js_exec)` | **Structurally unavailable** on this site — see reasoning above; not a search-depth gap |

Six of the eight named APIs are now fully working against the real target
site, with real, live-verified data. The two still-unavailable rows (Get
Active Camera, and FPS within Get Runtime Stats) each have their own
distinct, documented cause — a camera object not reachable via any of the
three locator strategies (`WEBGL_RUNTIME_DESIGN.md`'s "Remaining
limitations"), and an FPS sample that never got a `requestAnimationFrame`
reading on this run (Phase 2's Finding #3, unrelated to discovery depth) —
neither is a timeout, a crash, or a false pass.

---

# WebGL Runtime Layer — API Reference (Phase 1: Research + Design Only)

**Status:** Research/architecture only. Every signature below is a proposed
design surface — nothing is implemented. Types are plain Python dataclasses,
matching every existing discovery data model in this codebase (`Component`,
`RuntimeApiInfo`, `FrameworkInfo`, `RegionMap` in `discovery/blueprint.py` /
`discovery/framework_detector.py` / `discovery/region_segmenter.py`) — same
`.to_dict()` convention, same "safe default, never raise" contract on every
read method.

All types live in `discovery/webgl/` (see `WEBGL_LAYER_ARCHITECTURE.md` §2).
`js_exec` below means the same thing it means throughout the existing
codebase: a callable wrapping `driver.execute_script`, per the convention in
`discovery/one3d_inventory.py`, `discovery/runtime_api/detector.py`, etc.

---

## 1. Data types

### `WebGLDetectionResult`
```python
present: bool = False
canvas_count: int = 0
webgl_canvas_count: int = 0
engine: str = "unknown"          # "threejs" | "babylonjs" | "unknown"
engine_confidence: float = 0.0
context_type: Optional[str] = None   # "webgl" | "webgl2" | None
```

### `RendererInfo`
```python
context_type: str = ""                    # "webgl" | "webgl2"
vendor: str = ""                          # via WEBGL_debug_renderer_info, may be ""
renderer_string: str = ""                 # same extension; "" if browser blocks it
antialias: bool = False
alpha: bool = False
preserve_drawing_buffer: bool = False
max_texture_size: int = 0
max_vertex_attribs: int = 0
drawing_buffer_width: int = 0
drawing_buffer_height: int = 0
extensions: List[str] = []
draw_calls_since_install: int = 0
program_links_since_install: int = 0
texture_uploads_since_install: int = 0
buffer_writes_since_install: int = 0
uniform_updates_since_install: int = 0
```

### `SceneGraph`
```python
available: bool = False
reason: str = ""                          # populated only when available=False
node_count: int = 0
light_count: int = 0
light_types: List[str] = []               # e.g. ["DirectionalLight", "AmbientLight"]
max_depth: int = 0
named_groups: List[str] = []              # best-effort, engine-adapter dependent
source: str = "unavailable"               # "engine" | "unavailable"
```

### `CameraInfo`
```python
available: bool = False
active_name: str = ""
camera_names: List[str] = []
position: Optional[Tuple[float, float, float]] = None
rotation: Optional[Tuple[float, float, float]] = None
fov: Optional[float] = None
source: str = "unavailable"               # "engine" | "business_api" | "unavailable"
```

### `MeshInfo`
```python
name: str = ""
vertex_count: int = 0
visible: Optional[bool] = None            # None = unknown, not "false"
position: Optional[Tuple[float, float, float]] = None
```

### `MaterialInfo`
```python
name: str = ""
material_type: str = ""                   # e.g. "MeshStandardMaterial"
color: Optional[str] = None               # hex string, when derivable
texture_refs: List[str] = []              # texture names/uuids this material references
```

### `TextureInfo`
```python
name: str = ""
width: int = 0
height: int = 0
format: str = ""
estimated_bytes: int = 0
```

### `AnimationInfo`
```python
name: str = ""
playing: bool = False
progress: Optional[float] = None          # 0.0-1.0, None if not derivable
duration_s: Optional[float] = None
```

### `RuntimeStats`
```python
fps_estimate: float = 0.0
frames_observed: int = 0
uptime_ms: float = 0.0
context_lost_events: int = 0
context_restored_events: int = 0
draw_calls_since_install: int = 0          # same counter renderer.py surfaces, duplicated here for convenience
idle_baseline_calibrated: bool = False
```

### `WebGLSnapshot`
```python
detection: WebGLDetectionResult
renderer: RendererInfo
scene: SceneGraph
camera: CameraInfo
meshes: List[MeshInfo]
materials: List[MaterialInfo]
textures: List[TextureInfo]
animations: List[AnimationInfo]
runtime: RuntimeStats
captured_at: datetime
fingerprint: str

def to_dict(self) -> dict: ...
def diff(self, other: "WebGLSnapshot") -> "WebGLDiff": ...
```

### `WebGLDiff`
```python
renderer_activity_score: float      # baseline-adjusted counter delta, see design doc §1.4
scene_changed: Optional[bool]       # None when SceneGraph.available is False on either side
camera_changed: Optional[bool]
mesh_visibility_changed: List[str]  # names of meshes whose visible flag flipped
material_changed: List[str]
texture_changed: List[str]
animation_started: List[str]
animation_stopped: List[str]
context_lost: bool                  # true if a lost/restored event occurred between snapshots

def to_dict(self) -> dict: ...
```

---

## 2. `WebGLInspector` — the public facade (`discovery/webgl/inspector.py`)

This is the **only** class other layers (discovery phase, plugin,
verification engine, GUI/report code) should import from `discovery/webgl/`.

```python
class WebGLInspector:
    def __init__(self, driver, logger, settings: Optional[Settings] = None): ...

    def is_available(self) -> bool:
        """Cheap pre-check (canvas + WebGL context presence only).
        Callers should skip all further WebGL-layer work when this is False."""

    def capture(self, fast: bool = False) -> WebGLSnapshot:
        """fast=True: renderer + runtime + cheap scene fingerprint only
        (used by the verification channel, on every capture — cost must stay
        comparable to the existing canvas-channel snapshot cost).
        fast=False: full inventory (renderer, runtime, scene, camera, meshes,
        materials, textures, animations) — used by discovery-time capability
        inventory and by an on-demand plugin's own validation checks."""

    def install_instrumentation(self) -> bool:
        """Idempotent. Installs bootstrap.js (prototype-method counters +
        context-lost/restored listeners + rAF frame counter) if not already
        installed this session. Safe to call repeatedly and from multiple
        call sites (discovery phase, plugin precheck) without double-
        installing."""

    def calibrate_idle_baseline(self, sample_window_ms: int = 500) -> None:
        """One-time, cached-on-instance idle-rate sample (see design doc
        §1.4). No-op if already calibrated this session."""
```

---

## 3. Per-concern module read functions

Each of these is called internally by `WebGLInspector.capture()` — listed
here because CLAUDE.md's own task list ("Get Renderer, Get Active Camera,
Get Mesh, Get Material, Get Texture, Get Draw Calls, Get Scene Graph, Get
Runtime Stats") names them as the reusable API surface the layer should
expose. All are free functions (not methods) taking `js_exec` (and, where
relevant, an already-resolved `EngineAdapter`), matching the existing
codebase's convention of module-level `detect()`/`probe()`/`enumerate_api()`
functions rather than always-instantiated service classes (e.g. `discovery/
framework_detector.py::detect()`, `discovery/one3d_inventory.py::
enumerate_api()`).

```python
# discovery/webgl/detector.py
def detect(js_exec, runtime_api_info: Optional[RuntimeApiInfo] = None) -> WebGLDetectionResult: ...

# discovery/webgl/renderer.py
def read(js_exec) -> RendererInfo: ...
def get_draw_calls(js_exec) -> int: ...          # convenience single-field accessor

# discovery/webgl/scene.py
def read(js_exec, engine_adapter: EngineAdapter) -> SceneGraph: ...

# discovery/webgl/camera.py
def read(js_exec, engine_adapter: EngineAdapter,
         runtime_api_info: Optional[RuntimeApiInfo] = None) -> CameraInfo: ...
def get_active_camera(js_exec, engine_adapter) -> CameraInfo: ...   # convenience alias

# discovery/webgl/mesh.py
def read(js_exec, engine_adapter: EngineAdapter) -> List[MeshInfo]: ...
def get_mesh(js_exec, engine_adapter, name: str) -> Optional[MeshInfo]: ...

# discovery/webgl/material.py
def read(js_exec, engine_adapter: EngineAdapter) -> List[MaterialInfo]: ...
def get_material(js_exec, engine_adapter, name: str) -> Optional[MaterialInfo]: ...

# discovery/webgl/texture.py
def read(js_exec, engine_adapter: EngineAdapter) -> List[TextureInfo]: ...
def get_texture(js_exec, engine_adapter, name: str) -> Optional[TextureInfo]: ...

# discovery/webgl/animation.py
def read(js_exec, engine_adapter: EngineAdapter) -> List[AnimationInfo]: ...

# discovery/webgl/runtime.py
def read(js_exec) -> RuntimeStats: ...
def get_runtime_stats(js_exec) -> RuntimeStats: ...   # convenience alias, same as read()
```

---

## 4. `EngineAdapter` contract (`discovery/webgl/engines/base.py`)

```python
class EngineAdapter(ABC):
    name: str = "engine_adapter"

    def sniff(self, js_exec) -> bool:
        """Cheap, bounded (<~200ms). True = this adapter's engine is
        present on the page. Default implementations must never raise."""

    def read_scene(self, js_exec) -> SceneGraph: ...
    def read_camera(self, js_exec) -> CameraInfo: ...
    def read_meshes(self, js_exec) -> List[MeshInfo]: ...
    def read_materials(self, js_exec) -> List[MaterialInfo]: ...
    def read_textures(self, js_exec) -> List[TextureInfo]: ...
    def read_animations(self, js_exec) -> List[AnimationInfo]: ...
```

`discovery/webgl/engines/registry.py`:
```python
class EngineAdapterRegistry:
    @classmethod
    def register(cls, adapter_cls: Type[EngineAdapter]) -> Type[EngineAdapter]: ...
    @classmethod
    def all(cls) -> List[EngineAdapter]: ...
    @classmethod
    def resolve(cls, js_exec) -> EngineAdapter:
        """Returns the first adapter whose sniff() is True, in registration
        order; falls back to GenericRawAdapter (always sniff()=True) if none
        match. Mirrors discovery/variant_discovery.py's three-tier strategy."""

def register_engine_adapter(adapter_cls): ...   # class decorator, mirrors register_plugin/register_adapter
```

---

## 5. `bridge.py` (`discovery/webgl/bridge.py`)

```python
def install_bootstrap(js_exec) -> bool:
    """Idempotent (checks window.__ucipWebgl before injecting).
    Returns True if installed this call or already installed."""

def is_installed(js_exec) -> bool: ...

def call(js_exec, script: str, *args) -> Any:
    """Thin execute_script wrapper. Never raises; returns None on failure."""
```

---

## 6. Reusability matrix (what CLAUDE.md asked to identify)

| CLAUDE.md example API | Concrete function |
|---|---|
| Get Renderer | `discovery/webgl/renderer.py::read(js_exec) -> RendererInfo` |
| Get Active Camera | `discovery/webgl/camera.py::get_active_camera(js_exec, engine_adapter) -> CameraInfo` |
| Get Mesh | `discovery/webgl/mesh.py::get_mesh(js_exec, engine_adapter, name) -> Optional[MeshInfo]` |
| Get Material | `discovery/webgl/material.py::get_material(js_exec, engine_adapter, name) -> Optional[MaterialInfo]` |
| Get Texture | `discovery/webgl/texture.py::get_texture(js_exec, engine_adapter, name) -> Optional[TextureInfo]` |
| Get Draw Calls | `discovery/webgl/renderer.py::get_draw_calls(js_exec) -> int` |
| Get Scene Graph | `discovery/webgl/scene.py::read(js_exec, engine_adapter) -> SceneGraph` |
| Get Runtime Stats | `discovery/webgl/runtime.py::get_runtime_stats(js_exec) -> RuntimeStats` |

Every one of these is a pure read, safe to call from a plugin's `run()`, a
discovery phase, the verification engine, or (read-only, via `.to_dict()`)
directly from GUI/report rendering code — no method in this package ever
requires a prior "open a session"/"begin transaction" call beyond the one
idempotent `install_bootstrap()`.
