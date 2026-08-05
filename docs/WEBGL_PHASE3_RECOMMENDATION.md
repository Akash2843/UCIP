# WebGL Runtime Layer — Phase 3 Recommendation (Phase 2.5: Investigation Only)

**Status:** Historical — WebGL Phase 3 recommendation record, background for (and preceding) the shipped WebGL Runtime Layer. See `docs/WEBGL_LAYER_ARCHITECTURE.md` for current reference.

**Baseline Freeze (2026-07-21):** see `docs/PROJECT_STATUS_FINAL.md` for
the current, authoritative project state — Phase 3 and every subsequent
phase this document anticipated have since been implemented and confirmed
production-stable. Preserved below unchanged as the original
recommendation record (including §2a's own correction note).

**Status:** Investigation only. This document recommends an architecture;
it does not implement one. Nothing here has been built. See
`WEBGL_TIMEOUT_ANALYSIS.md` for the evidence this recommendation is based
on, and `WEBGL_COMPATIBILITY_REPORT.md` for the compatibility matrix.

## 1. Should instrumentation be Always / Feature-flagged / Headed-only /
Headless-only / Conditional / Per-OEM / Per-Browser / Per-Engine?

Evaluating each option the user asked about, against the evidence:

- **Always enabled (no gating at all):** Rejected. `renderer.py`'s current
  single-script design (Phase 2) demonstrably drives a full script timeout
  on the framework's own production headless configuration, on the
  framework's own real target site. Shipping this unconditionally would
  reintroduce exactly the Phase 2 finding.
- **Headed only:** Rejected as too restrictive. 11 of 13 tested calls
  (everything except the two `UNMASKED_*` reads and their knock-on
  successor) are fast and reliable under headless+SwiftShader too — headed
  -only would throw away real, working data for no reason.
- **Headless only:** Not meaningful as stated — the problem is not
  "headless," it is specifically SwiftShader (§3 of the timeout analysis
  confirms headless-without-SwiftShader is exactly as fast as headed).
  Gating on "headless" as a proxy for "SwiftShader" would be both
  over-broad (penalizes any future headless-with-real-GPU setup) and
  fragile (silently wrong if `browser_manager.py`'s flags ever change).
- **Per OEM:** Rejected — the slowdown pattern reproduces on a page with no
  OEM/business-API layer at all (the public Three.js demo). This is not an
  OEM-shaped problem and gating on OEM would be a wrong abstraction.
- **Per Engine (e.g. only for Three.js):** Rejected for the same reason —
  the public demo's `window.THREE` wasn't even reachable
  (`has_three: false`) and it still showed the identical qualitative
  pattern. This is a renderer-backend property, not an engine property.
- **Per Browser:** Not applicable yet — only Chrome is in scope for this
  framework (`runner/browser_manager.py` has no other browser code path);
  there is nothing to differentiate on this axis today. Revisit only if/when
  a second browser is ever added.

### Recommended: **Conditional, gated on the specific call, not the whole layer**

The correct granularity, supported directly by the evidence, is **per-call**,
not per-mode/per-site/per-engine/per-browser:

1. Every renderer field *except* `UNMASKED_VENDOR_WEBGL`/
   `UNMASKED_RENDERER_WEBGL` (and whatever would be issued immediately after
   them) is fast and reliable in every tested condition, including the
   framework's actual production headless+SwiftShader configuration — these
   should remain always-on, ungated, in any Phase 3 design.
2. The two `UNMASKED_*` reads specifically should be:
   - Issued as their **own, isolated, independently-timed script** —
     never bundled into the same synchronous script as any other call
     (this alone prevents the Phase 2 failure mode, where one slow call
     silently cost the whole `RendererInfo` read).
   - Given a **short, explicit timeout** (low seconds, not the driver's
     default) so a slow read degrades to "unavailable" quickly rather than
     blocking for 14+ seconds.
   - Treated as **non-essential, best-effort diagnostic data** — GPU
     vendor/renderer identification strings are informational only; no
     planned validation in `WEBGL_LAYER_ARCHITECTURE.md`/
     `WEBGL_RUNTIME_DESIGN.md` depends on them being present. Dropping them
     entirely on timeout costs nothing functionally.
   - **Not** gated by a `headless`/`SwiftShader`/OEM/engine config flag —
     gated by *always trying, on a short budget, and accepting absence*.
     This is simpler, more robust to environment drift (e.g. a future
     Chrome update changing SwiftShader's behavior, or CI infrastructure
     changing), and doesn't require the framework to know at call time
     which renderer backend is active.

This recommendation only concerns **passive reads** (the two specific GL
parameter calls). It says nothing about, and does not pre-approve,
instrumentation, prototype wrapping, or the verification channel — those
remain separate, later approval gates per the user's explicit phase
boundaries.

## 2a. Correction (2026-07-21, same day) and status: DONE

The "short, explicit timeout" framing in §2 below turned out to be
technically imprecise, discovered *before* implementing it (not after
shipping something wrong): a direct check — configuring the client-side
script timeout down to 0.3s and 1.0s and re-measuring against e-vitara —
showed wall time stayed at 27-35 seconds regardless of the configured
value. The delay is **not preemptible**; a shorter timeout does not return
control any sooner, it only changes when Python is told the call failed.
The actual, corrected fix — implemented and live-validated the same day,
see `WEBGL_RUNTIME_DESIGN.md`'s "Renderer reliability fix" addendum — is:
never issue the two slow calls by default at all; make them an explicit,
opt-in `include_debug_info=True` parameter the caller must knowingly set,
with no attempt to bound their cost via timeout (since that was proven not
to work). Live result: `WebGLInspector.capture()` on e-vitara dropped from
46-54s to 1.67s. §2's description of the split below is otherwise accurate
(isolate into a separate script) — only the "give it a short timeout to
fail fast" mechanism was wrong and has been replaced with "don't call it by
default."

## 2. Required architectural change before any future renderer work

`discovery/webgl/renderer.py::read()` currently issues one synchronous
script containing every renderer field, including the two problematic
calls. **Before any Phase 3 work extends this module, it should be split**
so that:

- Script 1: context attributes, size/limit parameters, extensions list,
  drawing-buffer dimensions — everything already proven fast and reliable.
- Script 2 (separate `execute_script` call, its own short timeout,
  independently try/except-guarded exactly like every other module in this
  package): the `WEBGL_debug_renderer_info` vendor/renderer read.

This is the one concrete, evidence-driven code change this investigation
recommends — and it is a fix to the **existing Phase 2 passive-observation
code**, not new instrumentation, not a new capability, not a scope
expansion. Whether to make this change now (as a narrow Phase 2 bugfix) or
defer it to whenever renderer.py is next touched is a scheduling decision
for the user, not something this investigation-only phase should decide by
implementing it.

## 3. Is Phase 3 safe to begin?

**Conditionally yes, for the parts of Phase 3 that don't depend on the
UNMASKED_VENDOR/RENDERER fields, once the split in §2 is made.** Concretely:

- **Safe to proceed on:** engine-adapter work, scene/camera/mesh/material/
  texture/animation reading (none of which were implicated in this
  investigation — they were not even reachable in the live e-vitara runs
  because the *renderer* script never returned, not because they are
  independently slow; nothing in this investigation found scene-graph
  reads to be a timeout risk in their own right).
- **Not yet evidenced as safe:** runtime instrumentation (prototype
  wrapping) was explicitly out of scope for this investigation (per the
  user's Phase 2.5 boundary) — its own performance characteristics under
  SwiftShader are unknown and untested. Any future phase proposing it
  should budget its own, similarly rigorous, per-call profiling pass rather
  than assuming this investigation's findings transfer.
- **Former blocking item, now resolved:** the renderer-script split in §2
  has landed (see §2a and `WEBGL_RUNTIME_DESIGN.md`'s addendum) and is
  live-verified against e-vitara: `RendererInfo` is now reliably populated
  (1.67s, down from 46-54s) on the framework's own production headless
  configuration. Any future Phase 3 work building on `RendererInfo` no
  longer needs to route around this.
- **Still open, confirmed live, not addressed by the renderer fix (a
  separate limitation, not a regression):** `scene_info()`/`camera_info()`/
  `mesh_info()`/`material_info()`/`texture_info()`/`animation_info()` still
  report unavailable on e-vitara — no live Three.js `Scene`/`Camera`/
  `Renderer` instance is reachable among `window`'s own top-level
  properties, only the `THREE` library namespace itself. This was already
  flagged as a possible outcome in `WEBGL_RUNTIME_DESIGN.md` §4 ("best-
  effort bonus, never guaranteed") and is now confirmed, not hypothetical.
  Any Phase 3 (or earlier) work wanting richer scene-graph data on this
  specific site would need a deeper search strategy (e.g. recursing into
  already-found candidate objects' own properties) before it would have
  anything to build on — this is a discovery-depth gap, not a timeout/
  reliability gap, and is a different problem from everything else in this
  document.

## 4. Explicitly not answered by this investigation (flagged, not guessed)

- Whether browser window focus/backgrounding independently affects this —
  not tested (see `WEBGL_COMPATIBILITY_REPORT.md` §3).
- Whether the ~14 s SwiftShader delay is itself stable across Chrome
  versions/OS platforms, or specific to Chrome 150.0.7871.125 on Windows —
  not tested; only one Chrome version/OS was available this phase.
- Whether pausing e-vitara's animation loop (isolating "scene complexity"
  from "animation activity" as two separate variables) changes the
  magnitude — not tested; this investigation treated "production scene
  complexity" as one combined variable per the task's own framing ("Scene
  complexity" was one item in a list, not required to be decomposed
  further).

These are recorded as open questions for a future investigation, not
assumed answers.
