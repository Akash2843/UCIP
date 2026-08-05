# WebGL Runtime Layer — Compatibility Report (Phase 2.5: Investigation Only)

**Status:** Historical — WebGL compatibility investigation, background for (and preceding) the shipped WebGL Runtime Layer. See `docs/WEBGL_LAYER_ARCHITECTURE.md` for current reference.

**Baseline Freeze (2026-07-21):** the renderer-timeout finding below was
subsequently fixed (see `WEBGL_RUNTIME_DESIGN.md`'s "Renderer reliability
fix" addendum) and the whole WebGL Runtime Layer is now production-stable
— see `docs/PROJECT_STATUS_FINAL.md` for the current state. Preserved
below unchanged as the original investigation record.

**Status:** Investigation only — see `WEBGL_TIMEOUT_ANALYSIS.md` for the
full evidence and methodology behind every classification below. No
production code was modified to produce this report.

## 1. Compatibility matrix

Classification key: **Supported** = fast (single-digit-to-low-double-digit
ms) and reliable in every tested repeat · **Partially Supported** = works,
but with a measurable-to-severe cost that scales with page complexity ·
**Unsupported (in practice)** = observed to fail (timeout) in the
framework's actual production configuration.

| Feature / API call | Headed, Real GPU | Headless, Real GPU (no SwiftShader flags) | Headless + SwiftShader (production default) |
|---|---|---|---|
| WebGL context creation (`getContext('webgl2'/'webgl')`) | Supported | Supported | Supported |
| `getContextAttributes()` | Supported | Supported | Supported |
| `getParameter()` — size/limit parameters (`MAX_TEXTURE_SIZE`, `MAX_VERTEX_ATTRIBS`, etc.) | Supported | Supported | Supported |
| `drawingBufferWidth`/`Height` (properties) | Supported | Supported | Supported |
| `getSupportedExtensions()` | Supported | Supported | Supported |
| `getExtension(...)` (obtaining any extension handle, including `WEBGL_debug_renderer_info` itself) | Supported | Supported | Supported |
| `getParameter(UNMASKED_VENDOR_WEBGL)` | Supported (<1 ms) | Supported (<1 ms) | **Partially Supported** — 20–77 ms on a trivial scene; **13.8–28.3 s (effectively unsupported) on a complex, continuously-rendering production scene** |
| `getParameter(UNMASKED_RENDERER_WEBGL)` | Supported | Supported | **Partially Supported** — same pattern as above |
| `getShaderPrecisionFormat(...)` | Supported | Supported | Supported |
| `isContextLost()` | Supported | Supported | Supported |
| `getError()` (when issued directly after the two UNMASKED_* calls) | Supported | Supported | **Unsupported in practice on complex scenes** (inherits the queued delay — see `WEBGL_TIMEOUT_ANALYSIS.md` §5, this is a queuing artifact, not a property of `getError` itself) |
| `flush()` / `finish()` | Supported | Supported | Supported |

**Browsers:** only Google Chrome was tested — `runner/browser_manager.py`
has no code path for launching any other browser today (Edge, Firefox,
etc. are architecturally out of scope for this framework, not merely
untested-but-plausible). No compatibility claim is made for any browser
other than Chrome.

**Operating environment:** Windows 11 (this machine). Linux/macOS-hosted
CI runners were not tested this phase; SwiftShader's specific performance
characteristics are plausibly platform-sensitive (worth flagging as an
open question for whoever operates CI, not answered here).

## 2. Site/engine coverage

| Target | Engine detected | Timeout observed? | Notes |
|---|---|---|---|
| e-vitara (`nexaexperience.com/configurator/e-vitara`) — real MSIL/NEXA production configurator | Three.js (`window.THREE` reachable, confidence 0.9) | **Yes**, 20/20 headless+SwiftShader runs | Complex, continuously-rendering production scene |
| `threejs.org/examples/webgl_geometry_cube.html` — official public Three.js demo | Not exposed as `window.THREE` on this page (bundled as an ES module) | **No** — but the same 3 calls were measurably (order-of-magnitude) slower than every other call, every run | Minimal, near-static single-object scene |

**Conclusion: this is not an e-vitara-specific or ONE3D-specific defect.**
The same qualitative slowdown pattern for `UNMASKED_VENDOR_WEBGL`/
`UNMASKED_RENDERER_WEBGL` reproduces on a completely unrelated site with no
ONE3D/business-API layer at all. What differs between the two sites is
severity, not presence — see `WEBGL_TIMEOUT_ANALYSIS.md` §4 for the
~300–700× magnitude difference and why scene/rendering complexity is the
best-supported explanation for it.

## 3. Dependency factors — confirmed vs. not tested

| Candidate dependency | Status |
|---|---|
| Renderer backend (SwiftShader vs. real GPU) | **Confirmed the dominant factor** — every failing observation involved SwiftShader; every passing observation used real GPU (headed or headless-without-SwiftShader) |
| Scene/rendering complexity | **Confirmed a major amplifying factor** — same qualitative pattern at ~20–77 ms (trivial scene) vs. ~14,000–28,000 ms (production scene) |
| Renderer initialization / warm-up ("only first run") | **Ruled out** — failure is consistent from the 1st through the 20th repeated capture within one page session |
| Animation loop activity | **Not independently isolated** — e-vitara's scene animates continuously throughout every capture; not tested with the render loop paused, so its specific marginal contribution (beyond general "scene complexity") is not separated out this phase |
| Browser window focus | **Not tested this phase** — every session ran as the sole active automated browser; a deliberately backgrounded/unfocused window was not tried |
| Operating system / platform | **Not tested this phase** — Windows only |

## 4. Overall verdict

The renderer-layer timeout found in Phase 2 is a **real, reproducible,
well-understood, SwiftShader-specific characteristic of exactly two GL
parameter reads** (plus their direct-successor knock-on effect), not a
general WebGL, Selenium, ChromeDriver, Three.js, or ONE3D problem, and not
random/intermittent — see `WEBGL_TIMEOUT_ANALYSIS.md` for the full
evidence chain and `WEBGL_PHASE3_RECOMMENDATION.md` for what this means for
how Phase 3 should be built.
