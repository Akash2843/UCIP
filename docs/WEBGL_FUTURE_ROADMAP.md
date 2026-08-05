# WebGL Runtime Layer — Future Roadmap (Phase 1: Research + Design Only)

**Status:** Reference — forward-looking roadmap notes; some described work (a Mobile Runtime Layer) was subsequently built and then fully removed (Desktop-only architecture decision, 2026-07-24). See `docs/PROJECT_STATUS_FINAL.md` for current status before relying on this for planning.

**Baseline Freeze (2026-07-21):** see `docs/PROJECT_STATUS_FINAL.md` for
the current, authoritative project state — Runtime Discovery, Runtime
Instrumentation, WebGL Validation Layer, FOVE Integration, and AI Assisted
Validation are all now production-stable. The ideas below remain future,
out-of-scope roadmap items. (A "Mobile Runtime Layer" was tracked here at
one point; it was built, then fully removed on 2026-07-24 per an explicit
architecture decision to keep UCIP Desktop-only — no longer a roadmap
item. Production Freeze V2 is still tracked on the live roadmap.)

**Status:** Research/architecture only. Everything in this document is
explicitly out of scope for the initial implementation described in
`WEBGL_INTEGRATION_PLAN.md` §9 — it exists to record ideas that arose during
this research phase so they are not lost, per this project's own rule ("If
implementation ideas arise, document them but DO NOT implement them").
Nothing here is scheduled or committed.

---

## 1. Validations that become possible, and their maturity order

Restating and expanding on `WEBGL_LAYER_ARCHITECTURE.md`'s per-module
"Framework interaction" notes, grouped by how much of the layer they depend
on:

| Validation | Depends on | Maturity |
|---|---|---|
| **Renderer Validation** (context healthy, no unexpected context loss, capability limits sane) | Passive introspection only (rollout step 1) | Available earliest |
| **Performance Validation** (FPS/draw-calls within bounds, no runaway growth) | Active instrumentation (rollout step 2) | Early |
| **Memory Validation** (geometry/texture/program counts don't grow unbounded across repeated variant switches — leak detection) | Active instrumentation, multi-capture over a session | Early-mid |
| **Visibility Validation** (expected objects actually visible/on-camera, not occluded/culled) | Engine-native adapter (`MeshInfo.visible`) | Mid (engine-dependent) |
| **Camera Validation** (camera actually moved on a view-switch action) | `camera.py` + either an engine adapter or a parsed business-API blob | Mid |
| **Mesh Validation** (door/hood/accessory sub-mesh visibility or transform actually changed) | Engine-native adapter | Mid-late (richest payoff, most engine-dependent) |
| **Material Validation** (color swap actually changed the material, not just a DOM swatch) | Engine-native adapter | Mid-late |
| **Texture Validation** (expected texture loaded, no broken/placeholder texture) | Engine-native adapter | Mid-late |
| **Animation Validation** (expected animation actually plays over time) | Engine-native adapter | Mid-late |

This ordering is a direct consequence of §4 in `WEBGL_RUNTIME_DESIGN.md`:
Renderer/Performance/Memory validations work identically regardless of 3D
engine (the "universal floor"); Mesh/Material/Texture/Animation validations
depend on an engine adapter actually recognizing the site's 3D framework, so
their real-world coverage will vary per OEM until enough adapters exist —
this should be tracked honestly (a per-run "engine recognized: yes/no" field
already exists in `WebGLDetectionResult`) rather than presented as uniformly
available.

---

## 2. Engine adapter coverage expansion

Only two engine adapters are proposed for initial scope
(`threejs_adapter.py`, `babylon_adapter.py`) because those are the two
findable, named 3D-web-engine globals worth checking first (Three.js is
confirmed the vendor family behind the existing ONE3D integration; Babylon.js
is the other dominant general-purpose WebGL framework). Future candidates,
to be added only when a real site is found using them (per CLAUDE.md's "use
multiple public configurators to strengthen the Universal Engine... never
introduce assumptions" — an adapter should never be written speculatively
for an engine no observed site actually uses):

- **PlayCanvas** (`window.pc`) — used by some interactive product
  configurators.
- **Babylon.js NME/glTF-heavy pipelines** — may need texture/material
  introspection refinement beyond the base adapter if observed sites lean
  heavily on `PBRMaterial` node graphs rather than simple `StandardMaterial`.
- **Custom/hand-rolled WebGL (no framework)** — already covered today by
  `generic_raw_adapter.py`'s guaranteed fallback; future work here would be
  about *improving* the generic adapter's instrumentation-derived signal
  quality (e.g. clustering draw calls by shader program to approximate a
  "material count" even without named materials), not adding a new adapter
  class.
- **WebGPU** — out of scope entirely for this design (a fundamentally
  different API, `GPUDevice`/`GPUCommandEncoder` rather than
  `WebGLRenderingContext`); worth a dedicated future research phase of its
  own if/when a target configurator migrates to it, not an extension of this
  layer's `WebGLRenderingContext.prototype` instrumentation technique.

---

## 3. Early script injection (closing the timing gap from the design doc)

`WEBGL_RUNTIME_DESIGN.md` §5 documents a real, accepted gap: instrumentation
installed via the existing post-navigation `execute_script()` convention
misses draw calls issued during the page's initial load burst and misses a
context that's destroyed/recreated before the first script call lands.

**Future enhancement:** adopt Selenium 4's `driver.execute_cdp_cmd("Page.
addScriptToEvaluateOnNewDocument", {"source": bootstrap_js})` (Chrome
DevTools Protocol, already reachable through the existing `webdriver.Chrome`
instance with no new dependency) so `bootstrap.js` runs before any of the
page's own scripts, guaranteeing complete draw-call/texture/program counts
from the very first frame. This is deliberately deferred rather than
proposed for initial implementation because:

- It changes *when* JS first executes relative to navigation for every
  session where the flag is on — a genuinely different risk profile than
  every other change in this design (which are all "call `execute_script()`
  a bit differently, after the page is already interactive").
- `runner/browser_manager.py` currently owns all Chrome-session
  construction; wiring a CDP pre-navigation script hook would be the first
  use of `execute_cdp_cmd` anywhere in the codebase (confirmed absent by the
  research behind this document) and deserves its own small, focused design/
  validation cycle rather than being bundled into the first WebGL Runtime
  Layer increment.

---

## 4. Dynamic Expected-Outcome generation for WebGL capabilities

`discovery/runtime_api/test_generator.py` already demonstrates the pattern
this layer would eventually want: instead of a static `EXPECTED_OUTCOMES`
table row per kind, generate `ExpectedOutcomeEntry` records per-site from
whatever the discovery-time `WebGLSnapshot` actually found (e.g. "N meshes
discovered → each expected to report a visibility state; if any toggle
component's target mesh can be identified by name-proximity, an
`aggregate n_way_distinctness` claim becomes checkable across all N"). Not
designed in this document because the name-proximity matching between a DOM
toggle component and a specific `MeshInfo.name` is a nontrivial discovery
problem in its own right (mesh names are frequently non-human-readable
internal identifiers, not "LeftDoor") — flagged here as a real, promising,
but unsolved future research question rather than sketched prematurely.

---

## 5. GUI evolution

Initial scope (§ integration plan §6) adds one `RightPanel` section. Future,
larger GUI investment, consistent with CLAUDE.md's own "GUI needs a redesign"
ambition and its named suggested sections (Blueprint Summary, Capability
Matrix, Runtime API Inventory, etc. — none of which exist as dedicated pages
today per the GUI research behind this document, only as `RightPanel`
subsections):

- A dedicated **"3D Runtime" page** (mirroring the eventual dedicated pages
  CLAUDE.md envisions for Capability Matrix/Runtime API Inventory) rather
  than a `RightPanel` subsection, once there is enough data (scene graph
  tree view, live FPS/draw-call sparkline reusing this codebase's existing
  `TimelinePanel`-style real-timestamp-driven rendering discipline, a
  material/texture gallery) to justify a full page rather than a
  collapsible summary.
- A **live 3D scene-graph tree widget** — genuinely new GUI capability (the
  existing GUI has no tree-view widget precedent today; would need its own
  small design pass, likely a `CTkScrollableFrame`-based indented list
  rather than a canvas-drawn tree, to stay consistent with the existing
  CustomTkinter-first widget strategy documented in the GUI research).
- **Screenshot/visual-diff correlation** — pairing a `WebGLDiff` with the
  existing `_save_failure_artifacts()` screenshot mechanism so a WebGL-scene
  "changed" verdict has a human-checkable visual alongside it, closing the
  gap between "the counters say something changed" and "here's what it
  looked like."

None of this is proposed for the initial rollout — it is recorded so a
future GUI redesign phase (which CLAUDE.md already calls for, independent of
this layer) has a ready-made list of WebGL-specific requirements to fold in
rather than rediscovering them.

---

## 6. Desktop / Mobile / OEM maturity path

Restating `WEBGL_INTEGRATION_PLAN.md` §8's architecture with an explicit
maturity path:

1. **Today's proposed design** already works identically on desktop and
   mobile Chrome sessions (same standard GL APIs) and already degrades
   honestly (never silently) on an unrecognized OEM engine via
   `generic_raw_adapter.py`.
2. **Near-future:** as real (not hypothetical) MG/Hyundai/Kia/Toyota sites
   are studied per CLAUDE.md's "real-world validation" mandate, each site's
   actual 3D engine gets classified as one of: already covered by
   `threejs_adapter`/`babylon_adapter` (zero new code), a new named engine
   worth its own adapter (§2 above), or unrecognized/custom (already
   covered by `generic_raw_adapter`, no new code needed — just confirms the
   floor holds).
3. **Longer-term:** if mobile-specific WebGL behavior differences turn out
   to be more than value-level (e.g. a mobile browser exposing a materially
   different extension set that changes what `renderer.py` can report), that
   would surface as an honest `RendererInfo.extensions` difference in real
   data, not as a code branch — the design's commitment to "report what was
   observed, never assume" means such differences become visible in the
   data itself rather than requiring new platform-detection logic.

---

## 7. Explicit non-goals (recorded so they are not silently revisited later)

- **Full WebGL frame capture / GPU command replay** (Spector.js-equivalent
  depth) — far beyond what any validation use case in this project needs;
  the counter-based instrumentation (design doc §1.2) is deliberately a
  much lighter-weight technique chosen specifically because it answers "did
  meaningful activity happen" without the cost/complexity of full command
  buffer capture.
- **WebGPU support** — separate API family, separate future research phase
  if ever needed (§2).
- **Mutating/driving the 3D scene from this layer** (e.g. forcing a camera
  move or mesh visibility change directly via GL/engine calls, bypassing the
  site's own UI) — this layer is strictly observational by design, matching
  every existing discovery/verification primitive in this codebase (`utils/
  waits.py`, `discovery/verification.py`, `discovery/one3d_inventory.py`).
  Any future "drive the scene directly" capability would be a fundamentally
  different kind of tool (closer to a debugging/authoring tool than a
  validation layer) and is explicitly not something this design anticipates
  building toward.
