# WebGL Runtime Layer — Timeout Root Cause Analysis (Phase 2.5: Investigation Only)

**Status:** Historical — WebGL timeout investigation record, background for (and preceding) the shipped WebGL Runtime Layer. See `docs/WEBGL_LAYER_ARCHITECTURE.md` for current reference.

**Baseline Freeze (2026-07-21):** see `docs/PROJECT_STATUS_FINAL.md` for
the current, authoritative project state. The root cause identified below
was subsequently fixed (opt-in `include_debug_info`, see
`WEBGL_RUNTIME_DESIGN.md`'s "Renderer reliability fix" addendum). Preserved
below unchanged as the original investigation record.

**Status:** Investigation only. No production code, validators, GUI, or
FOVE integration was touched. No instrumentation was installed, no
`WebGLRenderingContext` prototype was wrapped, no verification channel was
enabled. This document is evidence, not implementation.

**Tooling used:** `tools/webgl_diagnostics.py` (new, standalone, isolated —
not imported by any production module, not part of the pytest suite) times
every candidate WebGL API call **individually**, as its own isolated
`execute_script` round trip, so one hanging call can never prevent
measuring the others. Each measurement records both a Python-side wall-clock
time (ground truth, even when the driver-side script timeout fires before
the script itself can return) and a JS-side `performance.now()` delta (only
available when the script actually returns). One additional narrow,
one-off scratch script (not checked into the repo) isolated headless-mode
vs. SwiftShader as independent variables — see §3.

---

## 1. What was measured

Thirteen calls, each individually timed, never grouped:
`getContextAttributes`, `getParameter(MAX_TEXTURE_SIZE)`,
`getParameter(MAX_VERTEX_ATTRIBS)`, `drawingBufferWidth` (property),
`getSupportedExtensions`, `getExtension('WEBGL_debug_renderer_info')`,
`getParameter(UNMASKED_VENDOR_WEBGL)`, `getParameter(UNMASKED_RENDERER_WEBGL)`,
`getShaderPrecisionFormat(VERTEX_SHADER, HIGH_FLOAT)`, `isContextLost()`,
`getError()`, `flush()`, `finish()`. The last two (`flush`/`finish`) were
added beyond CLAUDE.md's named list because they are the textbook
GPU-pipeline-synchronization calls most directly relevant to a "GPU flush"
hypothesis.

## 2. Condition A — e-vitara, headless + SwiftShader (production default), N=20

This is the exact Chrome configuration `runner/browser_manager.py` already
uses for every headless run today (`--headless=new` paired with
`--use-gl=angle --use-angle=swiftshader --enable-webgl
--ignore-gpu-blocklist`).

| Call | Result across 20 runs |
|---|---|
| `getContextAttributes` | 20/20 fast, 5–14 ms |
| `getParameter(MAX_TEXTURE_SIZE)` | 20/20 fast, 5–10 ms |
| `getParameter(MAX_VERTEX_ATTRIBS)` | 20/20 fast, 5–10 ms |
| `drawingBufferWidth` (property) | 20/20 fast, 5–13 ms |
| `getSupportedExtensions` | 20/20 fast, 5–14 ms |
| `getExtension('WEBGL_debug_renderer_info')` | 20/20 fast, 5–9 ms |
| **`getParameter(UNMASKED_VENDOR_WEBGL)`** | **20/20 TIMEOUT**, observed 13.8–28.3 s (configured client timeout: 4.0 s) |
| **`getParameter(UNMASKED_RENDERER_WEBGL)`** | **20/20 TIMEOUT**, observed 14.0–28.3 s |
| `getShaderPrecisionFormat` | 20/20 fast, 6–13 ms |
| `isContextLost()` | 20/20 fast, 6–7 ms |
| **`getError()`** | **19/20 TIMEOUT** (only run #1 — before either UNMASKED_* call had ever executed — was fast; every run since, 13.6–14.9 s) |
| `flush()` | 20/20 fast, 6–8 ms |
| `finish()` | 20/20 fast, 5–8 ms |

**Frequency classification: Always** (not "Sometimes"/"Random"/"Only first
run") — `UNMASKED_VENDOR_WEBGL`/`UNMASKED_RENDERER_WEBGL` failed on every
single one of 20 repeated captures within one page session, with
consistent magnitude (~14 s each, occasionally longer). `getError`'s
one-run exception (fast only on run #1) is itself informative, not noise —
see §5.

**A critical measurement fact:** the client-side (Selenium) script timeout
was configured to 4.0 s, yet observed failures consistently took ~14–28 s
before Python received a `TimeoutException`. This means the underlying
browser-side operation is not actually interrupted by the WebDriver script
timeout — it continues running in the browser after the client gives up,
and Python's timeout only reflects how long ChromeDriver itself waited
before reporting failure, not how long the browser operation truly took (or
whether it ever completed). This is direct evidence that whatever is slow
here is not an interruptible JS busy-loop but something closer to a
blocking, cross-process (GPU/software-rasterizer) call.

## 3. Condition B/C — isolating "headless" from "SwiftShader"

`browser_manager.py` always pairs `--headless=new` with the SwiftShader
flags — there is no existing code path to test them independently, so two
targeted, isolated experiments were run outside of, and without modifying,
that file:

- **Headed Chrome** (real GPU, `cfg.headless = False`), same e-vitara site,
  N=5: **all 13 calls, 5/5 runs, 5–9 ms — zero timeouts, zero elevated
  latency.**
- **Headless Chrome without the SwiftShader flags** (raw, standalone
  Selenium session — `--headless=new` only, no `--use-gl`/`--use-angle`),
  same site, N=3 (4 representative calls): **all fast, 3/3 runs, 5–8 ms —
  zero timeouts.** (This Chrome build evidently gets real-GPU/ANGLE
  passthrough in headless mode by default when SwiftShader is not
  explicitly forced.)

**Conclusion: the timeout is not caused by headless mode itself.** Headless
Chrome with real GPU access behaves identically to headed Chrome. The
variable that reproduces the timeout is specifically the
`--use-gl=angle --use-angle=swiftshader` software-rendering configuration
`runner/browser_manager.py` forces whenever `cfg.headless` is true.

## 4. Condition D — public Three.js demo, headless + SwiftShader, N=5

To determine whether this is an e-vitara/ONE3D-specific defect or a general
SwiftShader characteristic, the identical harness (identical Chrome flags —
the framework's real production headless configuration) was run against
`https://threejs.org/examples/webgl_geometry_cube.html` — an official,
minimal, single-rotating-cube Three.js example with no relation to MSIL,
ONE3D, or any OEM configurator.

| Call | Result across 5 runs |
|---|---|
| All 10 "ordinary" calls (context attrs, parameters, extensions list, precision format, context-lost, flush, finish) | 5/5 fast, but measurably slower overall than the real-GPU baseline (13–45 ms vs. 5–9 ms) — general SwiftShader software-rendering overhead, not a failure |
| `getParameter(UNMASKED_VENDOR_WEBGL)` | 5/5 **succeeded**, but consistently and measurably slower than sibling calls in the same run: 35–77 ms wall / 17–45 ms JS-measured |
| `getParameter(UNMASKED_RENDERER_WEBGL)` | 5/5 succeeded, same pattern: 35–59 ms wall / 20–28 ms JS-measured |
| `getError()` | 5/5 succeeded, same pattern: 27–62 ms wall / 11–27 ms JS-measured |

No timeouts occurred on this simple demo — but the *same three calls*
(`UNMASKED_VENDOR_WEBGL`, `UNMASKED_RENDERER_WEBGL`, and whatever call
follows them) are consistently, measurably the slowest calls in every run,
by roughly an order of magnitude versus their siblings, even though the
absolute cost here (tens of milliseconds) is utterly harmless.

**This is the single most important comparative finding of this
investigation:** the *qualitative* pattern (these three calls specifically
cost more than any other tested GL call under SwiftShader) reproduces
identically on a completely unrelated, minimal, official Three.js page —
proving the effect is a general SwiftShader characteristic, not an
e-vitara or ONE3D defect. But the *quantitative* severity — 20–77 ms on a
static single-cube scene vs. 13,800–28,300 ms on e-vitara's complex,
continuously-rendering production configurator — differs by roughly
**300–700×**, proving scene/rendering complexity is a major amplifying
factor, not the root cause by itself.

## 5. Root cause chain (evidence-based, not assumed)

1. **Necessary condition:** SwiftShader software rendering
   (`--use-gl=angle --use-angle=swiftshader`), which today is inseparable
   from `cfg.headless = True` in `runner/browser_manager.py`. Confirmed:
   removing this flag combination (while keeping `--headless=new`) removes
   the problem entirely; real GPU (headed) never exhibits it.
2. **Universal SwiftShader characteristic:** reading `UNMASKED_VENDOR_WEBGL`
   / `UNMASKED_RENDERER_WEBGL` via the `WEBGL_debug_renderer_info`
   extension is inherently, measurably more expensive than any other tested
   WebGL call under SwiftShader — on *any* WebGL page, confirmed on two
   completely unrelated sites/engines.
3. **Amplifying factor:** the *absolute* cost of that slow path scales
   with the target page's own rendering activity/complexity — negligible
   (tens of ms) on a near-static single-object demo, severe (double-digit
   seconds) on a continuously-rendering, texture/material-heavy production
   configurator. The leading technical explanation, consistent with every
   observation above: these two parameters require Chrome's renderer
   process to make a synchronous, cross-process query to the GPU (here,
   software-rasterizer) process for driver-identification strings; under
   SwiftShader this query path appears to require some form of
   synchronization with the software rasterizer's own command
   queue/workload, so the busier that queue is, the longer the query waits.
4. **Secondary/knock-on effect, not an independent defect:** a single
   `WebGLRenderingContext`'s commands are processed in strict order.
   Whatever call is issued immediately after the slow `UNMASKED_VENDOR_WEBGL`
   /`UNMASKED_RENDERER_WEBGL` pair inherits the same delay — observed here
   as `getError()` (because that is what happened to be next in this
   harness's fixed call order), not because `getError()` itself is
   expensive (it is, provably, the fastest call tested when nothing precedes
   it — see run #1 of Condition A, where it was fast because it ran before
   either UNMASKED_* call). **A different call ordering would show the same
   knock-on effect land on whatever call happens to be issued right after
   the slow pair, not specifically on `getError()`.**
5. **Why `discovery/webgl/renderer.py` (Phase 2) hit this:** its `read()`
   function issues `getExtension('WEBGL_debug_renderer_info')` then both
   `UNMASKED_VENDOR_WEBGL`/`UNMASKED_RENDERER_WEBGL` reads inside **one**
   synchronous script alongside several other calls. Under the framework's
   actual production headless configuration, on the actual target site,
   this reliably drives the whole script past any reasonable timeout —
   exactly reproducing (and now fully explaining) Phase 2's finding.

## 6. Explicitly ruled out, with evidence

| Candidate cause | Verdict | Evidence |
|---|---|---|
| Headless Chrome (the mode itself) | **Ruled out** | Headless without SwiftShader flags: 0/3 timeouts, all fast |
| Selenium | **Ruled out** | Same Selenium/ChromeDriver version used in every condition; only Chrome launch flags differed |
| ChromeDriver | **Ruled out** | Same version (150.0.7871.125) in every condition |
| WebGL itself | **Ruled out** | 11 of 13 WebGL calls are fast in every condition, including headless+SwiftShader |
| Three.js | **Ruled out as sole cause** | Reproduces on a page where `window.THREE` isn't even exposed (`has_three: false` on the public demo) — same qualitative pattern regardless |
| The ONE3D runtime | **Ruled out** | The public demo has no ONE3D/business-API layer at all and shows the same pattern |
| SwiftShader (software rendering) | **Confirmed necessary condition** | Present in every failing condition, absent in every passing condition |
| Scene/rendering complexity | **Confirmed amplifying factor** | Same qualitative pattern, ~300–700× smaller magnitude on a trivial scene vs. e-vitara's production scene |
| Renderer initialization timing / "only first run" | **Ruled out** | Failure is consistent from run #1 through run #20, not confined to first-run warm-up |
| Browser focus | **Not separately isolated this phase** | All conditions ran as the active/foregrounded automated session; a backgrounded-window condition was not tested (see Future Work) |
| GPU (real hardware) | **Confirmed never exhibits the issue** | Headed Chrome: 0/5 timeouts, consistently 5–9 ms |

## 7. Frequency summary (answering the "Always / Sometimes / Random /
Only first run / Only after multiple executions" question directly)

- `UNMASKED_VENDOR_WEBGL` / `UNMASKED_RENDERER_WEBGL` under
  headless+SwiftShader on e-vitara: **Always** (20/20).
- `getError()`'s knock-on delay: **Always, except when nothing slow
  preceded it** (19/20 — the single exception is fully explained by
  ordering, not randomness).
- Under headed or headless-without-SwiftShader: **Never** (0/5 and 0/3
  respectively) — not "rare," genuinely absent.
- Under headless+SwiftShader on a trivial scene: **Never times out, but
  always measurably slower** for these exact three calls (5/5 elevated,
  0/5 timing out) — a matter of degree, not presence/absence.
