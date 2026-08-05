# WebGL Runtime Layer — Architecture (Phase 1: Research + Design Only)

**Status:** Current reference — part of the WebGL Runtime Layer's Baseline Freeze (2026-07-21), production-stable.

**Baseline Freeze (2026-07-21):** the WebGL Runtime Layer this Phase 1
document sketched was subsequently implemented, validated, integrated with
FOVE, and confirmed production-stable — see `docs/PROJECT_STATUS_FINAL.md`
for the current, authoritative project state. This document is preserved
unchanged below as the original research record.

**Status:** Research/architecture only. Nothing described in this document has been
implemented. No production code was modified to produce it. This is one of five
companion documents; see `WEBGL_RUNTIME_DESIGN.md` (deep technical design),
`WEBGL_API_REFERENCE.md` (public API surface), `WEBGL_INTEGRATION_PLAN.md`
(how it wires into the existing framework), `WEBGL_FUTURE_ROADMAP.md` (what comes
after Phase 1).

**Non-negotiable boundary respected:** every integration point named in this
document is additive (new file, new optional dataclass field defaulting to
`None`/off, new registry entry). Nothing here edits MSIL/NEXA logic
(`adapters/msil_nexa_adapter.py`, `pages/*`, `pattern_library.py`,
`validators/one3d_api_validator.py`), and nothing here is required to be enabled
for MSIL/NEXA runs to keep working exactly as they do today.

---

## 1. Where this fits in the existing framework

The current codebase already has two precedents this layer directly extends
rather than replaces:

- **`discovery/runtime_api/`** — generalized (post-"Phase 3") detection +
  prototype-walk inventory of a site's exposed **business-logic JS API**
  (`toggleDoors`, `changeColor`, `getVariantList`, …). It answers *"what
  control surface did the site expose?"*
- **`discovery/verification.py`** — a multi-channel evidence model
  (`CHANNEL_WEIGHTS`: `api_state, text, aria, canvas, dom_shape, url,
  resources, mutations`) that answers *"did the page's observable state
  actually change?"* Its `canvas` channel already attempts WebGL awareness
  (an 8×8 `readPixels` sample layered on a `toDataURL()` length check — see
  `discovery/verification.py:149-170`) but is **deliberately weighted below
  `CONFIRM_WEIGHT` (0.5 < 0.6)** because the framework's own designers already
  know it is unreliable without `preserveDrawingBuffer`. This is recorded
  institutional knowledge, not a guess — see `engines/functional_outcome/
  oracles/self_consistency.py`'s `_relevant_channels()` mechanism, which exists
  specifically to route around this blind channel per-capability.

The WebGL Runtime Layer is the **third leg of the same stool**: it answers
*"what is actually happening inside the 3D rendering engine itself?"* —
renderer, scene graph, camera, meshes, materials, textures, animations, and
runtime stats — as a first-class, engine-agnostic discovery + verification
surface, instead of proxying 3D state through DOM/canvas signals that were
never designed to carry it.

It is not a fourth, parallel pipeline. It plugs into the **same three seams**
`discovery/runtime_api/` already uses:

| Seam | `discovery/runtime_api/` today | WebGL Runtime Layer (new) |
|---|---|---|
| Discovery | `one3d_prober.py` + `one3d_inventory.py` → `RuntimeApiInfo` on `WebsiteBlueprint` | `discovery/webgl/` → new `WebGLSnapshot` on `WebsiteBlueprint` |
| Execution | `plugins/validators/runtime_api.py` (kind `runtime_api`) | `plugins/validators/webgl.py` (new kinds, e.g. `webgl_renderer`, `webgl_scene`, `webgl_camera`, …) |
| Verification | consumed by `discovery/verification.py`'s `api_state` channel | contributes a new, high-confidence channel to the same `CHANNEL_WEIGHTS` table |

No new pipeline, no new engine-lifecycle class, no new context-passing
mechanism is required — the existing plugin registry, adapter registry, and
capability engine are sufficient extension points (confirmed by direct code
reading; see §5).

---

## 2. Recommended package location

CLAUDE.md's own sketch (`framework/webgl/...`) is illustrative — this repo has
no `framework/` package. The two real candidate locations are a brand-new
top-level package (`webgl/`, sibling to `discovery/`, `engines/`, `plugins/`)
or a subpackage of `discovery/`, sibling to the already-existing
`discovery/runtime_api/`.

**Recommendation: `discovery/webgl/`.** Reasoning:

- It is a **discovery concern first** — before anything can be validated, the
  layer must *find* the rendering context, identify the engine (if any), and
  build an inventory. That is exactly `discovery/runtime_api/`'s job, one
  level up in abstraction (JS object surface vs. GL rendering surface).
- It keeps the "Where improvement effort is allowed" boundary crisp: CLAUDE.md
  explicitly names **Universal Discovery** and **Runtime API Discovery** as
  allowed improvement areas. Filing this under `discovery/` makes that
  classification self-evident from the path alone.
- A brand-new top-level package would duplicate a shape (`detector.py`,
  `inventory`-like object, plugin wrapper in `plugins/validators/`) that
  already exists one directory up, for no benefit — the codebase's own
  precedent argues against introducing a second, parallel "top-level engine
  package" pattern when a subpackage already does the job for the nearest
  analogous feature.

```
discovery/
    runtime_api/                 (existing — business-logic JS API)
        detector.py
        test_generator.py
        ...
    webgl/                       (NEW — this proposal)
        __init__.py
        bridge.py
        detector.py
        snapshot.py
        renderer.py
        scene.py
        camera.py
        mesh.py
        material.py
        texture.py
        animation.py
        runtime.py
        inspector.py
        engines/
            __init__.py
            base.py
            registry.py
            threejs_adapter.py
            babylon_adapter.py
            generic_raw_adapter.py
        js/
            bootstrap.js
            renderer.js
            scene_threejs.js
            scene_babylon.js
            scene_generic.js
            camera.js
            mesh.js
            material.js
            texture.js
            animation.js
            runtime.js
```

This is CLAUDE.md's example list (`renderer.py, runtime.py, scene.py,
camera.py, mesh.py, material.py, texture.py, animation.py, inspector.py, js/`)
verbatim, plus three additions justified below (§3), plus an `engines/`
sub-registry justified in §4.

---

## 3. Component-by-component design

For each module: Purpose, Responsibilities, Public API (signatures only —
no implementation), Dependencies, Interaction with the existing framework.

### 3.1 `bridge.py` — *addition beyond the example list*

**Why this exists (a real gap, not speculative):** research confirmed there is
**no canonical JS-execution module** anywhere in the codebase today. Every one
of `discovery/verification.py`, `discovery/behavioral_probe.py`,
`utils/waits.py`, `discovery/runtime_api/detector.py`, and six `diagnostics/
capture/*.py` files independently owns its own JS string constant(s) and its
own `execute_script()` + try/except. That convention is tolerable for small,
one-shot probes. A WebGL layer that needs (a) idempotent one-time
instrumentation bootstrap, (b) many small, frequent typed calls, and (c)
consistent script-timeout handling is exactly the case that convention starts
to strain — duplicating the bootstrap-idempotency logic (`if
(!window.__ucipWebgl) {...}`, mirroring `discovery/verification.py`'s existing
`_INSTALL_JS` guard) across 9 sibling modules would be the first real
violation of DRY this layer would otherwise commit.

- **Purpose:** the single point every other module in `discovery/webgl/` calls
  through to execute JavaScript in the browser.
- **Responsibilities:** run a script and return its value, never raise; track
  whether the one-time bootstrap (`bootstrap.js`) has been installed this
  session (mirrors the existing `verified_getters` cache-on-inventory-object
  pattern from `discovery/one3d_inventory.py`); apply `driver.
  set_script_timeout()` consistently (mirrors `discovery/verification.py`'s
  existing per-call timeout discipline).
- **Public API:**
  - `install_bootstrap(js_exec) -> bool` — idempotent; injects `bootstrap.js`
    once per session.
  - `call(js_exec, script: str, *args) -> Any` — thin wrapper, safe default
    `None` on failure.
  - `is_installed() -> bool`
- **Dependencies:** none inside `discovery/webgl/`; consumed by every other
  module in the package.
- **Framework interaction:** follows the exact "never raise, return a safe
  default" convention already dominant across `utils/waits.py`, `discovery/
  verification.py`, and `discovery/one3d_inventory.py` — no new error-handling
  philosophy introduced.

### 3.2 `detector.py`

- **Purpose:** answer "is there a WebGL rendering surface here, and if so,
  what engine (if any) is driving it?" — the WebGL-layer equivalent of
  `discovery/runtime_api/detector.py`.
- **Responsibilities:** canvas + WebGL-context presence (reusing the exact
  check already at `discovery/framework_detector.py:61-69`, not
  reimplementing it); known-engine fingerprinting (`window.THREE`,
  `window.BABYLON`, `window.pc` for PlayCanvas, or a reachable scene/renderer
  object hanging off the site's own already-discovered business API — see
  `RuntimeApiInfo.inventory` from `discovery/one3d_inventory.py`, which may
  expose a `getScene()`/`getRenderer()`-shaped getter worth trying, gated the
  same inventory-first way `one3d_prober.py` already gates its seed getters);
  never assumes an engine — absence of a fingerprint is a valid, reported
  outcome (`engine = "unknown"`), not an error.
- **Public API:**
  - `detect(js_exec) -> WebGLDetectionResult` — `{present: bool, canvas_count:
    int, webgl_canvas_count: int, engine: str, engine_confidence: float,
    context_type: "webgl"|"webgl2"|None}`.
- **Dependencies:** `bridge.py`; reads (never mutates) `RuntimeApiInfo` if
  passed in, for the inventory-gated engine-handle guess.
- **Framework interaction:** consumed by the new `webgl_introspection`
  discovery phase (§ integration plan); does not import anything from
  `pages/`, `validators/`, or `adapters/` — mirrors `discovery/runtime_api/
  detector.py`'s existing independence from the legacy layer.

### 3.3 `engines/` — engine-adapter registry *(addition beyond the example list)*

**Why this exists:** CLAUDE.md's mandate is explicit — "Never assume... vehicle
features, or manufacturer behaviour... Everything must be discovered
dynamically" and the OEM list (MSIL, MG, Hyundai, Kia, Toyota, future OEMs)
guarantees different 3D engines under the hood (some already-observed
configurators are Three.js-based; nothing guarantees the next one is). The
existing codebase already solved this exact problem once, for configurator
*conventions* — `adapters/registry.py` + `adapters/base.py`'s `sniff() →
bool` bounded-cost gate. The WebGL layer needs the identical pattern one
layer down, for 3D *engines* instead of configurator UIs, rather than
hardcoding Three.js-shaped assumptions into `scene.py`/`mesh.py`/`material.py`
directly (which would silently reproduce the exact mistake the
`ARCHITECTURE_AUDIT.md` W1/L9 findings already catalogued for the picker
contract).

- **`engines/base.py`** — `EngineAdapter(ABC)`: `name: str`, `sniff(js_exec) ->
  bool` (cheap, bounded, mirrors `ConfiguratorAdapter.sniff`), `read_scene
  (js_exec) -> SceneGraph`, `read_camera(js_exec) -> CameraInfo`,
  `read_meshes(js_exec) -> List[MeshInfo]`, `read_materials(js_exec) ->
  List[MaterialInfo]`, `read_textures(js_exec) -> List[TextureInfo]`,
  `read_animations(js_exec) -> List[AnimationInfo]`. Every method has a
  documented "return empty / unknown, never raise" contract — an adapter that
  can only answer some questions (e.g. it can find the scene graph but not
  named cameras) returns partial data, not a fabricated value.
- **`engines/registry.py`** — `EngineAdapterRegistry`: `register(cls)`,
  `all() -> List[EngineAdapter]`, mirrors `adapters/registry.py` verbatim
  (same self-registration decorator shape: `@register_engine_adapter`).
- **`engines/threejs_adapter.py`** — sniffs `typeof THREE !== 'undefined'`
  (or a reachable scene/renderer handle discovered via `detector.py`); when
  present, walks the real `THREE.Scene` graph (`.traverse()`,
  `.isMesh`/`.isLight`/`.isCamera`, `geometry.attributes.position.count`,
  `material.type`, `material.map`, `AnimationMixer._actions`) for **rich,
  typed** introspection.
- **`engines/babylon_adapter.py`** — same shape for `window.BABYLON`.
- **`engines/generic_raw_adapter.py`** — the **always-available fallback**:
  no engine assumptions at all, answers only from raw `WebGLRenderingContext`
  state (extensions, parameters, instrumented draw-call/program/texture
  counters — see `WEBGL_RUNTIME_DESIGN.md` §2 for exactly what this can and
  cannot answer). This adapter's `sniff()` always returns `True` — it is the
  guaranteed last resort so a totally custom/unknown WebGL renderer still
  gets Renderer/Runtime-level validation instead of "Unknown Interactive
  Component" silence.
- **Dependencies:** `bridge.py`, `snapshot.py`'s per-concern dataclasses.
- **Framework interaction:** `inspector.py` (§3.11) is the only caller; picks
  the first adapter whose `sniff()` returns `True`, tries the next on
  exception, falls back to `generic_raw_adapter` if none match — the exact
  three-tier "known convention → generic heuristic → certain fallback"
  strategy `discovery/variant_discovery.py` already uses for pickers.

### 3.4 `renderer.py`

- **Purpose:** identify and characterize the WebGL rendering context itself
  (engine-independent — works even when `engines/generic_raw_adapter` is the
  only match).
- **Responsibilities:** context attributes (`alpha`, `antialias`,
  `preserveDrawingBuffer`, `powerPreference`), capability limits
  (`gl.getParameter(MAX_TEXTURE_SIZE)`, `MAX_VERTEX_ATTRIBS`, …), vendor/
  renderer strings (via the `WEBGL_debug_renderer_info` extension, when the
  browser allows it), drawing-buffer size, and (via `bridge.py`'s
  instrumentation hook — see `WEBGL_RUNTIME_DESIGN.md` §2) a live draw-call /
  shader-program / buffer count since the layer was installed.
- **Public API:** `read(js_exec) -> RendererInfo` — see
  `WEBGL_API_REFERENCE.md` for the full field list.
- **Dependencies:** `bridge.py` only.
- **Framework interaction:** the one module every OEM site gets full-fidelity
  data from regardless of 3D engine, because it never depends on scene-graph
  cooperation — it talks to the browser's `WebGLRenderingContext`, which
  every WebGL page has by definition.

### 3.5 `scene.py`

- **Purpose:** scene graph shape — node count, hierarchy depth, named groups,
  light count/types.
- **Responsibilities:** delegate to the active `EngineAdapter.read_scene()`;
  when no adapter recognizes the engine, report `SceneGraph(available=False,
  reason="unknown WebGL engine — no scene graph access")` rather than
  guessing or silently omitting the section (this is the same "Unknown
  Interactive Component"-style honesty CLAUDE.md mandates for DOM discovery,
  applied to the 3D layer).
- **Public API:** `read(js_exec, engine_adapter) -> SceneGraph`.
- **Dependencies:** `engines/registry.py`, `snapshot.py`.
- **Framework interaction:** feeds `inspector.py`; the `SceneGraph.node_count`
  / `light_count` fields are also cheap, engine-independent-ish proxies (via
  `generic_raw_adapter`'s instrumented buffer/program counts) even absent a
  named engine, so the field is *never* fully blank — only its richer
  sub-fields (named hierarchy) degrade.

### 3.6 `camera.py`

- **Purpose:** active camera identity and transform; camera list (names)
  where obtainable.
- **Responsibilities:** delegate to `EngineAdapter.read_camera()`; when a
  richer source exists (e.g. the site's own business API already exposes
  `getCurrentCameraData()` — confirmed to exist today in
  `validators/one3d_api_validator.py`'s `_check_camera`, currently treated as
  an **opaque, untyped blob** — see `WEBGL_RUNTIME_DESIGN.md` §4), prefer and
  *parse* it into the typed `CameraInfo` shape instead of duplicating a
  second, independent camera-reading mechanism.
- **Public API:** `read(js_exec, engine_adapter, runtime_api_info=None) ->
  CameraInfo` — `{position: Vec3|None, rotation: Vec3|None, fov: float|None,
  active_name: str, camera_names: List[str], source: "engine"|"business_api"|
  "unavailable"}`.
- **Dependencies:** `engines/registry.py`; optionally reads (never mutates)
  `RuntimeApiInfo`.
- **Framework interaction:** this is the module that finally gives
  `RuntimeApiInfo.camera_count` (today just an `int`, per `discovery/
  blueprint.py:64`) somewhere real to point to — a **Camera Validation**
  plugin (§6 below) can confirm a camera actually moved, not just that a
  button was clicked.

### 3.7 `mesh.py`

- **Purpose:** mesh/geometry enumeration — names (where the engine exposes
  them), vertex/face counts, visibility flags.
- **Public API:** `read(js_exec, engine_adapter) -> List[MeshInfo]` —
  `{name: str, vertex_count: int, visible: bool, position: Vec3|None}`.
- **Dependencies:** `engines/registry.py`.
- **Framework interaction:** direct answer to the accessory/door/toggle
  false-pass class of bug this whole layer exists to close — a door "open"
  toggle can now be checked against "did the door sub-mesh's visibility/
  transform actually change" instead of only a DOM class flip.

### 3.8 `material.py`

- **Purpose:** material enumeration — type, color/albedo, texture
  references, per material.
- **Public API:** `read(js_exec, engine_adapter) -> List[MaterialInfo]`.
- **Dependencies:** `engines/registry.py`.
- **Framework interaction:** enables **Material Validation** — a color-swatch
  click actually changed the vehicle body material's color/texture, not just
  a DOM swatch's `active` class (directly closes the class of false positive
  the audit's W2/L2 findings already flagged for `colors`).

### 3.9 `texture.py`

- **Purpose:** texture inventory — dimensions, format, and (where derivable)
  an estimated GPU memory cost.
- **Public API:** `read(js_exec, engine_adapter) -> List[TextureInfo]`.
- **Dependencies:** `engines/registry.py`.
- **Framework interaction:** feeds **Texture Validation** and **Memory
  Validation** (leak detection across repeated variant switches within one
  session — directly serves the CLAUDE.md success criterion "Memory" under
  allowed improvement areas).

### 3.10 `animation.py`

- **Purpose:** active/available animation clips — is anything currently
  playing, what clips exist, are they progressing frame-to-frame.
- **Public API:** `read(js_exec, engine_adapter) -> List[AnimationInfo]` —
  `{name: str, playing: bool, progress: float|None}`.
- **Dependencies:** `engines/registry.py`.
- **Framework interaction:** feeds **Animation Validation** — a door-swing or
  panel-open animation actually plays over time rather than snapping (or
  never firing at all), a class of defect none of the existing channels
  (DOM/ARIA/canvas-pixel-sample) can currently distinguish.

### 3.11 `runtime.py`

- **Purpose:** aggregate, session-lifetime runtime statistics — FPS estimate,
  draw calls/frame, context-lost/restored event log, cumulative instrumented
  counters since bootstrap.
- **Responsibilities:** own the `webglcontextlost`/`webglcontextrestored`
  event listeners (installed once, by `bridge.py`'s bootstrap — mirrors
  `discovery/verification.py`'s existing `MutationObserver`-install pattern
  at `_INSTALL_JS`); expose a monotonic frame counter derived from
  `requestAnimationFrame` (a technique **confirmed absent everywhere in the
  current codebase** — see `WEBGL_RUNTIME_DESIGN.md` §1 — this module is the
  first place it would be introduced, and only inside the injected
  bootstrap, never inside Python-side polling).
- **Public API:** `read(js_exec) -> RuntimeStats` — `{fps_estimate: float,
  frames_observed: int, draw_calls_since_install: int, context_lost_events:
  int, context_restored_events: int, uptime_ms: float}`.
- **Dependencies:** `bridge.py` only (engine-independent by design — this is
  the second, alongside `renderer.py`, module that works identically on
  every OEM site regardless of 3D engine).
- **Framework interaction:** feeds **Renderer Validation** and **Performance
  Validation**; `context_lost_events > 0` is a hard signal existing
  `diagnostics/console_harvester.py` can currently only infer indirectly from
  console-log string matching (`"webglcontextlost"` — see its `WEBGL_ERROR`
  evidence kind) — this module makes it a first-class, structured field
  instead of a text-classification guess.

### 3.12 `snapshot.py` — *addition beyond the example list*

**Why this exists:** every other discovery data model in this codebase
(`Component`, `RuntimeApiInfo`, `FrameworkInfo`, `RegionMap` — all in
`discovery/blueprint.py` or their own small dataclass modules) is a plain,
serializable dataclass kept separate from the logic that produces it. A
`WebGLSnapshot` is the data **contract** three different consumers need to
agree on independently (the blueprint/report, the verification channel, and
the GUI) — keeping it in its own module (not inline inside `inspector.py`)
follows the existing `blueprint.py`-separate-from-`analyzer.py` precedent
exactly.

- **Purpose:** the single, frozen, comparable snapshot of WebGL runtime state
  at one instant — the unit that gets diffed for verification and rendered
  for reporting.
- **Public shape:**
  ```
  WebGLSnapshot:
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
      fingerprint: str        # cheap hash for equality/diff, see design doc §3
  .to_dict()
  .diff(other: WebGLSnapshot) -> WebGLDiff   # per-field changed/unchanged
  ```
- **Dependencies:** none (pure data + comparison logic).
- **Framework interaction:** this is the type that `discovery/blueprint.py`
  gains as a new optional field (`webgl: Optional[WebGLSnapshot] = None`) and
  that a new verification channel diffs (§ integration plan).

### 3.13 `inspector.py` — facade

- **Purpose:** the single public entry point every external caller
  (discovery phase, plugin, verification channel, GUI) uses — nothing outside
  `discovery/webgl/` should import any of the other 12 modules directly.
- **Responsibilities:** run `detector.py`, pick an engine adapter via
  `engines/registry.py`, call each of `renderer/scene/camera/mesh/material/
  texture/animation/runtime` (each individually try/except-guarded so one
  failing concern — e.g. a mesh enumeration that times out on a
  10,000-object scene — degrades that one field to empty/unknown instead of
  losing the whole snapshot), assemble a `WebGLSnapshot`.
- **Public API:**
  - `WebGLInspector(driver, logger, settings=None)`
  - `.capture(fast: bool = False) -> WebGLSnapshot` — `fast=True` skips the
    expensive full mesh/material/texture enumeration and returns only
    `renderer` + `runtime` + a cheap scene fingerprint (this is the mode the
    verification channel uses on every capture; the full mode is for
    discovery-time inventory and on-demand plugin validation only).
  - `.is_available() -> bool` — cheap pre-check (delegates to
    `detector.py`) so callers can skip entirely on non-WebGL sites at
    near-zero cost.
- **Dependencies:** every other module in the package.
- **Framework interaction:** this is the **one** class `discovery/analyzer.py`
  (new phase), `plugins/validators/webgl.py`, and `discovery/verification.py`
  each import — see `WEBGL_INTEGRATION_PLAN.md` for exact call sites.

### 3.14 `js/`

One `.js` file per concern (`bootstrap.js`, `renderer.js`, `scene_threejs.js`,
`scene_babylon.js`, `scene_generic.js`, `camera.js`, `mesh.js`, `material.js`,
`texture.js`, `animation.js`, `runtime.js`), loaded as string constants by
their matching Python module. This is a deliberate departure from the
existing convention of inlining JS as Python triple-quoted string constants
(used everywhere else in the codebase) — justified because this package's JS
payloads are meaningfully larger (prototype-method instrumentation, engine-
specific scene walks) than the one-liners/short snippets elsewhere, and
splitting them into real `.js` files makes them independently lintable/
testable and diffable in code review. Existing modules keep their inline-
string convention unchanged; this is a new, local convention for this package
only, not a retroactive campaign to move existing JS elsewhere.

---

## 4. Dependency graph (within the new package, and to the rest of the framework)

```
discovery/webgl/bridge.py           ← (leaf: only stdlib/selenium)
discovery/webgl/snapshot.py         ← (leaf: pure data)
discovery/webgl/engines/base.py     ← snapshot.py (types only)
discovery/webgl/engines/registry.py ← engines/base.py
discovery/webgl/engines/*_adapter.py← engines/base.py, bridge.py
discovery/webgl/detector.py         ← bridge.py
discovery/webgl/renderer.py         ← bridge.py
discovery/webgl/runtime.py          ← bridge.py
discovery/webgl/scene.py            ← engines/registry.py, snapshot.py
discovery/webgl/camera.py           ← engines/registry.py, snapshot.py
discovery/webgl/mesh.py             ← engines/registry.py, snapshot.py
discovery/webgl/material.py         ← engines/registry.py, snapshot.py
discovery/webgl/texture.py          ← engines/registry.py, snapshot.py
discovery/webgl/animation.py        ← engines/registry.py, snapshot.py
discovery/webgl/inspector.py        ← every module above

--- consumers outside the package (all additive, see integration plan) ---
discovery/blueprint.py              ← discovery/webgl/snapshot.py (type only)
discovery/pipeline.py (new phase)   ← discovery/webgl/inspector.py
discovery/verification.py           ← discovery/webgl/inspector.py (fast capture)
plugins/validators/webgl.py (new)   ← discovery/webgl/inspector.py
reports/html_reporter.py            ← discovery/webgl/snapshot.py (type only, for rendering)
reports/json_reporter.py            ← discovery/webgl/snapshot.py (type only)
gui/panels/right_panel.py           ← discovery/webgl/snapshot.py (type only, for rendering)
```

No arrow points backward into `pages/`, `validators/` (legacy), or
`adapters/msil_nexa_adapter.py` — the package has zero knowledge of MSIL/NEXA,
matching the same independence `discovery/runtime_api/` already has.

---

## 5. Extension-point honesty check

Direct code reading (not assumption) confirms:

- **A new plugin `kind`** (e.g. `webgl_renderer`, `webgl_scene`, …) requires
  **zero changes** to `runner/execution_engine.py`, `plugins/base.py`, or
  `runner/precondition_gate.py` — `PluginRegistry.plugins_for()` /
  `capability_engine.build_plan()` pick it up purely from the
  `@register_plugin` decorator and a `Component.kind` string match. This is
  the primary, load-bearing extension seam for this whole layer.
- **A new adapter-style registry inside the new package** (`engines/
  registry.py`) requires no changes to `adapters/registry.py` — it is a
  wholly separate registry, scoped to `discovery/webgl/`, following the same
  pattern rather than extending the existing one (a 3D engine and a
  configurator convention are different axes of variation and should not
  share one registry).
- **A new discovery phase** (`discovery/pipeline.py`'s phase list) is the one
  place that genuinely requires a core-file edit — confirmed there is no
  generic "register a new discovery phase" mechanism today (the phase list is
  a fixed sequence built inline in `discovery/analyzer.py::analyze()`). This
  is a small, additive, one-line insertion (append one phase call, wrapped in
  the pipeline's existing try/except/"never abort" policy) — see
  `WEBGL_INTEGRATION_PLAN.md` for the exact diff shape and why it is safe.
- **A new verification channel** similarly requires one additive entry in
  `discovery/verification.py`'s `CHANNEL_WEIGHTS` dict plus one new capture
  call inside `VerificationEngine.snapshot()` — also a small, necessary,
  core-file touch, confirmed to be the *only* place `CHANNEL_WEIGHTS` is
  defined (both `VerificationEngine` and the FOVE `self_consistency` oracle
  already import it from this one location, so one edit serves both
  consumers).

No part of this design requires touching `execution_engine.py`'s `context`
dict construction, `plugins/base.py`'s contract, or any MSIL/NEXA file.
