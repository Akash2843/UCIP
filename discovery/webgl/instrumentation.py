"""
discovery/webgl/instrumentation.py — Runtime Instrumentation (observation
only), approved as a distinct phase after Phase 1-3A.2's passive-only
discovery work.

## What this is, precisely

Every prior phase in this package was explicitly forbidden from doing what
this module does: wrap `WebGLRenderingContext`/`WebGL2RenderingContext`
methods so that every future call the *page's own code* makes to them is
also counted here. This is instrumentation in the literal sense — not a
passive read, but a hook installed on the live page — and it is scoped and
safeguarded accordingly:

- **Observation only, never behavior change.** Every wrapped method calls
  the original implementation with the exact original arguments and
  returns its exact original return value, synchronously, unconditionally.
  The only side effect is incrementing an in-page counter. A page calling
  `gl.drawArrays(...)` behaves identically whether instrumentation is
  installed or not — this is the load-bearing safety property of the whole
  module, and every design decision below serves it.
- **Fully opt-in and separate from passive discovery.** Nothing here is
  called by `WebGLInspector.capture()` or any other Phase 1-3A.2 code path.
  A caller must explicitly call `install_instrumentation()`
  (`WebGLInspector`) or `install()` (this module directly) — the same
  "explicit action required" posture this project used for every other
  higher-cost/higher-risk capability (e.g. `include_debug_info=True` on
  `renderer.py`).
- **No integration with Validation, FOVE, GUI, Reports, or Runtime API.**
  This module has zero import relationship with any of those, matching
  every prior phase's isolation discipline. What this module observes is
  not wired into any verdict, channel, or report — that is explicitly a
  future, separately-approved phase's work (see docs/WEBGL_INTEGRATION_PLAN.md
  §9 step 3, and the note at the end of this docstring).
- **Idempotent and session-scoped.** Guarded by a single `window.
  __ucipWebglInstrumentation` marker (mirrors `discovery/verification.py`'s
  existing `window.__ucipVerif` precedent for "install a page-side observer
  exactly once" — not a new pattern for this codebase). A fresh page
  navigation naturally clears it; there is no explicit uninstall, for the
  same reason `discovery/verification.py`'s own installed observer has none
  — its lifetime is intentionally scoped to the current page load.
- **Cooperative with anything else already wrapping the same methods.**
  Wrapping always captures "whatever function is currently installed" as
  `original` and calls through to it — if another script (the page's own
  analytics, a browser extension, etc.) already wrapped the same method
  first, this module's wrapper composes with it rather than replacing it,
  standard JS monkey-patching etiquette.

## What is wrapped, and why each one

| Counter | Methods wrapped | What it approximates |
|---|---|---|
| `draw_calls` | `drawArrays`, `drawElements`, `drawArraysInstanced`, `drawElementsInstanced` | Rendering activity — every one of these issues a GPU draw command |
| `texture_uploads` | `texImage2D`, `texSubImage2D`, `compressedTexImage2D`, `compressedTexSubImage2D` | Texture data changing (material/color swaps, asset loads) |
| `program_links` | `linkProgram` | Shader program (re)compilation — a strong signal of a material/shader actually changing, not just being reused |
| `buffer_writes` | `bufferData`, `bufferSubData` | Vertex/index/attribute data changing (geometry updates, skinning, morph targets) |
| `uniform_updates` | the full `uniform*`/`uniformMatrix*` family (16 variants) | Per-draw shader parameter changes (color, transform, lighting) — the single richest, most frequent signal of "something about the rendered result changed" |

This is the exact counter set sketched in docs/WEBGL_RUNTIME_DESIGN.md §1.2
(written during Phase 1 research, unimplemented until now) — chosen
because, per that design's own reasoning, no WebGL scene can render
*anything* without issuing calls through this exact set of standard,
browser-defined entry points, regardless of which 3D engine (Three.js,
Babylon.js, or hand-rolled WebGL) is driving it. This is why the technique
is engine-agnostic by construction, unlike `locator.py`'s duck-typing
(which is currently Three.js-specific by scope, not by necessity).

## Instance-level wrapping, not just prototype-level — a real bug found and fixed during live validation

The first implementation wrapped only `WebGLRenderingContext.prototype`/
`WebGL2RenderingContext.prototype`. Live validation against the real target
site showed the wrap succeeding (verified: `WebGL2RenderingContext.
prototype.drawArrays.__ucipWrapped === true`) but the counters never
incrementing even while the page was demonstrably issuing real draw calls
(cross-checked against `renderer.info.render.calls`, which *did* grow).
Root cause, confirmed directly: the live `gl` context instance already had
its **own instance-level `drawArrays` property** — `Object.prototype.
hasOwnProperty.call(gl, 'drawArrays')` was `true`, and its source was
already a minified wrapper, meaning the site itself already instruments its
own WebGL calls (almost certainly for its own analytics/performance
monitoring, unrelated to this project). In JavaScript, an instance's own
property always shadows the same-named property on its prototype — so the
prototype wrap was real and correctly installed, but structurally
unreachable for this specific context, because every call resolved to the
site's own instance-level property first and never consulted the prototype
at all. Confirmed conclusively with a manual, direct `gl.drawArrays(gl.
POINTS, 0, 0)` call from outside any Three.js code path: the counter still
did not move.

**Fix — three layered mechanisms, not one:**
1. **Wrap every already-existing context's own instance properties directly**
   at install time (`document.querySelectorAll('canvas')`, `getContext()`
   on each, wrap whatever function is *currently* resolved for each method
   — own or inherited, doesn't matter which — as an instance-own property).
   This guarantees correctness for a page like the validated target site
   that reaches this point before instrumentation installs, and by
   wrapping "whatever is currently there" (rather than assuming it is the
   untouched original), it composes correctly with the site's own existing
   wrapper instead of bypassing it.
2. **Keep the prototype-level wrap too**, as a fallback for any WebGL
   context reached through a path this module's mechanism (3) below
   doesn't intercept.
3. **Wrap `HTMLCanvasElement.prototype.getContext` itself**, so any *future*
   `canvas.getContext('webgl'/'webgl2')` call gets its resulting context
   instrumented immediately upon creation — before the page's own code has
   a chance to attach its own instance-level wrapper first. This is what
   actually closes the "instance-shadowing" problem going forward, rather
   than only backfilling contexts that already exist at install time.

All three still obey the same "observation only" contract — every wrapper,
at every layer, calls through to whatever it wrapped and returns that exact
result unchanged.

Deliberately NOT wrapped: `WEBGL1`'s `ANGLE_instanced_arrays`-extension-based
instanced draw calls (`ext.drawArraysInstancedANGLE`) — extension objects
are per-context, not per-prototype, so counting them would need per-context
(not per-prototype) wrapping; skipped as a narrow WebGL1-only edge case that
does not apply to the real site this package has been validated against
(which uses WebGL2, where instanced drawing is a core, prototype-level
method already covered). Recorded here as a known, minor gap, not silently
pretended away.

## Idle-baseline calibration

Most WebGL/Three.js scenes render continuously via `requestAnimationFrame`
even when nothing is visually changing, so raw counter deltas are not
directly usable as "did a user action change anything" evidence without
first subtracting the scene's own ambient/idle activity rate. `calibrate_
idle_baseline()` takes two snapshots separated by a short real-time gap
with (by convention — the caller's responsibility) no interaction in
flight, and computes each counter's per-second idle rate. `diff()` can
then subtract `idle_rate * elapsed_seconds` from a raw before/after delta.
Neither of these is wired to a caller yet — see the closing note.

## Where this fits in the bigger picture (context, not scope)

The project's own memory records that the reason this whole WebGL Runtime
Layer effort exists is a specific, previously-documented FOVE reconciliation
blocker: several capabilities (doors, windows, environment, …) cannot be
confirmed as PASS/FAIL because all their visible state lives inside the
WebGL canvas with no DOM/ARIA footprint, and the existing `canvas` pixel-
sample channel in `discovery/verification.py` is known-unreliable (capped
below `CONFIRM_WEIGHT`) without `preserveDrawingBuffer`. The counters this
module now makes available are exactly the kind of timing-independent,
engine-agnostic signal `docs/WEBGL_RUNTIME_DESIGN.md` §1-3 originally
proposed as the fix. **None of that wiring happens in this phase** — this
module only makes the observation *possible*; connecting it to
`CHANNEL_WEIGHTS`/`VerificationEngine`/the FOVE oracle is explicitly the
next, separately-approved phase's work, per this phase's own instruction to
stop before that integration.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

_INSTALL_JS = r"""
const out = { ok: false, already_installed: false };
try {
    if (window.__ucipWebglInstrumentation) {
        out.ok = true; out.already_installed = true; return out;
    }
    const state = {
        installedAt: Date.now(),
        counters: { drawCalls: 0, textureUploads: 0, programLinks: 0, bufferWrites: 0, uniformUpdates: 0 },
        contextLostCount: 0, contextRestoredCount: 0,
        lastContextLostAt: null, lastContextRestoredAt: null,
        frameCount: 0,
    };
    window.__ucipWebglInstrumentation = state;

    const METHOD_MAP = [
        ['drawArrays', 'drawCalls'], ['drawElements', 'drawCalls'],
        ['drawArraysInstanced', 'drawCalls'], ['drawElementsInstanced', 'drawCalls'],
        ['texImage2D', 'textureUploads'], ['texSubImage2D', 'textureUploads'],
        ['compressedTexImage2D', 'textureUploads'], ['compressedTexSubImage2D', 'textureUploads'],
        ['linkProgram', 'programLinks'],
        ['bufferData', 'bufferWrites'], ['bufferSubData', 'bufferWrites'],
        ['uniform1f', 'uniformUpdates'], ['uniform2f', 'uniformUpdates'],
        ['uniform3f', 'uniformUpdates'], ['uniform4f', 'uniformUpdates'],
        ['uniform1i', 'uniformUpdates'], ['uniform2i', 'uniformUpdates'],
        ['uniform3i', 'uniformUpdates'], ['uniform4i', 'uniformUpdates'],
        ['uniform1fv', 'uniformUpdates'], ['uniform2fv', 'uniformUpdates'],
        ['uniform3fv', 'uniformUpdates'], ['uniform4fv', 'uniformUpdates'],
        ['uniform1iv', 'uniformUpdates'], ['uniform2iv', 'uniformUpdates'],
        ['uniform3iv', 'uniformUpdates'], ['uniform4iv', 'uniformUpdates'],
        ['uniformMatrix2fv', 'uniformUpdates'], ['uniformMatrix3fv', 'uniformUpdates'],
        ['uniformMatrix4fv', 'uniformUpdates'],
    ];

    // Wraps whatever function is CURRENTLY resolved for methodName on obj
    // (own property or inherited — doesn't matter which), then installs
    // the wrapper as obj's OWN property. This is deliberately NOT "wrap
    // the prototype only": a live page can (and, on the real site this
    // was validated against, DOES) already have its own instance-level
    // wrapper on the WebGL context (e.g. the page's own analytics) —
    // instance-own properties always shadow prototype properties in JS
    // property lookup, so a prototype-only wrap would silently never be
    // reached for such a context. Wrapping "whatever is there now" and
    // calling through to it preserves full existing behavior (ours, and
    // anything already layered underneath ours) while still counting
    // every real call.
    function wrapOn(obj, methodName, counterKey) {
        if (!obj) return;
        const current = obj[methodName];
        if (typeof current !== 'function' || current.__ucipWrapped) return;
        const wrapped = function() {
            state.counters[counterKey]++;
            return current.apply(this, arguments);
        };
        wrapped.__ucipWrapped = true;
        try {
            Object.defineProperty(obj, methodName, {
                value: wrapped, writable: true, configurable: true, enumerable: false,
            });
        } catch (e) {
            try { obj[methodName] = wrapped; } catch (e2) {}
        }
    }

    function wrapContext(gl) {
        if (!gl || gl.__ucipInstrumented) return;
        try { gl.__ucipInstrumented = true; } catch (e) {}
        METHOD_MAP.forEach(function(pair) { wrapOn(gl, pair[0], pair[1]); });
    }

    // 1) Wrap every context that already exists (instance-level — see
    // wrapOn's comment for why this, not prototype-only, is required for
    // correctness on a real page).
    try {
        document.querySelectorAll('canvas').forEach(function(canvas) {
            try {
                const gl2 = canvas.getContext('webgl2');
                if (gl2) { wrapContext(gl2); return; }
                const gl1 = canvas.getContext('webgl') || canvas.getContext('experimental-webgl');
                if (gl1) wrapContext(gl1);
            } catch (e) {}
        });
    } catch (e) {}

    // 2) Wrap the prototypes too, as a fallback for any context created
    // AFTER this point via a path other than HTMLCanvasElement.getContext
    // (see (3) below, which is the primary mechanism for future contexts).
    [window.WebGLRenderingContext, window.WebGL2RenderingContext].forEach(function(Ctx) {
        if (!Ctx || !Ctx.prototype) return;
        METHOD_MAP.forEach(function(pair) { wrapOn(Ctx.prototype, pair[0], pair[1]); });
    });

    // 3) Wrap HTMLCanvasElement.prototype.getContext itself so any FUTURE
    // canvas.getContext('webgl'/'webgl2') call — from the page's own code,
    // e.g. a lazily-created accessory-preview canvas — gets its resulting
    // context instrumented immediately, before the page's own code has a
    // chance to see and separately wrap it. Calls through to the true
    // original unconditionally and returns its exact result; only ever
    // has a side effect (instrumenting ctx) when the requested type is a
    // WebGL context.
    try {
        const origGetContext = HTMLCanvasElement.prototype.getContext;
        if (typeof origGetContext === 'function' && !origGetContext.__ucipWrapped) {
            const wrappedGetContext = function(type) {
                const ctx = origGetContext.apply(this, arguments);
                if (ctx && (type === 'webgl' || type === 'webgl2' || type === 'experimental-webgl')) {
                    wrapContext(ctx);
                }
                return ctx;
            };
            wrappedGetContext.__ucipWrapped = true;
            HTMLCanvasElement.prototype.getContext = wrappedGetContext;
        }
    } catch (e) {}

    try {
        document.addEventListener('webglcontextlost', function() {
            state.contextLostCount++;
            state.lastContextLostAt = Date.now();
        }, true);
        document.addEventListener('webglcontextrestored', function() {
            state.contextRestoredCount++;
            state.lastContextRestoredAt = Date.now();
        }, true);
    } catch (e) {}

    try {
        (function tick() {
            state.frameCount++;
            window.requestAnimationFrame(tick);
        })();
    } catch (e) {}

    out.ok = true;
} catch (e) {}
return out;
"""

_SNAPSHOT_JS = r"""
const out = {
    installed: false, installed_at_ms: null, uptime_ms: 0,
    counters: {draw_calls: 0, texture_uploads: 0, program_links: 0, buffer_writes: 0, uniform_updates: 0},
    frame_count: 0,
    context_lost_count: 0, context_restored_count: 0,
    last_context_lost_at_ms: null, last_context_restored_at_ms: null,
};
try {
    const state = window.__ucipWebglInstrumentation;
    if (state) {
        out.installed = true;
        out.installed_at_ms = state.installedAt;
        out.uptime_ms = Date.now() - state.installedAt;
        out.counters = {
            draw_calls: state.counters.drawCalls,
            texture_uploads: state.counters.textureUploads,
            program_links: state.counters.programLinks,
            buffer_writes: state.counters.bufferWrites,
            uniform_updates: state.counters.uniformUpdates,
        };
        out.frame_count = state.frameCount;
        out.context_lost_count = state.contextLostCount;
        out.context_restored_count = state.contextRestoredCount;
        out.last_context_lost_at_ms = state.lastContextLostAt;
        out.last_context_restored_at_ms = state.lastContextRestoredAt;
    }
} catch (e) {}
return out;
"""


@dataclass
class InstrumentationCounters:
    draw_calls: int = 0
    texture_uploads: int = 0
    program_links: int = 0
    buffer_writes: int = 0
    uniform_updates: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "draw_calls": self.draw_calls,
            "texture_uploads": self.texture_uploads,
            "program_links": self.program_links,
            "buffer_writes": self.buffer_writes,
            "uniform_updates": self.uniform_updates,
        }


@dataclass
class InstrumentationSnapshot:
    installed: bool = False
    installed_at_ms: Optional[float] = None
    uptime_ms: float = 0.0
    counters: InstrumentationCounters = field(default_factory=InstrumentationCounters)
    frame_count: int = 0
    context_lost_count: int = 0
    context_restored_count: int = 0
    last_context_lost_at_ms: Optional[float] = None
    last_context_restored_at_ms: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "installed": self.installed,
            "installed_at_ms": self.installed_at_ms,
            "uptime_ms": self.uptime_ms,
            "counters": self.counters.to_dict(),
            "frame_count": self.frame_count,
            "context_lost_count": self.context_lost_count,
            "context_restored_count": self.context_restored_count,
            "last_context_lost_at_ms": self.last_context_lost_at_ms,
            "last_context_restored_at_ms": self.last_context_restored_at_ms,
        }


@dataclass
class IdleBaseline:
    calibrated: bool = False
    sample_window_ms: float = 0.0
    draw_calls_per_sec: float = 0.0
    texture_uploads_per_sec: float = 0.0
    program_links_per_sec: float = 0.0
    buffer_writes_per_sec: float = 0.0
    uniform_updates_per_sec: float = 0.0
    frames_per_sec: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "calibrated": self.calibrated,
            "sample_window_ms": self.sample_window_ms,
            "draw_calls_per_sec": self.draw_calls_per_sec,
            "texture_uploads_per_sec": self.texture_uploads_per_sec,
            "program_links_per_sec": self.program_links_per_sec,
            "buffer_writes_per_sec": self.buffer_writes_per_sec,
            "uniform_updates_per_sec": self.uniform_updates_per_sec,
            "frames_per_sec": self.frames_per_sec,
        }


@dataclass
class InstrumentationDelta:
    """Pure-Python before/after diff — not wired into any consumer yet.
    A future, separately-approved FOVE-integration phase is the intended
    caller (see this module's docstring's closing section)."""
    elapsed_ms: float = 0.0
    frames_elapsed: int = 0
    raw: InstrumentationCounters = field(default_factory=InstrumentationCounters)
    baseline_adjusted: Optional[Dict[str, float]] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "elapsed_ms": self.elapsed_ms,
            "frames_elapsed": self.frames_elapsed,
            "raw": self.raw.to_dict(),
            "baseline_adjusted": self.baseline_adjusted,
        }


def install(js_exec: Callable[[str], Any]) -> bool:
    """Idempotent. Returns True if instrumentation is active after this
    call (whether just installed or already present). Never raises."""
    try:
        raw = js_exec(_INSTALL_JS)
    except Exception:
        return False
    return bool(isinstance(raw, dict) and raw.get("ok"))


def is_installed(js_exec: Callable[[str], Any]) -> bool:
    return read_snapshot(js_exec).installed


def read_snapshot(js_exec: Callable[[str], Any]) -> InstrumentationSnapshot:
    """Never raises; degrades to an all-inert (installed=False) snapshot on
    any failure or if install() was never called this session."""
    try:
        raw = js_exec(_SNAPSHOT_JS)
    except Exception:
        raw = None
    if not isinstance(raw, dict):
        return InstrumentationSnapshot()
    counters_raw = raw.get("counters")
    if not isinstance(counters_raw, dict):
        counters_raw = {}
    return InstrumentationSnapshot(
        installed=bool(raw.get("installed")),
        installed_at_ms=raw.get("installed_at_ms"),
        uptime_ms=float(raw.get("uptime_ms") or 0.0),
        counters=InstrumentationCounters(
            draw_calls=int(counters_raw.get("draw_calls") or 0),
            texture_uploads=int(counters_raw.get("texture_uploads") or 0),
            program_links=int(counters_raw.get("program_links") or 0),
            buffer_writes=int(counters_raw.get("buffer_writes") or 0),
            uniform_updates=int(counters_raw.get("uniform_updates") or 0),
        ),
        frame_count=int(raw.get("frame_count") or 0),
        context_lost_count=int(raw.get("context_lost_count") or 0),
        context_restored_count=int(raw.get("context_restored_count") or 0),
        last_context_lost_at_ms=raw.get("last_context_lost_at_ms"),
        last_context_restored_at_ms=raw.get("last_context_restored_at_ms"),
    )


def calibrate_idle_baseline(
    js_exec: Callable[[str], Any],
    sample_window_s: float = 0.5,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> IdleBaseline:
    """Two snapshots separated by sleep_fn(sample_window_s) (defaults to a
    real time.sleep; injectable so this stays unit-testable without a real
    timer). No-op (returns an uncalibrated IdleBaseline) if instrumentation
    was never installed. Never raises. Caller is responsible for not
    driving any interaction during the sample window — this function has
    no way to detect that on its own."""
    try:
        before = read_snapshot(js_exec)
        if not before.installed:
            return IdleBaseline()
        sleep_fn(sample_window_s)
        after = read_snapshot(js_exec)
        elapsed_s = max((after.uptime_ms - before.uptime_ms) / 1000.0, 0.001)
        return IdleBaseline(
            calibrated=True,
            sample_window_ms=elapsed_s * 1000.0,
            draw_calls_per_sec=(after.counters.draw_calls - before.counters.draw_calls) / elapsed_s,
            texture_uploads_per_sec=(after.counters.texture_uploads - before.counters.texture_uploads) / elapsed_s,
            program_links_per_sec=(after.counters.program_links - before.counters.program_links) / elapsed_s,
            buffer_writes_per_sec=(after.counters.buffer_writes - before.counters.buffer_writes) / elapsed_s,
            uniform_updates_per_sec=(after.counters.uniform_updates - before.counters.uniform_updates) / elapsed_s,
            frames_per_sec=(after.frame_count - before.frame_count) / elapsed_s,
        )
    except Exception:
        return IdleBaseline()


def diff(
    before: InstrumentationSnapshot,
    after: InstrumentationSnapshot,
    baseline: Optional[IdleBaseline] = None,
) -> InstrumentationDelta:
    """Pure computation, no JS involved. baseline, when supplied and
    calibrated, subtracts each counter's idle rate * elapsed time (floored
    at 0) to approximate activity attributable to something other than the
    scene's own ambient render loop."""
    elapsed_ms = max(after.uptime_ms - before.uptime_ms, 0.0)
    elapsed_s = elapsed_ms / 1000.0
    raw = InstrumentationCounters(
        draw_calls=after.counters.draw_calls - before.counters.draw_calls,
        texture_uploads=after.counters.texture_uploads - before.counters.texture_uploads,
        program_links=after.counters.program_links - before.counters.program_links,
        buffer_writes=after.counters.buffer_writes - before.counters.buffer_writes,
        uniform_updates=after.counters.uniform_updates - before.counters.uniform_updates,
    )
    baseline_adjusted = None
    if baseline is not None and baseline.calibrated:
        baseline_adjusted = {
            "draw_calls": max(raw.draw_calls - baseline.draw_calls_per_sec * elapsed_s, 0.0),
            "texture_uploads": max(raw.texture_uploads - baseline.texture_uploads_per_sec * elapsed_s, 0.0),
            "program_links": max(raw.program_links - baseline.program_links_per_sec * elapsed_s, 0.0),
            "buffer_writes": max(raw.buffer_writes - baseline.buffer_writes_per_sec * elapsed_s, 0.0),
            "uniform_updates": max(raw.uniform_updates - baseline.uniform_updates_per_sec * elapsed_s, 0.0),
        }
    return InstrumentationDelta(
        elapsed_ms=elapsed_ms,
        frames_elapsed=after.frame_count - before.frame_count,
        raw=raw,
        baseline_adjusted=baseline_adjusted,
    )
