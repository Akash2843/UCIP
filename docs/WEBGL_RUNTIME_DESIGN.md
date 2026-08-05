# WebGL Runtime Layer — Technical Design

**Status:** Current reference — part of the WebGL Runtime Layer's Baseline Freeze (2026-07-21), production-stable.

**Baseline Freeze (2026-07-21):** every phase recorded in this document —
through FOVE Integration — is confirmed production-stable. See
`docs/PROJECT_STATUS_FINAL.md` for the current, authoritative project-wide
status; this document remains the detailed technical record for how each
phase was designed and what live evidence confirmed.

**Status:** Phase 1 (research/architecture) content below is preserved as
originally written. This section records what Phase 2 ("Runtime Inspection
Only," approved and implemented 2026-07-21) actually built and actually
found on a real site — read this first; it corrects/narrows some of the
Phase 1 speculation below where live evidence disagreed with it.

## FOVE Integration (2026-07-21) — read this first

Approved as the next roadmap item after WebGL Validation Layer, with a
tight brief: integrate into the *existing* FOVE architecture, do not
redesign it, extend the existing evidence model only, reuse
`CHANNEL_WEIGHTS`, add WebGL as one more evidence channel rather than a
parallel system. This is the phase that finally addresses the "WebGL-canvas
channel blindness" root cause `[[project_fove_reconciliation_global_validation]]`
had deliberately left open, without touching the existing `canvas` channel
at all — both now coexist as independent evidence.

### What was actually required, once the architecture was read closely

Before writing any code, `discovery/verification.py` (the channel engine),
`engines/functional_outcome/state_capture.py` (the oracle-facing capture
wrapper), `engines/functional_outcome/oracles/self_consistency.py`, and
`engines/functional_outcome/confidence.py` were read end to end. All three
downstream consumers turned out to already be fully generic over
`CHANNEL_WEIGHTS`/`NUMERIC_CHANNELS` — `state_capture.py`'s
`_ALL_CHANNELS = tuple(CHANNEL_WEIGHTS.keys())` and its `compare_channel()`
already special-cases *any* `NUMERIC_CHANNELS` member (not any specific
channel name) with the noise-floor treatment; `self_consistency.py`'s
`check_pair()`/`_relevant_channels()` iterate whatever
`compare_all_channels()` returns, with no channel enumerated by name except
the one pre-existing, structurally-justified `url` carve-out;
`confidence.py`'s `score()` operates purely on weighted `Evidence` objects
and has never known a channel name in its life.

**Consequence: the entire integration is one file.** Adding a new key to
`discovery/verification.py`'s `NUMERIC_CHANNELS` dict and populating it
inside `VerificationEngine.snapshot()` is sufficient — every downstream FOVE
consumer inherits the new channel automatically, with zero changes to
`state_capture.py`, `self_consistency.py`, `confidence.py`, `runtime_api_
crosscheck.py`, or any plugin. This is a stronger form of "reuse the
architecture" than modifying any of those files would have been: it proves
the existing generic design already anticipated exactly this kind of
extension, rather than requiring one.

### The new channel

```python
NUMERIC_CHANNELS: Dict[str, float] = {
    "resources": 0.8,
    "mutations": 0.6,
    "webgl_scene": 0.7,   # NEW
}
```

`webgl_scene`'s raw value: the reachable engine renderer's own cumulative
geometry+texture registration count (`discovery/webgl/renderer.py`'s bonus
stats — `geometries + textures_used`, Three.js's own `renderer.info.memory`
bookkeeping, read never written) — the exact same generic, engine-agnostic
read `plugins/validators/webgl.py`'s `draw_calls_observed` check already
uses via a sibling field. `VerificationEngine` gates participation with a
one-time, lazy presence check (`_ensure_webgl_checked()`, mirrors `_install
()`'s own lazy-on-first-snapshot pattern) — a page with no WebGL canvas at
all pays this cost exactly once per engine instance, then reports `None`
(unavailable, contributes nothing) on every later `snapshot()` for free,
exactly like `api_state` on a page with no runtime API. A WebGL context
that IS present but has no reachable Three.js-shaped renderer (Babylon.js,
raw WebGL, or a Three.js scene whose renderer object simply isn't
reachable via `locator.py`'s search) also degrades to unavailable — never a
fabricated 0.

**Weight — 0.7, chosen deliberately, not copied from Phase 1's original
sketch.** The original Phase 1 research (recorded in project memory)
proposed 0.9, reasoning the channel deserved to sit clearly above
`CONFIRM_WEIGHT` since it reads real engine bookkeeping rather than a blind
pixel hash. Revisited here with the benefit of everything the intervening
phases actually found: this channel has real false-positive protection
(the same idle-rate-vs-`NUMERIC_NOISE_FACTOR`/`NUMERIC_NOISE_FLOOR`
calibration already trusted for `resources`/`mutations`), but it is
BRAND NEW — never live-validated across a real before/action/after
verification cycle before this phase, only as a static snapshot (the WebGL
Validation Layer's own checks). 0.7 places it in the same weight class as
`text` — strong enough to confirm alone on real evidence, comfortably above
`CONFIRM_WEIGHT` — without asserting the higher, unproven confidence 0.9
would have implied. This is a corrected, not silently-replaced, number —
recorded here exactly like the renderer-timeout recommendation correction
earlier in this document.

### Why this doesn't regress `runtime_api_crosscheck.py`

That oracle's `_other_channels_changed()` treats *any* channel besides
`api_state` reporting `True` as corroboration that an action had some
observable effect — a real consideration, since a false "changed" reading
on the new channel could newly corroborate a mismatch that previously
wouldn't have been flagged. This is not a new category of risk:
`resources`/`mutations` already participate in that exact same corroboration
check today, protected only by the same `NUMERIC_NOISE_FLOOR`. `webgl_scene`
joins that already-accepted risk class under the identical protection,
rather than introducing a new one.

### Live idle-noise verification

Before trusting the synthetic unit-test guarantees, `webgl_scene` was
sampled live against e-vitara across a purely idle window: `calibrate()`
(two snapshots) followed by 8 more snapshots, 1.5s apart, 12 real seconds
total, no action performed at all. Result: `webgl_scene` read **67.0**
immediately after calibration and stayed **exactly 67.0 on every single one
of the 8 subsequent idle samples** — zero drift, calibrated idle rate
`0.0`. A final `assess(before, idle_after)` correctly produced
`{"channel": "webgl_scene", "changed": False, "detail": "delta=0
threshold=5"}`. This is stronger than the design merely tolerates (the
`NUMERIC_NOISE_FLOOR`/idle-rate machinery is built to absorb a nonzero
trickle) — on this real site, the geometry+texture registration count is
simply not noisy at all while idle, which is the best-case confirmation
that a real content-load event (not idle churn) is what will ever move this
channel. Mirrors the exact empirical-first discipline this whole document
already used for the renderer-timeout and instance-vs-prototype-shadowing
findings.

### What this phase deliberately did not do

- Did not touch `canvas` (weight, JS, or behavior) — both channels are
  independent evidence now, exactly as CHANNEL_WEIGHTS already treats every
  other pair of channels.
- Did not touch `state_capture.py`, `self_consistency.py`, `confidence.py`,
  `runtime_api_crosscheck.py`, `target_match.py`, or any plugin — all
  inherit the new channel through their existing generic designs.
- Did not install Runtime Instrumentation — `webgl_scene` reads only
  `discovery/webgl/renderer.py`'s passive discovery, the same call
  `plugins/validators/webgl.py` already makes.
- Did not change `CONFIRM_WEIGHT`, `REJECT_MIN_OBSERVATION`,
  `NUMERIC_NOISE_FACTOR`, or `NUMERIC_NOISE_FLOOR` — the new channel is
  governed by the exact same thresholds every existing channel already is.

## WebGL Validation Layer (2026-07-21) — read this first

Approved as the next roadmap item after Runtime Discovery + Runtime
Instrumentation were both marked complete ("WebGL Validation Layer" —
listed as a distinct item from "FOVE Integration" on the user's own
roadmap checklist). This is the first phase that turns WebGL Runtime Layer
observations into PASS/WARNING/FAIL/SKIP verdicts a real validation run
actually reports — but it deliberately stops short of FOVE: it is a
self-contained plugin, not yet wired into `discovery/verification.py`'s
`CHANNEL_WEIGHTS` or the self-consistency oracle. That remains the next,
separately-approved phase.

### What was built

Two additive changes, both outside `discovery/webgl/` itself (the first
callers of this package from elsewhere in the codebase):

1. **`discovery/component_classifier.py`** — `classify()` now calls
   `discovery.webgl.detector.detect()` directly (the same cheap synchronous
   probe `WebGLInspector.is_available()` already uses) and, only when a
   live WebGL context is actually confirmed present, appends a
   `Component(kind="webgl_runtime", source="runtime", ...)`. Evidence-gated
   exactly like the existing `runtime_api` injection a few lines above it
   in the same function — never assumed present just because `one3d` or
   another framework signal fired. On a page with no WebGL canvas, nothing
   changes: the probe returns `present=False` and no component is added.

2. **`plugins/validators/webgl.py`** — a new `WebGLRuntimePlugin`
   (`kinds = ["webgl_runtime"]`), registered through the existing plugin
   registry exactly like every other validator (`plugins/__init__.py`'s
   import list gained one entry). Its `run()` calls
   `WebGLInspector.capture(sample_fps=False)` — passive discovery only,
   the FPS async round trip skipped since this plugin doesn't need it —
   and maps the snapshot to six checks:

   | Check | PASS | WARNING | FAIL | SKIP |
   |---|---|---|---|---|
   | `webgl_context` | context still present | — | context vanished since discovery | — |
   | `context_not_lost` | `gl.isContextLost()` false | — | `gl.isContextLost()` true | lost-state unreadable |
   | `renderer_reachable` | renderer info read | renderer unreadable despite a live context | — | — |
   | `scene_graph_reachable` | scene graph found | — | — | scene not reachable (engine/locator limitation, not a defect) |
   | `meshes_present` | scene reachable, ≥1 mesh | scene reachable, 0 meshes | — | scene (or mesh read) not reachable |
   | `draw_calls_observed` | renderer reports >0 draw calls | renderer reports exactly 0 | — | draw-call count unavailable (no Three.js `renderer.info` reachable) |

   No check ever reports FAIL from an *inability to discover* something —
   only from a specific, positively-observed problem (context gone, context
   lost). Everything else degrades to SKIP with a named reason, per False
   Pass Prevention. `meshes_present`/`draw_calls_observed` are judged only
   when their prerequisite (`scene_graph_reachable` / a reachable renderer
   stats source) was itself reachable — an unreachable scene graph says
   nothing about whether it "should" contain meshes.

### Why these six checks and not more

Deliberately narrow: each check measures something this layer has *actual
evidence* for, with no per-scene judgment call it has no vocabulary to make
(no assumption about how many meshes/materials/textures a "correct" scene
should have — that would be exactly the kind of OEM-specific/site-specific
assumption CLAUDE.md's Universal Discovery principle forbids). `draw_calls_
observed` was included specifically because it is the closest thing this
layer has to "is this canvas actually rendering anything" — the single
most common real-world 3D-configurator failure mode (a blank canvas) — but
it stays a WARNING, never a FAIL, because a single frame's zero-draw-call
reading is not strong enough evidence on its own to call it a confirmed
defect.

### Live validation

`tools/webgl_validate.py` (new, mirrors `tools/webgl_inspect.py`'s zero-
footprint conventions — writes only to `webgl_debug/`, never `reports/` or
`logs/`) run against the real e-vitara site: `component_classifier.classify()`
found exactly 15 components including exactly one `webgl_runtime` (the
other 14 — `accessories`, `colors`, `dom_baseline`, `doors`, `environment`,
`hotspots`, `interior`, `lights`, `orvm`, `tabs`, `variants`, `videos`,
`wheels`, `windows` — unchanged from before this phase), and
`WebGLRuntimePlugin` produced all six checks as PASS: 1 canvas/threejs
engine, context not lost, `webgl2` renderer reachable, a 14-node scene
graph, 12 meshes, 567 draw calls on the sampled frame. Evidence in
`webgl_debug/webgl_validation_layer.json`.

### What this phase deliberately did not do

- No FOVE/`discovery/verification.py` wiring — these checks are not yet a
  self-consistency oracle input.
- No Runtime Instrumentation installed by this plugin — `run()` calls only
  `capture()` (passive), never `install_instrumentation()` (verified by a
  dedicated unit test, `test_run_never_touches_instrumentation`).
- No new discovery mechanism — reuses `discovery/webgl/detector.py` and
  `WebGLInspector.capture()` completely unchanged.

## Runtime Instrumentation (2026-07-21) — read this first

Approved after Runtime Discovery was declared complete: "Proceed to Runtime
Instrumentation... Instrument runtime only for observation... Use the
existing Runtime Discovery layer as the foundation." This is the first
phase in the whole WebGL Runtime Layer effort that installs a hook on the
live page rather than only reading existing state — see `discovery/webgl/
instrumentation.py`'s own extensive module docstring for the full design
(safety contract, what is wrapped and why, idle-baseline calibration). This
section summarizes the design decisions and, most importantly, a real bug
found and fixed during live validation, plus what it revealed.

### What was instrumented

`WebGLRenderingContext`/`WebGL2RenderingContext` methods, wrapped for
observation only (call through to the original, return its exact result
unchanged, only side effect is incrementing an in-page counter):

| Counter | Methods |
|---|---|
| `draw_calls` | `drawArrays`, `drawElements`, `drawArraysInstanced`, `drawElementsInstanced` |
| `texture_uploads` | `texImage2D`, `texSubImage2D`, `compressedTexImage2D`, `compressedTexSubImage2D` |
| `program_links` | `linkProgram` |
| `buffer_writes` | `bufferData`, `bufferSubData` |
| `uniform_updates` | the full `uniform*`/`uniformMatrix*` family (16 variants) |

Plus: `webglcontextlost`/`webglcontextrestored` event listeners (capture-
phase, document-level — catches any canvas regardless of bubbling), and a
continuous `requestAnimationFrame`-chained frame counter. This is exactly
the counter set `WEBGL_RUNTIME_DESIGN.md`'s original Phase 1 research (§1.2,
below) proposed and left unimplemented — now built.

### A real bug found and fixed during live validation: instance-level, not just prototype-level, wrapping is required

The first implementation wrapped only `WebGLRenderingContext.prototype`/
`WebGL2RenderingContext.prototype` — the standard, textbook approach (and
what §1.2's original research described). Live validation against the real
target site showed the wrap succeeding (`WebGL2RenderingContext.prototype.
drawArrays.__ucipWrapped === true`, confirmed) but the counters never
incrementing, even while the page was demonstrably rendering (cross-checked
against Three.js's own independent `renderer.info.render.calls`, which was
growing).

**Root cause, confirmed directly, not inferred:** the live `gl` context
instance already had its own instance-level `drawArrays` property —
`Object.prototype.hasOwnProperty.call(gl, 'drawArrays')` was `true`, and
its source was already a minified wrapper function. **The target site
itself already instruments its own WebGL calls** (almost certainly its own
analytics/performance monitoring, unrelated to this project). In
JavaScript, an instance's own property always shadows the same-named
property on its prototype in the lookup chain — so the prototype wrap was
genuinely, correctly installed, but structurally unreachable for this
context: every call resolved to the site's own instance-level property
first and never consulted the prototype. A direct, manual `gl.drawArrays
(gl.POINTS, 0, 0)` call from outside any Three.js code path confirmed this
precisely — the counter did not move.

**Fix — three layered mechanisms:**
1. Wrap every already-existing context's own instance properties directly
   at install time, using whatever function is *currently* resolved
   (own or inherited — doesn't matter which) as the thing to call through
   to. This is what makes the fix correct for a site that already wraps
   its own methods: it composes with the existing wrapper rather than
   bypassing it.
2. Keep the prototype-level wrap too, as a fallback.
3. Wrap `HTMLCanvasElement.prototype.getContext` itself, so any *future*
   `canvas.getContext(...)` call gets its resulting context instrumented
   immediately — before the page's own code has a chance to attach its own
   instance-level wrapper first.

### Live validation evidence (exact match, not approximate)

Re-validated after the fix, observing over a ~15s window: `frame_count`
advanced by 1, and in that same window the instrumented `draw_calls`
counter went from 0 → **43**, `uniform_updates` from 0 → **49** — and
Three.js's own independent `renderer.info.render.calls` grew by exactly
**43** in the same window (1330 → 1373). The two counts match exactly,
confirming the instrumentation now counts every real draw call with full
accuracy, not just an approximation.

### A separate, pre-existing, unrelated finding surfaced by this work

`requestAnimationFrame` fires only roughly once every ~10-14 seconds on
this specific site under headless Chrome — confirmed independently via a
raw, uninstrumented rAF test (5 requested frames did not arrive within an
8-second bound). This is not a new bug and not caused by instrumentation —
it is the same underlying condition already recorded, unresolved, as
"Finding #3" in this document's Phase 2 addendum (the bounded FPS sampler
has never gotten a real sample on this site under headless Chrome). This
phase adds independent, corroborating evidence (a persistent frame counter
failing identically to the earlier one-shot sampler) but does not resolve
it — still an open question for whoever investigates the browser/platform
specifics of rAF scheduling in this headless configuration.

### Performance impact

- **Theoretical:** each wrapped call adds one extra JS function invocation
  and a counter increment before calling through to the original —
  sub-microsecond overhead on any modern JS engine; this is the same
  technique real WebGL profiling tools (browser DevTools, Spector.js-style
  inspectors) use in production with documented negligible cost.
- **Empirical, direct:** `WebGLInspector.capture()` (which does not touch
  any instrumented method — `locator.py` only ever reads plain object
  properties, never calls `gl.draw*`/`gl.uniform*`/etc.) took 1.58-2.70s
  across every live run in this phase, consistent with the range already
  observed before instrumentation existed — no measurable regression
  attributable to instrumentation's presence.
- **Empirical, honest gap:** a direct before/after FPS comparison was
  attempted (sampling `runtime.py`'s existing bounded rAF-based FPS
  estimator immediately before and after `install_instrumentation()`) but
  was **inconclusive** — both samples returned `null`, because of the
  pre-existing rAF-throttling condition above, which affects the sampler
  identically whether instrumentation is installed or not. This is a
  measurement limitation, not evidence of impact in either direction —
  recorded honestly rather than presented as a clean result.
- **Not measured this phase:** actual GPU frame-time/render-thread impact
  under a real (non-headless, non-SwiftShader) browser with a normally-
  firing render loop, where draw calls happen dozens of times per second
  rather than once per ~14s. The theoretical case for negligible impact is
  strong (per-call overhead is orders of magnitude smaller than any single
  GPU draw command's own cost) but was not independently re-confirmed
  under those specific conditions this phase.

### Explicitly not done this phase (per the stop instruction)

No wiring into `discovery/verification.py`'s `CHANNEL_WEIGHTS`, no FOVE
integration, no plugin, no GUI, no report section. This module makes
observation possible; nothing observes it yet except the standalone
`tools/webgl_inspect.py --install-instrumentation` debug flag. See this
document's closing "Where this fits in the bigger picture" note in
`instrumentation.py`'s own docstring for what the next, separately-approved
integration phase would need to do.

## Camera + Animation Discovery completion (Phase 3A.2, 2026-07-21)

Phase 3A left two gaps: Camera and Animation still reported unavailable on
e-vitara. Approved as "Phase 3A.2 — complete the remaining Runtime
Discovery" before Runtime Instrumentation, scoped to those two facets only,
same constraints as before (generic, no hardcoded names, no OEM logic,
passive/read-only, existing locator architecture).

### Root cause of the Phase 3A gap (found before adding any new technique)

Direct review of `locator.py`'s own search logic (not a live-site guess)
turned up two real, fixable bugs in the search itself:

1. **The search stopped the instant `scene` and `renderer` were both
   found** (`bothCoreFound()`), even mid-way through enumerating a
   container object's own properties. If camera/mixer were sibling
   properties of that same container — visited immediately after scene/
   renderer in the same property-enumeration loop — the search would never
   reach them, because it returned before finishing that loop.
2. **The DOM/React-Fiber-anchored search (strategy 2) never ran at all**
   once scene+renderer were found via strategy 1 (the window-graph search),
   even though camera/mixer might only be reachable via the fiber tree.

Both are instances of the same mistake: gating continued search on "found
the two easiest things" instead of "found everything being looked for."
**Fix:** replaced `bothCoreFound()` with `allFound()` (scene *and* renderer
*and* camera *and* mixer) everywhere the search's exit/continue decision is
made — the search now keeps going, within the same overall budget, until
either everything is found or the budget runs out. The time budget was
raised 400ms → 600ms and the visit cap 4000 → 6000 to give the now-longer-
running search room, still costing nothing under SwiftShader (pure JS
traversal, zero GL calls — the actual live capture time did not change).

### New technique: generic state-store accessor detection

A second, independent hypothesis, also confirmed worth pursuing before
touching live evidence: some application state (camera/mixer included)
may live **behind a function call**, not a plain property. The most common
concrete case: **react-three-fiber's own internal store is a Zustand
store** — a widely-used, library-defined state container whose public shape
is exactly `{getState, setState, subscribe}` (or Redux's `{getState,
dispatch, subscribe}`) — and Zustand/Redux's actual state (which for
r3f holds `{gl, scene, camera, ...}`) is only reachable by *calling*
`.getState()`, never by reading a plain property. The locator's existing
property-only graph search structurally cannot see into this — a function
value fails the `typeof val === 'object'` check and is never expanded.

**Fix:** `locator.py` now duck-types any object matching the Zustand/Redux
public shape (`isStoreLike()`: `getState` + `subscribe` functions present,
plus either `setState` or `dispatch`) and, exactly once per discovered
store, calls `.getState()` — a documented, side-effect-free-by-contract
read accessor, the intended way any consumer reads a Zustand/Redux store's
current value. **No other function encountered anywhere in the search is
ever called** — this is a narrow, deliberate exception for a specific,
well-known, safe library shape, not a general "call any function found"
policy (which would be unsafe and is explicitly not what this does). The
resulting state object is fed back into the same bounded graph search.
This is still passive observation, not instrumentation: nothing is
wrapped, hooked, or left behind for the store's *future* calls — it is a
single, one-time, already-safe read, the same category of operation as
`Object.getOwnPropertyNames()` or `document.querySelectorAll()`, both
already used throughout this package.

### Live result against e-vitara (headless, same production configuration)

| Facet | Phase 3A | Phase 3A.2 |
|---|---|---|
| Camera | unavailable | **available** — 1 camera, real transform: position `(-5.40, 1.35, 7.14)`, rotation `(-0.077, -0.664, -0.048)`, fov `20` |
| Animations | unavailable | **still unavailable** (see below — a different, deeper cause, not something either fix reaches) |

Capture time: **1.58 seconds** — unchanged from Phase 3A despite the wider
budget and the extra store-detection step; the search simply wasn't using
anywhere near its allotted budget.

Camera's real `fov: 20` is itself corroborating evidence this is genuine
data, not a coincidence: a narrow ~20° field of view is a very plausible,
realistic setting for a product/hero shot of a single vehicle, not a
default/placeholder value.

**Exact attribution between the two fixes was not isolated** (i.e. which
one specifically surfaced the camera was not tested independently by
disabling one at a time) — both target the same class of problem and
shipped together; re-litigating which one gets credit was judged not worth
a second round of live-site requests.

### Animation Discovery: still unavailable — exact reason, and what instrumentation would add

Unlike Phase 3A's camera gap (a bug in the search itself), this is a
**structural** limitation, not a search-depth problem — increasing the
budget further would not change the outcome. The reasoning, stated
precisely per the request not to hand-wave this:

1. **An `AnimationMixer` is architecturally far more likely to be a pure
   closure-local variable than scene/camera/renderer are.** Every part of a
   3D app needs simultaneous access to scene+camera+renderer (the render
   loop calls `renderer.render(scene, camera)` every frame from wherever
   the render loop lives), which is exactly why those three tend to end up
   in some shared, reachable location (a store, a shared app object, module
   scope) — reachability was the *effect* of a real architectural need, not
   an accident this search exploited. A mixer has no equivalent pressure:
   only the specific code that starts/stops a specific animation needs it,
   and `mixer.update(delta)` can be called from inside the same closure
   that created it, with nothing else in the app ever needing a reference.
   There is no structural reason for an app to expose it anywhere reachable.
2. **The site's own naming (mesh names `solidAnimation`,
   `solidAnimationLight`, `solidAnimationPaint`, `solidAnimationPhysical`,
   `solidAnimationMirror` — all real, observed in this same capture) shows
   the *concept* of "animation" clearly exists in the application's own
   vocabulary** — but this is evidence of an animation *system*, not proof
   that it is built on `THREE.AnimationMixer` specifically. A mesh-swap /
   visibility-toggle animation approach (or a tweening library such as
   GSAP, driving plain position/rotation/opacity properties directly) would
   produce exactly this naming pattern with **no `AnimationMixer` object
   ever existing anywhere on the page** — in which case no search technique,
   passive or otherwise, could find one, because there would be nothing to
   find.
3. **What would be required to access it, if a mixer genuinely exists and
   is closure-scoped:** by JavaScript's own scoping rules, a value captured
   in a closure is provably unreachable from any code outside that closure
   through property access alone — there is no exception to search harder
   for. The only two techniques that *can* reach a pure closure value from
   outside are: (a) **constructor/method interception** — wrapping
   `THREE.AnimationMixer`'s constructor (or `AnimationMixer.prototype.
   clipAction`/`.update`) so that the *next* time the page's own code
   constructs or calls it, the wrapper captures a reference before/while
   returning control to the caller — this is precisely what "Runtime
   Instrumentation" (the next, still-unapproved phase) is for, and is the
   most direct, reliable fix for this specific gap; or (b) attaching to the
   page via the Chrome DevTools Protocol's `Debugger` domain to pause
   execution and inspect a paused function's closure scope directly — a
   fundamentally different, heavier technique (debugging-protocol-level,
   not `execute_script`-level) that this package has never used and that is
   arguably instrumentation-adjacent in its own right (it requires actively
   controlling program execution, not just observing state). **Neither was
   implemented this phase, per the explicit instruction not to use
   instrumentation as a workaround.**

## Improved Three.js Runtime Discovery (Phase 3A foundation step, 2026-07-21) — read this next

After the renderer reliability fix, live validation surfaced a second,
separate limitation: `scene_info()`/`camera_info()`/`mesh_info()`/
`material_info()`/`texture_info()`/`animation_info()` all reported
`unavailable` on e-vitara, because Phase 2's discovery scanned only
`window`'s own top-level properties (150ms budget) for a Three.js-shaped
object — and production configurators keep their live `Scene`/`Camera`/
`Renderer` instances private, never as bare `window` properties (only the
`THREE` *library* namespace was ever reachable that way). Approved as one
more foundation step before Runtime Instrumentation, scoped explicitly to
"improve Three.js runtime discovery... do not hardcode object names... do
not start Runtime Instrumentation yet."

### New module: `discovery/webgl/locator.py`

Replaces the six independent narrow scans with **one shared, three-strategy
search**, consolidated into a single JS round trip that also extracts every
facet (scene/camera/meshes/materials/textures/animations/renderer stats) in
one pass once something is found — see the module's own extensive docstring
for full detail. Summary of the three strategies, in order:

1. **Deep window-property graph search** — a bounded (400ms wall-clock, 4000
   total object visits, depth ≤ 3, 300 properties/object) breadth-first
   search seeded by every one of `window`'s own top-level properties,
   recursing into each candidate's own properties. This subsumes Phase 2's
   shallow top-level-only scan (same idea, no longer stopping at depth 1) —
   catches a business-API-style global (whatever its name) holding engine
   instances as nested properties.
2. **DOM / React-Fiber-anchored search** — for every `<canvas>`, the common
   CRA/Next.js root containers (`#root`/`#app`/`#__next`, the exact same
   convention `discovery/framework_detector.py` already checks elsewhere in
   this codebase), and `document.body` as a last resort: walk up to 15 DOM
   ancestors for a React Fiber key (`__reactFiber$…`/
   `__reactInternalInstance$…` — React's own internal, application-agnostic
   naming convention, stable since React 16), then walk the fiber tree
   (`child`/`sibling`, each fiber's `stateNode`/`memoizedProps`/hooks'
   `memoizedState` chain) feeding every discovered object back into
   strategy 1's same bounded graph search. This is the same general
   technique React DevTools / third-party Three.js inspector browser
   extensions use to find a live scene without knowing any application-
   specific variable name.
3. **Direct anchor-element properties** — cheap, catches non-React
   integrations that attach an instance straight onto the canvas element.

**No object names are hardcoded anywhere.** Every check is structural
duck-typing against Three.js's own public instance markers (`isScene`,
`isMesh`, `isCamera`, `isLight`, `isWebGLRenderer`, `isAnimationMixer`/
`clipAction`+`_actions`) — the same convention Phase 2's narrower scans
already used, just applied more broadly. The only two other literal strings
compared are React's own fiber-key prefix and the CRA/Next.js root-container
IDs — both framework conventions already used elsewhere in this codebase,
never anything OEM- or application-specific (this module is covered by, and
passes, `tests/regression/test_manufacturer_ratchet.py`).

`scene.py`/`camera.py`/`mesh.py`/`material.py`/`texture.py`/`animation.py`
kept their exact Phase 2 public signatures (`read(js_exec) -> XSummary`) —
each is now a one-line delegation to `locator.discover(js_exec)`, extracting
its own slice. `renderer.py` gained an optional `_locator_result` parameter
so `WebGLInspector.capture()` can run the locator **once** and share it
across renderer/scene/camera/mesh/material/texture/animation, rather than
each of the six facets re-running its own full search (a deliberate
efficiency win alongside the discovery-depth improvement) — standalone
calls to any individual module still run their own fresh locator search,
a documented trade-off.

### Live result against e-vitara (headless, same production configuration)

Before this change (Phase 2, renderer-fixed): renderer capability fields
populated; scene/camera/meshes/materials/textures/animations all
`unavailable`. After:

| Facet | Before | After |
|---|---|---|
| Renderer draw calls/triangles/geometries/textures/programs | unavailable | **1261 draw calls, 34,843,210 triangles, 27 geometries, 40 textures, 48 programs** (`stats_source: threejs_renderer_info`) |
| Scene | unavailable | **available**, 33 nodes |
| Camera | unavailable | still unavailable (see limitations) |
| Meshes | unavailable | **available**, 25 meshes, real names (`solid`, `solidPaint`, `solidAnimation`, `solidMirror`, `buttons`, …), 728,773 total vertices |
| Materials | unavailable | **available**, 23 materials, real types (`MeshStandardMaterial`, `MeshPhysicalMaterial`, `MeshBasicMaterial`) |
| Textures | unavailable | **available**, 40 (via `threejs_renderer_info`) |
| Animations | unavailable | still unavailable (see limitations) |

Capture time: **1.58 seconds** — essentially unchanged from the 1.67s
post-renderer-fix baseline; the deeper search added no measurable cost
(pure JS object-graph traversal, no GL calls, so SwiftShader's known cost
driver — see `WEBGL_TIMEOUT_ANALYSIS.md` — never applies here).

### Remaining limitations (honestly reported, not silently worked around)

- **Camera still not found.** The discovered `Scene`'s own `camera_count_in_
  scene` is 0 — Three.js applications very commonly keep the active camera
  *outside* the scene graph entirely (as a sibling object passed directly to
  `renderer.render(scene, camera)`, never added as a scene child), and on
  this site no bare camera object was independently reachable via the same
  window-graph/DOM-Fiber search either. Finding it would likely require
  either a smarter targeted search (e.g. inspecting the renderer's own
  recent render-call arguments) or cooperation the site doesn't offer
  passively — flagged as a real, unsolved gap, not silently worked around.
- **Animations still not found.** Consistent with the animation.py module
  docstring's original prediction: an `AnimationMixer` is typically a pure
  closure-local variable, reachable by no passive search technique at all.
- **The found `Scene` (33 nodes, 25 meshes, 728,773 vertices) and the found
  `Renderer`'s cumulative stats (34.8M triangles rendered) are not
  obviously the same scope** — the renderer's `.info` counters are
  cumulative across everything it has ever rendered, while the located
  `Scene` object may be a partial/secondary scene (e.g. an accessory-
  preview scene) rather than the single main scene. Both are independently
  real, live objects — this is a genuine open question about *which*
  scene was found, not a fabrication; recorded honestly rather than
  presented as more coherent than the evidence supports.
- **The formal `engines/` adapter-registry class hierarchy sketched in
  Phase 1 (`WEBGL_LAYER_ARCHITECTURE.md` §3.3) is still not built** — this
  locator is a single shared mechanism with Three.js-specific duck-typing,
  not a pluggable per-engine adapter system. Babylon.js and any other
  engine remain out of scope for this step (the task was explicitly titled
  "Improve Three.js Runtime Discovery").

## Renderer reliability fix (post-Phase 2.5, 2026-07-21) — read this next

After Phase 2.5 isolated the Phase 2 renderer timeout to two specific GL
reads (`WEBGL_TIMEOUT_ANALYSIS.md`), the user approved proceeding to "the
next logical step" under my own engineering judgment, with the explicit
constraint of staying safe/isolated/modular and not over-extending scope.
The next logical step — directly derived from Phase 2.5's own findings, and
nothing beyond it — was fixing `discovery/webgl/renderer.py` itself.

**A refinement to Phase 2.5's own recommendation, found before implementing
it:** `WEBGL_PHASE3_RECOMMENDATION.md` §2 originally proposed isolating the
two slow reads with "a short, explicit timeout... so a slow read degrades
to unavailable quickly." Before building that, a one-off check (configuring
the client-side script timeout down to 0.3s and 1.0s and re-measuring) showed
wall time stayed at 27-35 seconds regardless — proving the delay is **not
preemptible**: the browser tab is genuinely blocked for the operation's own
real duration, and Selenium's script timeout only changes when Python is
told the call failed, not how long the browser actually spends on it. A
short timeout therefore cannot bound this cost. **The recommendation is
corrected here, not silently replaced** — see
`WEBGL_PHASE3_RECOMMENDATION.md`'s own added correction note.

**The actual fix:** `discovery/webgl/renderer.py::read()` gained an
`include_debug_info: bool = False` parameter. By default, it now issues
only the fast script (context attributes, size limits, extensions list,
buffer dimensions, and the cheap Three.js `renderer.info` property read —
none of these were ever implicated as slow). The two GPU vendor/renderer
identification calls (`UNMASKED_VENDOR_WEBGL`/`UNMASKED_RENDERER_WEBGL`, via
`WEBGL_debug_renderer_info`) moved into their own separate, isolated script,
only issued when a caller explicitly passes `include_debug_info=True`
(threaded through `WebGLInspector.renderer_info()` and `.capture()`) —
knowingly accepting that this specific call can still take many real
seconds under headless+SwiftShader on a complex scene, with no way to
shorten that by configuration. `tools/webgl_inspect.py` gained a matching
`--include-renderer-debug-info` CLI flag, defaulting off.

**Live re-validation against e-vitara (headless, same production
configuration Phase 2.5 tested):** `WebGLInspector.capture()`'s wall time
dropped from 46-54 seconds (Phase 2's finding) to **1.67 seconds**.
`RendererInfo.available` is now `True` with real data: `context_type:
webgl2`, `antialias: true`, `alpha: true`, `max_texture_size: 8192`,
`drawing_buffer: 3804×1872`, `extension_count: 31` (a real, full extension
list). `vendor`/`renderer_string` correctly stay `""` (not requested by
default) — exactly the intended trade-off.

**A separate, pre-existing limitation, confirmed still present (not
addressed by this fix, not a regression from it):** `scene_info()`/
`camera_info()`/`mesh_info()`/`material_info()`/`texture_info()`/
`animation_info()` still all report `available: False` on e-vitara. This is
the exact "engine-native introspection is a best-effort bonus, never
guaranteed" limitation §4 (below) already documented from Phase 1 research:
`detection.engine` correctly reports `"threejs"` (the `THREE` library
namespace is reachable at `window.THREE`), but no live `Scene`/`Camera`/
`Renderer` *instance* was found among `window`'s own top-level properties
within the 150ms scan budget — confirming production configurators
typically keep their actual scene/renderer instances private (closure-local
or nested inside their own curated business-API object, e.g. one level
inside a ONE3D-style global, not `window`'s own top-level properties). A
plausible next increment — recursing one level into already-found candidate
objects' own properties, still pure passive observation, no instrumentation
— was identified but **deliberately not implemented this turn**, to keep
this increment to the one thing Phase 2.5's evidence directly justified,
per the same incremental discipline this project has used throughout. Left
for the user to prioritize.

## Phase 2 as-built addendum (read this before the rest of this document)

Phase 2 shipped `discovery/webgl/` as a **passive-only** package — no
instrumentation, no prototype wrapping, no persistent bootstrap, no engine-
adapter registry class hierarchy (that part of §4 below and of
`WEBGL_LAYER_ARCHITECTURE.md` §3.3 remains a Phase 1 sketch, not built).
Engine-specific reading is a few inline duck-typed branches per JS snippet,
not a pluggable `EngineAdapter` registry. See `WEBGL_API_REFERENCE.md`'s new
"Phase 2 As-Built API" section for the exact, current signatures.

### Finding #1 (fixed): fixed object-count scan caps are the wrong tool

Every per-concern module that scans `window`'s own properties looking for a
reachable Three.js/Babylon.js object (renderer/scene/camera/mesh/material/
texture/animation) was originally written with a fixed cap
(`i < 2000`), mirroring the number used elsewhere in this design's Phase 1
sketch. Live validation against the real e-vitara site
(`https://www.nexaexperience.com/configurator/e-vitara`) reproduced, almost
verbatim, the exact lesson `discovery/runtime_api/detector.py` already
recorded in its own comments: a fixed object-count cap is the wrong tool,
because neither the number of `window` properties nor the cost of reading
each one is predictable in advance on a real, complex production page.
**Fix applied:** every such scan now uses a wall-clock budget
(`Date.now() - _t0 > 150` — 150ms) instead of a fixed count, checked every
iteration, so no single scan can ever run long regardless of how many
properties exist or how expensive an individual property getter turns out
to be. This is a straightforward, low-risk fix (still zero page mutation,
still a plain read-only loop) and is now live in `renderer.py`, `scene.py`,
`camera.py`, `mesh.py`, `material.py`, `texture.py`, `animation.py`.

### Finding #2 (documented, not fixed — genuine Phase 2 limitation)

Fixing the scan budget did **not** fully resolve what live validation
found. `detector.py`'s WebGL/engine detection is fast and reliable — every
live run against e-vitara correctly reported `present=true`,
`context_type=webgl2`, `engine=threejs`, `engine_confidence=0.9`, with no
timeout, every time. But `renderer.py`'s canvas/context-attribute read
(`gl.getContextAttributes()`, `gl.getParameter(MAX_TEXTURE_SIZE)`,
`gl.getSupportedExtensions()`, `gl.getExtension('WEBGL_debug_renderer_info')`
— none of which touch the window-scan code path at all) intermittently, and
increasingly across repeated back-to-back sessions in the same short
window, caused the whole script to exceed even a generously raised 45-second
script timeout — confirmed with `performance.now()`-instrumented JS that
never got a chance to return at all (the hang happens inside one of the
synchronous GL calls themselves, before the script's own `return` statement
executes).

The leading hypothesis, consistent with how WebGL is specified to behave:
synchronous parameter/extension-introspection calls on a `WebGLRenderingContext`
can force the browser to flush/synchronize its GPU (or, under headless
Chrome's `--use-gl=angle --use-angle=swiftshader` software rendering flags —
already used by this framework, see `runner/browser_manager.py` — its CPU
software rasterizer) command queue before returning. On a real, continuously
-rendering 3D configurator scene under software rendering, that
flush/synchronize can be disproportionately expensive, and the effect
appeared to compound across repeated rapid automated page loads in the same
session window (consistent with either server-side rate-limiting/bot
mitigation on the real site, or accumulating local GPU/software-render
resource pressure from successive headless Chrome launches — this research
phase did not have the isolation needed to distinguish the two, and, per
the CLAUDE.md instruction not to place undue automated load on a live public
site, further repeated live probing to isolate it further was deliberately
not pursued this phase).

**What this means concretely:** on this real site, under headless/
SwiftShader Chrome, `renderer_info()`/`scene_info()`/`camera_info()`/
`mesh_info()`/`material_info()`/`texture_info()` degraded to their honest
"unavailable" default every time this was hit — exactly the intended
behavior of every module's "never raise" contract (`WebGLInspector._safe()`
catches the Selenium `TimeoutException` the same as any other exception).
Nothing crashed, nothing fabricated data, nothing affected the production
framework. `detection()` (renderer/engine presence) and `runtime_statistics()`
's memory reading (`performance.memory`, no GL calls involved) worked
reliably every time; `context_lost` (`gl.isContextLost()` — a single, cheap,
non-parameter-introspecting GL call) also reliably returned `false`, further
supporting that it is specifically the *parameter/extension query* family of
calls that is expensive here, not GL calls in general.

**Recommended follow-up (not built this phase):** wrap each individual GL
parameter/extension call in its own short, independently bounded
async-script round trip (rather than one long synchronous script issuing
several such calls back to back) so a single slow call degrades only its
own field instead of the whole `renderer_info()` read; and/or re-validate in
headed (real-GPU, non-SwiftShader) Chrome, where this class of slowdown is
expected to not apply. See `WEBGL_PHASE2_REPORT` (delivered to the user,
not a checked-in file) for the full validation writeup.

### Finding #3: FPS sampling did not get a reading on this site

`runtime_statistics()`'s bounded `requestAnimationFrame` sample (§1.4/§1 of
this document, as designed) returned `fps_estimate: None` on every live run.
Given the GL-call slowness in Finding #2, and that the FPS sample's own
JS first has to acquire the canvas's WebGL context (the same operation
implicated above), the most likely explanation is the same underlying
cause, not a separate bug — recorded as an open question for the same
follow-up work as Finding #2, not a distinct new investigation.

---

# WebGL Runtime Layer — Technical Design (Phase 1: Research + Design Only)

**Status:** Research/architecture only. No implementation. This document goes
one level deeper than `WEBGL_LAYER_ARCHITECTURE.md`: it explains *how* each
piece would actually work at the browser/JS level, the real technical
constraints discovered by reading the existing codebase and by first-
principles WebGL/browser reasoning, and — most importantly — how this design
concretely resolves the specific, previously-documented "WebGL-canvas channel
blindness" root cause that currently blocks global FOVE reconciliation
enablement.

---

## 0. The problem this layer exists to solve, stated precisely

Prior investigation (`engines/functional_outcome/oracles/self_consistency.py`
+ live validation across three rounds, see project memory
`project_fove_reconciliation_global_validation`) found and fixed two root
causes blocking global reconciliation, then hit a third and stopped,
deliberately, pending "a dedicated design phase":

> Root cause #3 (their numbering): for single-pair comparisons on the real
> site, `text`/`aria`/`canvas`/`dom_shape` were bit-identical across a door
> toggle **and** a completely separate environment change — because all 3D
> visual state lives inside the `<canvas>` pixel buffer with zero DOM/ARIA/
> text footprint. Only `mutations` reliably differed; `resources` moved but
> under the numeric noise floor.

Confirmed independently by direct code reading for this design (see
`WEBGL_LAYER_ARCHITECTURE.md` §1 and the research behind it): the `canvas`
channel in `discovery/verification.py` (L149-170) already attempts an 8×8
`readPixels` sample and is capped at weight `0.5`, deliberately below
`CONFIRM_WEIGHT = 0.6`, specifically because the framework's own authors
already knew it could not be trusted alone. This document's job is to
replace "a canvas channel that structurally cannot confirm anything" with one
that can — without needing the page to cooperate (no `preserveDrawingBuffer`
dependency), and without needing to know which 3D engine the page uses.

---

## 1. Why pixel sampling is the wrong primary signal (and what to use instead)

### 1.1 Why `readPixels`/`toDataURL` are fundamentally unreliable here

Three independent, compounding problems, all confirmed present in the current
`_SNAPSHOT_JS` (`discovery/verification.py:149-170`):

1. **No `preserveDrawingBuffer`.** `getContext('webgl')`/`getContext
   ('webgl2')` in the existing probe does not request this attribute, and —
   critically — **cannot retroactively add it**: WebGL grants exactly one
   context per canvas, with whatever attributes were requested on the *first*
   `getContext()` call for that canvas (by the page's own renderer, which
   almost never sets it, since it disables a GPU optimization). By the time
   any UCIP code calls `getContext()` a second time, it gets the page's
   existing context back, attributes and all — there is no way to force
   `preserveDrawingBuffer: true` after the fact. Without it, the drawing
   buffer's contents at an arbitrary later JS-round-trip moment are
   implementation-defined (commonly cleared to transparent black after
   compositing).
2. **Only an 8×8 corner sample.** Even on the rare page that does preserve
   the buffer, a fixed origin-corner sample misses any change confined to
   the rest of the canvas (a re-centered camera, a model that doesn't
   occupy that corner).
3. **No timing synchronization to the render loop.** `execute_script()` runs
   as an arbitrary main-thread task; it has no relationship to the page's
   own `requestAnimationFrame` callback timing. A read can land between
   frames, mid-frame, or long after the page's renderer went idle — there is
   no way from outside the page to guarantee "read right after a real
   frame."

None of this is a implementation bug to fix — it is an inherent limitation of
observing a WebGL canvas **passively, from outside, at an arbitrary instant**.
Any design that keeps pixel-sampling as its *primary* signal will inherit the
same ceiling the current `canvas` channel already hit.

### 1.2 The correct primary signal: **instrumentation, not observation**

Rather than sampling the *result* of rendering (pixels) at an arbitrary
moment, intercept the *commands* that produce it, continuously, from the
moment instrumentation is installed. This is the same technique real WebGL
debugging tools (browser DevTools' own WebGL inspectors, Spector.js-style
frame capture) use, adapted to a much lighter, cumulative-counter form
(this layer does not need full frame capture — only "did meaningful GL
activity happen, and how much").

**Mechanism:** wrap a small, fixed set of `WebGLRenderingContext.prototype`
(and `WebGL2RenderingContext.prototype`) methods once, via `bootstrap.js`,
the first time `bridge.py` installs it in a session:

- `drawArrays`, `drawElements`, `drawArraysInstanced`, `drawElementsInstanced`
  → increment a `drawCalls` counter.
- `texImage2D`, `texSubImage2D`, `compressedTexImage2D` → increment a
  `textureUploads` counter (and record `Date.now()` of the most recent one).
- `createProgram`/`linkProgram` → increment a `programLinks` counter (a
  reasonable proxy for "materials/shaders (re)compiled").
- `bufferData`/`bufferSubData` → increment a `bufferWrites` counter (a proxy
  for "geometry/vertex data changed").
- `uniform*` family (there are ~16 typed variants: `uniform1f`, `uniform3fv`,
  `uniformMatrix4fv`, …) → a single shared counter increment,
  `uniformUpdates` (do not track per-uniform-name — cardinality risk, and the
  count alone is the useful signal, not which uniform).

Each wrapped method calls the original (`return original.apply(this,
arguments)`) after incrementing its counter — **zero behavioral change to the
page**, purely observational, exactly matching this codebase's existing "own
JS constant, own try/except, never mutate observed behavior" convention
(the one documented exception being D3 in `ARCHITECTURE_AUDIT.md`, which this
design explicitly avoids repeating).

Every counter is monotonic and cheap to read (`window.__ucipWebgl.counters`).
A **snapshot** is `{counter_name: cumulative_value_at_read_time}`; a
**diff between two snapshots** is a per-counter delta — this delta, not an
absolute value, is what feeds the verification channel (§3).

### 1.3 Why this actually solves the blindness, concretely

Take the exact failure case from the prior investigation: a door toggle and
an unrelated environment change were indistinguishable because neither left
a DOM/ARIA/text footprint and `canvas` (pixel-sample) read identically both
times. Under instrumentation:

- A door toggle that swings a hinge mesh drives new transform matrices into
  a uniform buffer or attribute buffer every animated frame until the swing
  finishes → `uniformUpdates`/`bufferWrites` deltas are large and sustained
  for the animation's duration, then drop to the scene's steady-state
  per-frame baseline.
- An environment change (day/night/studio) that swaps skybox/lighting
  textures → `textureUploads` delta is nonzero exactly once, `drawCalls`
  delta reflects one re-render with different material/light uniforms.
- Two consecutive **identical** captures with no user action in between (the
  false-positive case the oracle worries about) → all deltas return to the
  scene's idle per-frame baseline (WebGL scenes typically still call
  `drawArrays`/`drawElements` every frame even when nothing changed, driven
  by the render loop — see §1.4 on baseline noise), which is why the design
  compares **deltas above a calibrated idle baseline**, not raw nonzero-ness.

This is timing-independent (cumulative counts, not an instant sample) and
engine-independent (every WebGL scene, regardless of framework, issues draw
calls and buffer/texture uploads through the same browser-standard GL entry
points — there is no way to render *anything* to a WebGL canvas without
going through these exact prototype methods, which is precisely why this
signal cannot be blind to a rendering engine's choice of Three.js vs Babylon
vs hand-rolled WebGL).

### 1.4 Idle baseline calibration (handles animation/render-loop noise)

Most WebGL/Three.js scenes call `requestAnimationFrame` continuously (an
"always-rendering" loop is the common pattern, even with a static scene), so
raw draw-call counts grow linearly with time regardless of user action. The
design accounts for this with a **short idle-baseline sample**, taken once
per session (analogous to `discovery/one3d_inventory.py`'s
`verified_getters` one-time health check, cached for the session): capture
two counter snapshots ~500ms apart with no interaction in flight, compute
the idle per-second rate for each counter, and store it on the
`WebGLInspector` instance. Every subsequent verification diff subtracts
`idle_rate * elapsed_seconds` before comparing — what remains is the
**activity attributable to the action being verified**, not the render
loop's ambient hum. This calibration step is why `runtime.py`'s bootstrap
also tracks a monotonic frame counter (`requestAnimationFrame`-driven,
confirmed absent everywhere else in the codebase) — elapsed frames, not
just elapsed wall-clock time, is the more accurate denominator on a
variable-framerate page.

### 1.5 Pixel sampling is not discarded — it becomes secondary evidence

The existing `readPixels`/`toDataURL` approach still has value as
**corroborating**, never load-bearing, evidence — exactly the role `canvas`
already plays in `CHANNEL_WEIGHTS` today. `renderer.py`/`runtime.py` may
still report a pixel-sample-based signature (reusing the existing technique,
not reinventing it) for use in the GUI/report (a human looking at "did
*something* visibly change" benefits from a cheap visual proxy even if it is
not confirmation-grade), but it is never proposed as the new channel's
primary evidence source — only the instrumentation-derived counters are.

---

## 2. Two complementary introspection strategies (passive vs. active)

Named explicitly because different consumers need different guarantees:

**A. Passive raw-GL introspection** (`renderer.py`, part of `runtime.py`) —
read-only `gl.getParameter(...)`, `gl.getSupportedExtensions()`,
`gl.getContextAttributes()`, drawing-buffer size. Zero injection timing
requirement (works whenever called, even the very first probe), zero risk of
altering page behavior beyond the one already-precedented `getContext()` call
`discovery/framework_detector.py` already performs today. Always available on
any page with a live GL context, regardless of when instrumentation was
installed or which engine (if any) is driving it. This is the layer's
**universal, OEM-independent floor** — even on a totally unknown, custom
WebGL renderer, this data is obtainable.

**B. Active instrumentation** (§1.2, installed via `bootstrap.js`) — requires
the wrapping to be in place *before* the calls it wants to count are issued.
Two consequences worth being explicit about:

- If instrumentation is installed **after** the page has already created its
  WebGL context and started its render loop (the realistic case, since this
  framework's existing JS-execution model runs `execute_script()` only after
  navigation/launch settles — there is currently no earlier injection point
  in use anywhere in the codebase; see §5), draw calls issued *before*
  installation are simply not counted — this is a known, accepted gap, not a
  bug: the layer only ever claims to observe activity *since instrumentation
  was installed*, and reports that scope honestly (`RuntimeStats.uptime_ms`
  makes the window explicit).
- Once installed, counting is complete and reliable for everything from that
  point forward, because prototype-method wrapping affects every future call
  through that prototype, regardless of which code (the page's own
  framework, a later-loaded script, or a lazy-instantiated sub-scene) issues
  it.

**Recommendation:** install `bootstrap.js` as early as the existing pipeline
allows — immediately after `LaunchPage.open()` succeeds and before
`SmartWait.for_full_stable_state()` is awaited, rather than waiting for the
new discovery phase's own turn in sequence — so the idle-baseline window
(§1.4) captures genuine steady-state behavior rather than the initial
asset-loading burst. This ordering nuance belongs to the integration plan,
not this design document, but is flagged here because it directly affects
signal quality.

---

## 3. The new verification channel

### 3.1 Shape

Add one new entry to `discovery/verification.py`'s `CHANNEL_WEIGHTS`:

```
"webgl_scene": 0.9
```

Deliberately **above** `CONFIRM_WEIGHT` (0.6) — unlike `canvas` (0.5,
deliberately sub-confirmation), this channel is designed from the ground up
to be decisive on its own for capabilities where it is the relevant signal,
because it does not share `canvas`'s structural blind spots (§1.1). It is
still capped below `api_state`'s `1.0` — an actual verified runtime-API
getter (when one exists and is trustworthy) remains the single strongest
evidence type available; `webgl_scene` is the strongest evidence type
available **when no such getter exists or is uninformative for this specific
capability** — which, per the prior investigation, is exactly the
`variants/environment/doors/windows/orvm/lights/wheels/hotspots/interior`
capability set still blocked today.

### 3.2 Capture

A new, small JS payload (`runtime.js`, called via `discovery/webgl/
inspector.py`'s `.capture(fast=True)` mode — see
`WEBGL_LAYER_ARCHITECTURE.md` §3.13) returns the counter-delta-since-last-
snapshot for the fixed counter set (§1.2), baseline-adjusted (§1.4), as a
single numeric "activity score," plus the idle-baseline-relative sign
(above/at/below expected idle noise). `VerificationEngine.snapshot()` calls
this once per snapshot, symmetrically with its existing `_API_SNAPSHOT_JS`
call, gated the same way (`webgl_runtime.enabled` config flag, mirroring how
`api_state` is itself gated on inventory-verified getters existing).

### 3.3 Comparison semantics — reusing existing machinery, not new logic

`engines/functional_outcome/oracles/self_consistency.py`'s `check_pair()`
and `_relevant_channels()` need **zero changes** — they already operate
generically over whatever channels appear in a capture's dict with nonzero
weight in `CHANNEL_WEIGHTS`. The moment `webgl_scene` is added to that shared
table and populated by `VerificationEngine.snapshot()`, the oracle
automatically starts using it, with its existing `_relevant_channels()`
mechanism naturally favoring it for exactly the capabilities where `canvas`/
`dom_shape` currently show no variation across pairs (because those are
precisely the capabilities where 3D-only state changes with no DOM
footprint) — no oracle-side edit required, only the channel's own capture-
side addition. This is a direct, mechanical consequence of the "channel
weights are calibrated once, centrally, and every consumer trusts them"
design the codebase already committed to.

### 3.4 What this does and does not claim to fix

This channel directly targets the **evidence-existence** gap (root cause #2
in the prior investigation's own framing: "not a false-positive in the
oracle's scoring logic, it's a real absence of observable evidence"). It does
not change `url`'s never-penalize rule, does not touch `api_state`'s getter-
health-check fix, and does not alter `_relevant_channels()`'s derivation
logic — those were solving a different class of problem (evidence
*reliability*) that is already resolved. Enabling this channel is expected to
let several of the still-WARNING capabilities graduate to PASS on sites where
3D state changes are the actual (and previously invisible) signal — but per
this project's own discipline (see project memory on the FOVE reconciliation
timeline), that claim should be treated as a hypothesis to verify with a live
dual-run, not asserted as fact until measured, exactly the same caution
applied to the two already-fixed root causes.

---

## 4. Engine-native introspection: what is realistically available today

Important honesty check based on what the existing codebase's own findings
already show about production configurators: `validators/
one3d_api_validator.py`'s `_check_camera` confirms the real site's exposed
business API (`getCameraList()`, `getCurrentCameraData()`) returns **plain
JSON blobs** (a `{cameraId: cameraName}` dict; an opaque "transform/name"
object), not a live reference to an actual Three.js `Camera`/`Scene`/
`Renderer` instance. Production configurators generally expose a curated
business-logic surface (`toggleDoors`, `changeColor`, `getAccData`), not
their internal 3D engine's object graph — this is a deliberate vendor design
choice (encapsulation), not an oversight this layer can route around by
asking more cleverly.

Consequently, **rich, named scene-graph introspection (`engines/
threejs_adapter.py`-style) is a best-effort bonus, not a guaranteed
capability**, and the design must not silently assume it will be available.
Two situations, both explicitly modeled (not silently collapsed into one):

1. **`window.THREE` (or `window.BABYLON`) is itself reachable** even though
   the business API is a separate, curated object — this is common in
   practice because bundlers frequently leave the underlying 3D framework's
   own module reachable as a global (or attached to a webpack/module-federation
   chunk registry) even when the site's *intended* public API is a thin
   wrapper around it. When this is true, `threejs_adapter.py` can walk a
   **new** `THREE.Scene()`... no — it cannot construct a new scene; it needs
   the *page's own* scene instance. If `THREE` is reachable but no scene
   instance is, the adapter still gets real value: `THREE.REVISION` (engine
   version), and the ability to recognize any object the business API *does*
   hand back (e.g. if `getCurrentCameraData()` happens to return something
   with `.isCamera === true`) as a real typed `THREE.Camera` rather than an
   opaque blob, and parse it correctly (position/rotation/fov) instead of
   storing it as a raw string (§`camera.py` in the architecture doc).
2. **Neither the engine global nor a typed object is reachable** —
   `generic_raw_adapter.py` is the true floor: renderer/runtime-level data
   only (§2A), zero named scene/mesh/material data. This is reported as
   `SceneGraph(available=False, reason=...)`, not silently omitted — matching
   CLAUDE.md's "Unknown Interactive Component" honesty mandate applied to the
   3D layer.

**Design implication:** `mesh.py`/`material.py`/`texture.py`/`animation.py`'s
public API must be written so that "engine adapter found nothing typed"
degrades to an explicit unavailable/partial result at the *field* level, not
a caller-side exception or a fabricated zero-count that could be
misread as "confirmed empty scene." This mirrors `discovery/blueprint.py`'s
own established idiom (`RuntimeApiInfo.present: bool` gates whether the rest
of the struct means anything) rather than inventing a new "maybe" convention.

---

## 5. Injection timing constraint (a real gap this layer surfaces)

Every JS-execution call in the current codebase (confirmed by direct
grep/read across `discovery/`, `utils/waits.py`, `diagnostics/`) happens via
`driver.execute_script()` **after** page navigation has already returned
control to Selenium — there is no use anywhere today of Selenium 4 / Chrome
DevTools Protocol's `Page.addScriptToEvaluateOnNewDocument` (the standard way
to guarantee a script runs before *any* of the page's own scripts, including
before the page's WebGL context is first created). This means:

- `bootstrap.js`'s prototype instrumentation (§1.2), installed the normal way
  (via `bridge.py` calling `execute_script()` post-navigation), will reliably
  miss draw calls issued during the page's own initial load/first-render
  burst, and will miss the chance to instrument a context that gets
  destroyed and recreated (e.g. a page that tears down and rebuilds its
  renderer on an early resize event) before the first `execute_script()` call
  lands.
- This is an acceptable, explicitly-scoped limitation for Phase 1/first
  implementation — the layer's value (renderer/runtime state, scene-graph
  snapshot, and above all the verification-channel activity signal for
  *user-driven* actions during validation, which by definition happen well
  after initial page load) does not depend on catching the very first paint.
- It is worth recording as a **known future enhancement** (see
  `WEBGL_FUTURE_ROADMAP.md`): adopting `execute_cdp_cmd("Page.
  addScriptToEvaluateOnNewDocument", {...})` — already available through
  Selenium 4's `webdriver.Chrome` (no new dependency) — would let
  `bootstrap.js` install before the page's first script runs, closing this
  gap entirely. Not proposed for Phase 1 because it changes *when* JS first
  executes relative to page load for every session the flag is on, which is
  exactly the kind of "changes existing timing-sensitive behavior" risk this
  research phase is scoped to avoid touching prematurely.

---

## 6. Data model summary (types referenced above, defined in full in the API reference)

`WebGLDetectionResult`, `RendererInfo`, `SceneGraph`, `CameraInfo`,
`MeshInfo`, `MaterialInfo`, `TextureInfo`, `AnimationInfo`, `RuntimeStats`,
`WebGLSnapshot`, `WebGLDiff` — see `WEBGL_API_REFERENCE.md` for exact field
lists and method signatures. All are plain dataclasses (`@dataclass`,
`.to_dict()`), matching every existing discovery data model in this codebase
(`Component`, `RuntimeApiInfo`, `FrameworkInfo`, `RegionMap`) — no new
serialization convention introduced.
