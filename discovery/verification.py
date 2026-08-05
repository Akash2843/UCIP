"""
discovery/verification.py — Phase 1 Multi-Channel Verification Engine.

Replaces single-signal behavioral verification (canvas-toDataURL + title +
price, discovery/behavioral_probe.py) with weighted, independent evidence
channels. The old signature was blind on exactly the sites this platform
targets: a WebGL canvas without preserveDrawingBuffer returns a constant
from toDataURL(), so a real variant swap produced "no change" and a correct
selection method was rejected (the fabricated-placeholder-variant false
negative found during universal validation).

Design principles (all technology- and manufacturer-independent):

  * Independent channels — no single source is assumed valid. Every channel
    is standards-based (Performance API, MutationObserver, ARIA, innerText,
    URL) or derived at runtime from the discovered Runtime API Inventory.
    Nothing here knows what React/Angular/Vue/Three.js/One3D are.
  * Idle-noise calibration — before the action runs, two idle snapshots
    establish which channels change *on their own* (render loops, clocks,
    analytics polling). A noisy channel can never confirm a change, so
    animation noise cannot create false positives. Numeric channels
    (mutation count, resource count) calibrate an idle *rate* instead of
    being discarded, since they grow on almost every live page.
  * Weighted confidence — evidence weights sum into a confidence score;
    CONFIRMED requires the sum to reach a threshold no single weak channel
    can reach alone. A failed/blind channel never vetoes: it simply
    contributes nothing, per "no single failed signal invalidates a
    successful interaction".
  * Three verdicts — CONFIRMED / REJECTED / INCONCLUSIVE. REJECTED is only
    returned when the engine actually had observation power (enough quiet
    channels) and saw nothing. If the page offered no usable evidence, the
    honest answer is INCONCLUSIVE — never a fabricated negative.
  * Runtime API participation is inventory-gated — only zero-argument,
    read-only-named methods that the Runtime API Inventory proved to exist
    are ever called. No API? The channel reports unavailable and the DOM/
    network/text channels carry the verification.
  * WebGL participation is presence-gated the same way — `webgl_scene`
    (FOVE Integration, 2026-07-21) reads discovery/webgl/'s already-built,
    engine-agnostic renderer discovery (detector.py + renderer.py, which
    itself reuses locator.py's generic Three.js-shaped duck typing) for a
    resource-registration count (geometries + textures currently tracked
    by the reachable engine renderer). This is the channel this module's
    own original design note anticipated ("a WebGL canvas without
    preserveDrawingBuffer" defeats the existing `canvas` channel) without
    replacing `canvas` — both stay independent evidence; `webgl_scene` is
    simply a second, more reliable signal on pages where a supported
    engine's renderer bookkeeping is reachable, and reports unavailable
    (contributes nothing) everywhere else, exactly like `api_state` does
    on a page with no runtime API.

api_state getter health (Playwright-native redesign, replacing the old
Selenium-timeout-based verify_getter_health() one-time preflight): a
runtime-API getter is discovered purely by name pattern, so an occasional
candidate can be pathologically slow (root-caused live on an authorized
production configurator: one auto-selected getter deterministically took
~50s per call, silently dominating every capture for the rest of the
run). A later, more precise live probe isolated the actual cost further:
instrumenting the call and the serialization separately measured
call_ms≈0.1 against stringify_ms≈127,782 for the same getter — the
runtime-API call itself is instant; JSON.stringify() of its return value
is what's pathological. The distinction doesn't change how a slow getter
is handled (the combined per-getter duration is still what's compared
against the threshold below), only which name to blame in a diagnosis.
Rather than a dedicated pre-pass bounded by a WebDriver-level script
timeout (a mechanism Playwright's evaluate() has no equivalent for — it
takes no timeout parameter, and its sync API cannot be raced from another
thread against one either), health is learned lazily, as a side effect of
the snapshot every verify() call already takes: every api_state snapshot
times each getter in-page (performance.now(), inside the same evaluate()
call that already reads the values — no extra round trip), and any getter
whose duration exceeds `verification.slow_getter_threshold_ms` is recorded
as slow. Slow getters are excluded from every later snapshot, for every
VerificationEngine sharing the same driver — see _slow_getters_for() below.

Frozen windows (revised 2026-08-02): a getter's exclusion must never
change the SHAPE of api_state mid-comparison. assess() (and engines/
functional_outcome/state_capture.py's compare_channel(), used by
self_consistency's all-pairs check) does a plain dict equality on
api_state — if a getter drops out of one snapshot's dict but not
another's, that reads as "changed" even when nothing on the page did, a
false-positive risk proportional to CHANNEL_WEIGHTS["api_state"] (1.0,
enough to confirm alone). So the getter set a caller intends to compare
across must never shrink until every comparison it will feed is done.
Rather than reinventing that guarantee per caller (an earlier version of
this fix let snapshot() propagate a newly-slow getter into
_active_getters immediately and unconditionally — correct for a bare,
single-read caller, but a confirmed regression for verify()'s own before/
after comparison the moment a getter went slow mid-cycle, see git history
for the live repro), this engine exposes exactly one primitive:

  * _begin_frozen_window() fixes _active_getters from the shared registry
    and resets the cycle-local newly-slow set.
  * For the rest of the window, snapshot() only ACCUMULATES newly-slow
    getters (_record_durations()) — it never shrinks _active_getters and
    never writes the shared registry while a window is open. A getter
    proven slow mid-window is simply paid for again on every remaining
    snapshot IN THAT WINDOW — bounded by the window's own natural length
    (one verify() cycle, one FOVE capability's capture batch, one ad hoc
    comparison), never unbounded, and never worse than before this fix
    existed at all.
  * _end_frozen_window() merges whatever was newly discovered into the
    shared, session-wide registry exactly once, so the NEXT window opened
    by ANY VerificationEngine sharing this driver starts already excluding
    it — a slow getter discovered THIS window is never skipped for some
    OTHER, concurrent window still in flight.

verify() opens/closes a window around its own single before/action/after
cycle (see verify()'s docstring). engines/functional_outcome/
state_capture.py's StateCapture opens one window per capability execution
(constructor to close()) — the same unit self_consistency.py's all-pairs
comparison already treats as one batch (see StateCapture's own module
docstring for why "per capture()" would be unsafe and "per session" would
reintroduce unbounded repeated cost). plugins/validators/toggles.py's
multi-channel toggle fallback opens one window around its own hand-rolled
snapshot()/calibrate()/assess() sequence — it captures a baseline before
deciding whether it even needs the fallback, so it can't express its
comparison as a single verify() call; see its own docstring.

A bare snapshot() call outside any window (no caller does this today
except discovery/api_variant_picker.py's _current_variant_name(), a
single, uncompared read) still gets immediate propagation the moment a
getter is discovered slow — there is no shape invariant to protect for a
call whose result is never compared against another snapshot, so
immediate propagation is strictly better there: even that one-off caller
stops paying for a getter the rest of the session already knows is slow.

Within-cycle repeat calls (fixed 2026-07-30): the very first time an
engine instance ever measures a given getter, that measurement itself
still has to pay the cost of finding out it's slow — but before this
fix, calibrate()'s own two-snapshot idle-noise measurement plus the
after-action snapshot that same cycle each re-called it too. calibrate()
optionally excludes a newly-measured-slow getter from its OWN remaining
snapshots this cycle immediately (see calibrate()'s own docstring for
`allow_getter_reduction`) — safe only when calibrate() is the window's
first snapshot (verify()'s own usage, always true, so its default stays
enabled); a caller holding an earlier, already-retained snapshot from
before calibrate() ran (toggles.py's fallback, which must keep that
earlier snapshot comparable) passes allow_getter_reduction=False so
calibrate()'s own correction can never invalidate it.

canvas read-back health (2026-08-01): the canvas channel's own per-frame
GPU/software-rasterizer synchronization cost (see _SNAPSHOT_JS's canvas
comment) is the identical class of problem as a slow getter above — a
one-off, driver-dependent cost with no way to predict it in advance,
root-caused live on a real post-color-change FOVE capture (~307s for one
read). Rather than inventing a second, parallel exclusion mechanism, the
canvas channel is timed the same way (`canvas_ms`, inside the same
snapshot) and shares the getters' own `_slow_getters_for()` registry via
the `_CANVAS_SENTINEL` key — a canvas read proven slow on this driver is,
from that point on, skipped by every VerificationEngine (and every
engines/functional_outcome/state_capture.py StateCapture, which drives
snapshot() directly and never goes through verify() at all). Unlike a
getter, canvas exclusion is deliberately NOT gated by an open frozen
window: an excluded canvas read collapses to a single scalar `None`, and
assess()/compare_channel() already treat `None` on either side as
unavailable — contributes nothing, never "changed" — so there is no
dict-shape invariant here for a window to protect, and immediate,
unconditional propagation is always safe. CONFIRM/REJECT accuracy is
unaffected: a channel that becomes unavailable mid-session simply stops
contributing evidence, exactly like any other channel this engine already
tolerates being
absent (no runtime API, no WebGL canvas, a page that blocks evaluate());
canvas was already documented above as "never decisive alone" and this
does not change that.
"""
from __future__ import annotations

import re
import time
import weakref
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, FrozenSet, List, Optional

# Optional, off-by-default observability (docs/FLIGHT_RECORDER_DESIGN.md).
# Both are no-ops that cost one dict lookup when disabled — see
# diagnostics/hooks.py's module docstring for the safety guarantees.
from diagnostics.hooks import on_low_confidence, on_inconclusive

# WebGL Runtime Layer (discovery/webgl/) — used only for the webgl_scene
# channel below. Passive/read-only, exactly the same discovery.webgl.
# renderer.read() call plugins/validators/webgl.py already uses; this
# module never installs Runtime Instrumentation and never imports it.
from discovery.webgl import bridge as webgl_bridge
from discovery.webgl import detector as webgl_detector
from discovery.webgl import renderer as webgl_renderer

# ── Verdicts ─────────────────────────────────────────────────────────────────
CONFIRMED = "confirmed"
REJECTED = "rejected"
INCONCLUSIVE = "inconclusive"

# ── Channel weights ──────────────────────────────────────────────────────────
# Equality channels compare snapshot values; numeric channels compare growth
# against the calibrated idle rate. Weights express independent evidence
# strength; CONFIRM_WEIGHT is deliberately higher than any single "weak"
# channel so canvas/DOM-shape alone can never confirm (false-positive guard),
# while any strong channel (runtime API state, network burst, visible text)
# can confirm on its own.
EQUALITY_CHANNELS: Dict[str, float] = {
    "api_state": 1.0,   # verified runtime-API getter outputs
    "text": 0.7,        # visible text / specification / price updates
    "aria": 0.6,        # accessibility selection state
    "canvas": 0.5,      # canvas signature (kept, but never decisive alone)
    "dom_shape": 0.4,   # node count + tag histogram
    "url": 0.3,         # routing / hash changes
}
NUMERIC_CHANNELS: Dict[str, float] = {
    "resources": 0.8,   # network activity (model/texture/xhr fetch burst)
    "mutations": 0.6,   # MutationObserver activity burst
    "webgl_scene": 0.7, # WebGL renderer resource registrations (FOVE Integration,
                        # 2026-07-21) — geometries+textures currently tracked by a
                        # reachable engine renderer (discovery/webgl/renderer.py's
                        # bonus stats). Same weight class as `text`: strong enough
                        # to confirm alone when it moves, but — like resources/
                        # mutations — only counts as "changed" once the delta
                        # clears the idle-calibrated noise floor below, so ordinary
                        # render-loop churn can never manufacture a false confirm.
}
CHANNEL_WEIGHTS: Dict[str, float] = {**EQUALITY_CHANNELS, **NUMERIC_CHANNELS}

CONFIRM_WEIGHT = 0.6       # min summed evidence weight to confirm
REJECT_MIN_OBSERVATION = 0.6  # min available quiet weight to dare say "no change"

# Numeric channels: significant if delta > idle_rate * elapsed * factor + floor
NUMERIC_NOISE_FACTOR = 3.0
NUMERIC_NOISE_FLOOR = 5.0

# Runtime-API getters: read-only-named methods only; anything that smells
# like an action verb is never called during a snapshot.
_GETTER_NAME = re.compile(r"^(get|is|has|current|fetchState)", re.I)
_ACTION_NAME = re.compile(
    r"load|set|change|select|toggle|play|start|stop|open|close|apply|reset|"
    r"capture|save|delete|remove|add|update|animate|rotate|zoom|move",
    re.I,
)

# ── Session-scoped slow-getter registry ─────────────────────────────────────
# Keyed by the driver object itself via a weak reference, not by id(driver):
# CPython reuses memory addresses after garbage collection, so an
# id()-keyed dict risks a brand-new, unrelated driver colliding with a
# stale entry left behind by a previously-closed one — silently inheriting
# an exclusion set that has nothing to do with it. WeakKeyDictionary keys on
# the object's actual identity (safe from address reuse) and automatically
# drops the entry the moment the driver is garbage-collected, so this
# registry never accumulates entries for closed sessions either. Verified
# both a real Playwright Page and this repo's FakePlaywrightPage test
# double support weakref (neither defines __slots__ without __weakref__).
# Lives entirely in this module, no new field needed on any other object
# (e.g. discovery/one3d_inventory.py's inventory dataclass stays untouched).
# Shared by every VerificationEngine constructed against the same driver,
# for the lifetime of that driver/session — a getter proven slow by ANY
# engine instance (any plugin's own verification) is never re-tried by any
# other instance for the rest of the session.
#
# Also holds _CANVAS_SENTINEL (2026-08-01): the canvas channel's readPixels/
# toDataURL sample can pay the exact same kind of pathological, driver-
# dependent one-off cost a slow runtime-API getter can (see _SNAPSHOT_JS's
# own canvas comment) — reusing this same set for that one extra string
# value means a canvas read proven slow on ANY engine instance is likewise
# never retried by any other instance sharing this driver. Safe to share
# the set with the getter names: they're drawn from a disjoint namespace
# (getter names never equal "__canvas__") and every consumer either checks
# membership of one specific name (getters) or of _CANVAS_SENTINEL alone
# (canvas) — the two never need to be told apart.
_SLOW_GETTERS: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()

_CANVAS_SENTINEL = "__canvas__"


def _slow_getters_for(driver: Any) -> set:
    return _SLOW_GETTERS.setdefault(driver, set())


def seed_unserializable_getters(driver: Any, names) -> None:
    """Pre-seed this driver's shared exclusion registry with getter names
    an adapter has already PROVEN, via direct live measurement (never
    assumed), can never produce a comparable value — typically because
    JSON.stringify() on their return value always throws (a circular
    reference or an over-size structure), so every capture would
    otherwise pay the real cost of discovering that and record a fixed,
    information-free placeholder instead of real evidence (see
    _API_SNAPSHOT_JS's own handling of a stringify failure).

    A name seeded here is excluded identically to one this engine
    discovers reactively via the slow-getter timing check in snapshot()
    — same registry, same `_active_getters` filtering, same "excluded for
    the rest of this session" contract — just without paying that one
    discovery cost first. This module never calls its own function and
    never hardcodes a getter name anywhere else: only a caller holding
    adapter-declared, evidence-backed names (adapters.base.
    ConfiguratorAdapter.known_unserializable_getters, seeded from
    discovery/variant_discovery.py right after that adapter's sniff()
    matches) has any business calling this — keeping this module itself
    site-agnostic."""
    if names:
        _slow_getters_for(driver).update(names)


# ── JS payloads ──────────────────────────────────────────────────────────────
_INSTALL_JS = r"""
() => {
/* __UCIP_VERIF_INSTALL__ */
if (!window.__ucipVerif) {
    window.__ucipVerif = { mutations: 0 };
    try {
        new MutationObserver(function (ms) {
            window.__ucipVerif.mutations += ms.length;
        }).observe(document.documentElement,
                   { subtree: true, childList: true, attributes: true,
                     characterData: true });
    } catch (e) { window.__ucipVerif.mutations = null; }
}
return true;
}
"""

_SNAPSHOT_JS = r"""
(includeCanvas) => {
/* __UCIP_SNAPSHOT__ */
function djb2(str) {
    let h = 5381;
    for (let i = 0; i < str.length; i++) h = ((h << 5) + h + str.charCodeAt(i)) | 0;
    return h;
}
const out = {};

// url — routing/hash changes
try { out.url = location.href; } catch (e) { out.url = null; }

// text — visible text/spec/price updates (hashed; capped for huge pages)
try {
    const t = (document.body.innerText || '').slice(0, 200000);
    out.text = t ? djb2(t) : null;
} catch (e) { out.text = null; }

// aria — accessibility selection state
try {
    const sel = [...document.querySelectorAll(
        "[aria-selected='true'], [aria-pressed='true'], [aria-checked='true'], " +
        "[aria-current]"
    )];
    out.aria = djb2(sel.map(el =>
        el.tagName + '|' + (el.getAttribute('class') || '') + '|' +
        (el.innerText || '').slice(0, 40)
    ).join('~'));
} catch (e) { out.aria = null; }

// dom_shape — node count bucket + tag histogram
try {
    const els = document.querySelectorAll('*');
    const hist = {};
    els.forEach(el => { hist[el.tagName] = (hist[el.tagName] || 0) + 1; });
    const top = Object.entries(hist).sort((a, b) => b[1] - a[1]).slice(0, 12)
        .map(([t, c]) => t + ':' + c).join('|');
    out.dom_shape = els.length + '#' + djb2(top);
} catch (e) { out.dom_shape = null; }

// canvas — per-canvas signature. WebGL canvases: a 5-region readPixels
// sample (4 corners + center, 8x8 each) instead of toDataURL(). Replaces
// the prior toDataURL()-based signature (root-caused live: under
// software-rendered/SwiftShader WebGL, toDataURL() forces a one-time
// per-frame GPU/software-rasterizer synchronization that can cost
// anywhere from ~2s to several minutes, scaling with how much data is
// read back -- not with JPEG encoding, which measured at 30-80ms once
// that sync had already happened; readPixels() pays the same per-frame
// sync, but reading a handful of small regions instead of the full
// framebuffer keeps it in the tens-of-ms range). Validated equivalent
// via an 11-pair live A/B comparison against the prior signature (colors/
// doors/hotspots, idle + real interactions): 100% verdict agreement, 0
// disagreements, 0 false positives/negatives -- see the 2026-07-31
// design review.
//
// IMPORTANT, found after implementation (2026-07-31): the expected
// runtime win from this change did NOT materialize under realistic
// conditions. Direct instrumentation of a real post-color-change capture
// showed canvas_region_ms=[307141.6, 14.3, 14.7, 0.7, 0.4] -- the FIRST
// readPixels() call alone cost ~307s; only the following four (same
// already-synced buffer) were cheap. The synchronization cost that made
// toDataURL() slow is paid by the FIRST read of ANY kind after a new
// frame, independent of how much data that read actually asks for --
// it is driven by the render/command-queue backlog at read time, not by
// region size, so no in-page technique (which pixel-reading call, how
// much data it asks for) can avoid it. RESOLVED at the Python layer
// instead (2026-08-01): `includeCanvas` (false once VerificationEngine.
// snapshot() has measured this driver's canvas read as pathologically
// slow) mirrors the exact same session-wide slow-getter exclusion
// already applied to api_state below -- the first post-change read still
// pays the sync cost once (there is no way to know in advance it will be
// slow), but every later snapshot for the rest of this browser session,
// across every VerificationEngine/StateCapture instance sharing this
// driver, skips the canvas read entirely instead of paying it again.
// Timed here (canvas_ms) so Python can make that call; skipped entirely
// (near-zero cost) once includeCanvas is false.
const canvas_t0 = performance.now();
if (!includeCanvas) {
    out.canvas = null;
} else {
try {
    const sigs = [...document.querySelectorAll('canvas')].map(c => {
        let gl = null;
        try { gl = c.getContext('webgl2') || c.getContext('webgl'); } catch (e) { gl = null; }
        if (!gl) {
            try { return String(c.toDataURL('image/jpeg', 0.15).length); }
            catch (e) { return 'x'; }
        }
        try {
            const w = gl.drawingBufferWidth, h = gl.drawingBufferHeight;
            const regions = [
                [0, 0], [Math.max(w - 8, 0), 0],
                [0, Math.max(h - 8, 0)], [Math.max(w - 8, 0), Math.max(h - 8, 0)],
                [Math.max(Math.floor(w / 2) - 4, 0), Math.max(Math.floor(h / 2) - 4, 0)],
            ];
            const px = new Uint8Array(8 * 8 * 4);
            const sums = regions.map(([rx, ry]) => {
                try {
                    gl.readPixels(rx, ry, 8, 8, gl.RGBA, gl.UNSIGNED_BYTE, px);
                    let sum = 0;
                    for (let i = 0; i < px.length; i++) sum += px[i];
                    return sum;
                } catch (e) { return 'x'; }
            });
            return sums.join(',');
        } catch (e) { return 'x'; }
    });
    out.canvas = sigs.length ? sigs.join('|') : null;
} catch (e) { out.canvas = null; }
}
out.canvas_ms = performance.now() - canvas_t0;

// resources — network activity (cumulative resource-timing entry count)
try { out.resources = performance.getEntriesByType('resource').length; }
catch (e) { out.resources = null; }

// mutations — cumulative MutationObserver count (installed separately)
try {
    out.mutations = window.__ucipVerif ? window.__ucipVerif.mutations : null;
} catch (e) { out.mutations = null; }

return out;
}
"""

_API_SNAPSHOT_JS = r"""
([globalName, getters]) => {
/* __UCIP_API_SNAPSHOT__ */
const api = window[globalName];
if (!api) return null;
const values = {};
const durations = {};
const unserializable = [];
for (const name of getters) {
    const t0 = performance.now();
    try {
        const v = api[name];
        let val;
        if (typeof v === 'function') {
            if (v.length !== 0) continue;   // needs args — never guess them
            val = v.call(api);
        } else {
            val = v;
        }
        let s;
        try {
            s = JSON.stringify(val);
        } catch (e) {
            // A circular reference or an over-large structure (RangeError:
            // Invalid string length) means this getter's value can never be
            // captured as real, comparable evidence — String(val) on a
            // plain object degrades to the literal, CONSTANT "[object
            // Object]" for every capture regardless of the object's actual
            // (unreachable) content, which would silently masquerade as a
            // real, comparison-ready value forever after (Performance/
            // Evidence-Quality Investigation, 2026-08-03: confirmed live —
            // a fabricated placeholder is exactly the false-assumption
            // class this engine's other channels already refuse to
            // produce, e.g. see webgl_scene's "never a fabricated 0").
            // null (unavailable) is the honest result, identical to how
            // every other channel already reports "couldn't get a value."
            unserializable.push(name);
            s = undefined;
        }
        if (typeof s === 'string' && s.length > 500) s = s.slice(0, 500);
        values[name] = s === undefined ? null : s;
    } catch (e) { /* getter threw — skip, never fatal */ }
    finally {
        durations[name] = performance.now() - t0;
    }
}
return { values, durations, unserializable };
}
"""


# ── Result model ─────────────────────────────────────────────────────────────
@dataclass
class ChannelEvidence:
    channel: str
    weight: float
    changed: bool
    detail: str = ""
    # Step 3 (Functional Outcome roadmap): None when no target was supplied
    # for this channel — the overwhelmingly common case, and the ONLY case
    # before this field existed. True/False only when a caller passed
    # target_values (see assess()/verify() below). Purely observational:
    # never read by the CONFIRMED/REJECTED/INCONCLUSIVE verdict logic below,
    # so its presence cannot change any existing verdict, with or without a
    # target ever supplied.
    matched_target: Optional[bool] = None

    def to_dict(self) -> Dict[str, Any]:
        return {"channel": self.channel, "weight": self.weight,
                "changed": self.changed, "detail": self.detail,
                "matched_target": self.matched_target}


def matches_target(actual: Any, target: Any) -> bool:
    """True if `actual` satisfies `target`. A dict target against a dict
    actual is a SUBSET match — every key/value in `target` must appear in
    `actual` — so a caller can target one specific runtime-API getter's
    value inside api_state's {getter: value} dict without predicting every
    other getter's value. Otherwise a direct equality check. Never raises:
    a malformed comparison degrades to False, never an exception into
    assess() (or any other caller — this is a public, standalone utility,
    reused as-is by engines/functional_outcome/oracles/target_match.py,
    not duplicated there, since that module already legitimately depends
    on this one)."""
    try:
        if isinstance(target, dict) and isinstance(actual, dict):
            return all(actual.get(k) == v for k, v in target.items())
        return actual == target
    except Exception:
        return False


@dataclass
class VerificationResult:
    verdict: str                       # confirmed | rejected | inconclusive
    confidence: float                  # summed evidence weights, capped at 1.0
    evidence: List[ChannelEvidence] = field(default_factory=list)
    channels_noisy: List[str] = field(default_factory=list)
    channels_unavailable: List[str] = field(default_factory=list)
    reason: str = ""
    failure_reason: str = ""
    duration_s: float = 0.0

    @property
    def confirmed(self) -> bool:
        return self.verdict == CONFIRMED

    def channels_used(self) -> List[str]:
        return [e.channel for e in self.evidence if e.changed]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "verdict": self.verdict,
            "confidence": round(self.confidence, 3),
            "evidence": [e.to_dict() for e in self.evidence],
            "channels_used": self.channels_used(),
            "channels_noisy": self.channels_noisy,
            "channels_unavailable": self.channels_unavailable,
            "reason": self.reason,
            "failure_reason": self.failure_reason,
            "duration_s": round(self.duration_s, 2),
        }


# ── Engine ───────────────────────────────────────────────────────────────────
class VerificationEngine:
    """Weighted multi-channel change verification for one browser session.

    Usage:
        engine = VerificationEngine(driver, api_inventory=inv, logger=log)
        result = engine.verify(lambda: picker.select("Variant X"))
        if result.confirmed: ...

    Calibration (idle-noise measurement) runs once per instance and is
    reused across verify() calls, so verifying two candidate options costs
    one calibration.
    """

    def __init__(
        self,
        driver,
        api_global: str = "ONE3D",
        api_inventory=None,          # Optional[discovery.one3d_inventory.One3DInventory]
        logger=None,
        max_wait: Optional[float] = None,
        poll_interval: Optional[float] = None,
        idle_window: Optional[float] = None,
        slow_getter_threshold_ms: Optional[float] = None,
    ) -> None:
        from config.settings import Settings
        cfg = Settings()
        self._driver = driver
        self._logger = logger
        self._api_global = api_global
        # Fixed for this instance's lifetime — the raw name-pattern
        # candidate list. Which of these are actually called on any given
        # verify() cycle is decided fresh each time from the shared
        # slow-getter registry (see verify() below), never mutated here.
        self._candidate_getters = self._select_getters(api_inventory)
        self._max_wait = float(max_wait if max_wait is not None
                               else cfg.get("verification.max_wait", 12.0))
        self._poll = float(poll_interval if poll_interval is not None
                           else cfg.get("verification.poll_interval", 0.4))
        self._idle_window = float(idle_window if idle_window is not None
                                  else cfg.get("verification.idle_window", 0.6))
        self._slow_getter_threshold_ms = float(
            slow_getter_threshold_ms if slow_getter_threshold_ms is not None
            else cfg.get("verification.slow_getter_threshold_ms", 8000.0)
        )
        self._installed = False
        # Calibration state (lazily computed, reused across verify() calls)
        self._noisy: Optional[set] = None
        self._idle_rates: Dict[str, float] = {}
        # webgl_scene channel: presence checked once, lazily, on first
        # snapshot() (mirrors _install()'s own lazy-on-first-use pattern —
        # this is the one other piece of per-instance state that needs a
        # driver round trip, so it can't be decided eagerly in __init__
        # the way _getters is).
        self._webgl_js_exec = webgl_bridge.make_js_exec(driver)
        self._webgl_checked = False
        self._webgl_available = False
        # Canvas channel: mirrors the getter mechanism's per-instance cache
        # (self._active_getters) — flipped False the moment THIS instance's
        # own snapshot() measures a slow canvas read, so every later
        # snapshot on this instance skips it without re-checking the shared
        # registry. A fresh instance still starts True and is gated by the
        # shared _slow_getters_for() check inside snapshot() itself, so it
        # correctly inherits an exclusion another instance already found.
        self._canvas_active = True
        # Window-scoped state — see the module docstring's "Frozen windows"
        # section and _begin_frozen_window()/_end_frozen_window() below.
        # Initialised here too (filtered against the shared registry, same
        # expression _begin_frozen_window() uses) so snapshot() stays safely
        # callable even before any window has ever been opened on this
        # instance — a freshly-constructed engine used for a single, bare,
        # uncompared read (discovery/api_variant_picker.py's
        # _current_variant_name()) still starts already knowing what any
        # earlier window on this same driver proved slow.
        self._active_getters: List[str] = [
            g for g in self._candidate_getters if g not in _slow_getters_for(driver)
        ]
        self._newly_slow_this_cycle: set = set()
        self._freeze_active: bool = False

    # ── Getter selection (Runtime API Inventory gate) ─────────────────────
    @staticmethod
    def _select_getters(inventory) -> List[str]:
        """Only read-only-named, inventory-verified methods participate.
        Arity is re-checked in the page (function.length === 0) so a getter
        that needs arguments is never called with guessed ones."""
        if inventory is None:
            return []
        methods = getattr(inventory, "methods", None) or set()
        return sorted(
            m for m in methods
            if _GETTER_NAME.match(m) and not _ACTION_NAME.search(m)
        )

    # ── Snapshots ──────────────────────────────────────────────────────────
    def _install(self) -> None:
        if self._installed:
            return
        try:
            self._driver.evaluate(_INSTALL_JS)
        except Exception:
            pass  # mutation channel will just report unavailable
        self._installed = True

    def snapshot(self) -> Dict[str, Any]:
        """One combined reading of every channel. A channel that can't be
        read is None (unavailable) — never an exception.

        Canvas read-back health (2026-08-01): the canvas channel's JS
        payload times its own read (see _SNAPSHOT_JS's `canvas_ms`) exactly
        the way _API_SNAPSHOT_JS already times each getter below — a canvas
        read measured over `slow_getter_threshold_ms` immediately (not
        deferred to a verify()-cycle boundary — this method is also called
        directly by engines/functional_outcome/state_capture.py's
        StateCapture.capture(), which never calls verify() at all) disables
        the canvas channel for the rest of THIS instance's life and records
        it in the same shared, per-driver registry the getter mechanism
        uses, so every OTHER VerificationEngine/StateCapture sharing this
        driver skips it too from that point on. The first post-change read
        still pays the real cost once per session (there is no way to know
        in advance a read will be slow) — every later read, on any
        instance, does not.

        Runtime-API getter health (revised 2026-08-02): unlike canvas, a
        getter's exclusion is propagated immediately ONLY when no frozen
        window is open on this instance (see the module docstring's
        "Frozen windows" section) — a getter is one key among many in the
        api_state dict, so shrinking it mid-comparison changes that dict's
        shape, not just its availability, and reads as a false "changed"
        signal. While a window is open, this method only records what it
        measured (_record_durations()) and leaves _active_getters/the
        shared registry untouched; _begin_frozen_window()/
        _end_frozen_window() own the reduction at the window's own
        boundaries instead."""
        self._install()
        include_canvas = (
            self._canvas_active and _CANVAS_SENTINEL not in _slow_getters_for(self._driver)
        )
        snap: Dict[str, Any] = {}
        try:
            raw = self._driver.evaluate(_SNAPSHOT_JS, include_canvas)
        except Exception:
            raw = None
        if isinstance(raw, dict):
            canvas_ms = raw.get("canvas_ms")
            snap.update({k: v for k, v in raw.items() if k != "canvas_ms"})
            if include_canvas and isinstance(canvas_ms, (int, float)) \
                    and canvas_ms > self._slow_getter_threshold_ms:
                self._canvas_active = False
                _slow_getters_for(self._driver).add(_CANVAS_SENTINEL)
                if self._logger:
                    self._logger.info(
                        f"Verification: canvas read-back measured {canvas_ms:.0f}ms "
                        f"(> {self._slow_getter_threshold_ms:.0f}ms threshold) — "
                        "excluding the canvas channel for the rest of this session "
                        "(other channels continue to carry verification)",
                        module="VERIFY",
                    )
        else:
            snap.update({k: None for k in (*EQUALITY_CHANNELS, *NUMERIC_CHANNELS)
                         if k not in ("api_state", "webgl_scene")})

        if self._active_getters:
            # Diagnostics only (Performance Investigation, 2026-08-03): this
            # call is a single synchronous round trip — Playwright's sync
            # evaluate() has no timeout parameter (see module docstring), so
            # if any getter in `self._active_getters` is pathologically slow
            # this whole call blocks for its real, unbounded duration before
            # the per-getter `durations` dict below even exists to explain
            # why. Logging the wall-clock cost of the call itself (not just
            # the after-the-fact per-getter breakdown) is what makes that
            # stall diagnosable from the logs alone, instead of only
            # inferable from a gap between two unrelated log lines.
            _api_call_t0 = time.perf_counter()
            try:
                api_raw = self._driver.evaluate(
                    _API_SNAPSHOT_JS, [self._api_global, self._active_getters])
            except Exception:
                api_raw = None
            _api_call_elapsed = time.perf_counter() - _api_call_t0
            if self._logger and _api_call_elapsed * 1000.0 > self._slow_getter_threshold_ms:
                self._logger.info(
                    f"Verification: runtime-API snapshot ({len(self._active_getters)} "
                    f"getter(s)) took {_api_call_elapsed:.1f}s — see the next log line "
                    "for which getter(s), if any, are newly identified as slow",
                    module="VERIFY",
                )
            values = api_raw.get("values") if isinstance(api_raw, dict) else None
            snap["api_state"] = values if isinstance(values, dict) and values else None
            unserializable = api_raw.get("unserializable") if isinstance(api_raw, dict) else None
            if isinstance(unserializable, list) and unserializable and self._logger:
                self._logger.info(
                    "Verification: getter(s) "
                    f"{sorted(unserializable)} returned a value JSON.stringify() "
                    "cannot serialize (circular reference or over-size) — recorded "
                    "as unavailable (null) rather than a fabricated placeholder "
                    "string for this snapshot",
                    module="VERIFY",
                )
            durations = api_raw.get("durations") if isinstance(api_raw, dict) else None
            if isinstance(durations, dict):
                # Getter health (revised 2026-08-02): _record_durations()
                # always accumulates into _newly_slow_this_cycle, window or
                # not — that bookkeeping is cheap and never wrong. Whether
                # a newly-discovered getter is ALSO propagated right now
                # (shared registry + this instance's own _active_getters)
                # depends entirely on whether a frozen window is open:
                #
                #   * No window open (a bare, uncompared read — e.g.
                #     discovery/api_variant_picker.py's
                #     _current_variant_name()): propagate immediately.
                #     Nothing here depends on this snapshot's shape staying
                #     stable against any other snapshot, so there is no
                #     reason to wait.
                #   * A window IS open (verify(), a StateCapture batch, or
                #     toggles.py's fallback — see the module docstring):
                #     do NOT touch _active_getters or the shared registry.
                #     _begin_frozen_window()/_end_frozen_window() own that
                #     transition at the window's own boundaries, so every
                #     snapshot inside one window agrees on an identical
                #     getter set no matter how many of them measure
                #     something newly slow.
                before_slow = set(self._newly_slow_this_cycle)
                self._record_durations(durations)
                if not self._freeze_active:
                    newly_slow_now = self._newly_slow_this_cycle - before_slow
                    if newly_slow_now:
                        _slow_getters_for(self._driver).update(newly_slow_now)
                        self._active_getters = [
                            g for g in self._active_getters if g not in newly_slow_now
                        ]
                        if self._logger:
                            # Diagnostics only (Performance Investigation,
                            # 2026-08-03): the measured ms per getter was
                            # already computed above (`durations`) but never
                            # surfaced — without it, a live log only ever
                            # showed THAT a getter was excluded, never how
                            # slow it actually was, making a real stall
                            # indistinguishable from a borderline one at a
                            # glance.
                            measured = ", ".join(
                                f"{g}={durations.get(g, 0):.0f}ms" for g in sorted(newly_slow_now)
                            )
                            self._logger.info(
                                "Verification: excluding slow runtime-API getter(s) for "
                                f"the rest of this session — {sorted(newly_slow_now)} "
                                f"({measured})",
                                module="VERIFY",
                            )
        else:
            snap["api_state"] = None

        self._ensure_webgl_checked()
        snap["webgl_scene"] = (
            self._read_webgl_scene_value() if self._webgl_available else None
        )

        snap["_t"] = time.monotonic()
        return snap

    def _record_durations(self, durations: Dict[str, Any]) -> None:
        """Mark any getter whose measured duration (this snapshot, this
        call only) exceeded the configured threshold, into
        `_newly_slow_this_cycle`. Always runs, window or not — this method
        itself never touches `_active_getters` or the shared registry;
        see snapshot()'s docstring for what happens with what this
        accumulates, and calibrate()'s docstring for the one additional,
        narrower exception it applies on top of this."""
        for name, duration_ms in durations.items():
            if isinstance(duration_ms, (int, float)) and duration_ms > self._slow_getter_threshold_ms:
                self._newly_slow_this_cycle.add(name)

    # ── webgl_scene channel (FOVE Integration, 2026-07-21) ────────────────
    def _ensure_webgl_checked(self) -> None:
        """One-time, lazy WebGL-presence check — a page with no WebGL
        canvas at all pays this cost exactly once per VerificationEngine
        instance, then reports unavailable on every later snapshot() for
        free. Mirrors _install()'s lazy-on-first-use pattern; unlike
        _getters (decided eagerly in __init__ from the passed-in
        inventory, no driver round trip needed), this needs a live page
        read, so it can't be resolved any earlier than first use."""
        if self._webgl_checked:
            return
        self._webgl_checked = True
        try:
            self._webgl_available = webgl_detector.detect(self._webgl_js_exec).present
        except Exception:
            self._webgl_available = False

    def _read_webgl_scene_value(self) -> Optional[float]:
        """webgl_scene's raw channel value: the reachable engine
        renderer's own cumulative geometry+texture registration count —
        read via discovery/webgl/renderer.py, the exact same call
        plugins/validators/webgl.py's draw_calls_observed check already
        uses. Engine-agnostic by construction (renderer.py/locator.py's
        own duck-typing, nothing OEM- or site-specific here). None
        (unavailable) whenever no such renderer is reachable — never a
        fabricated 0; NUMERIC_CHANNELS' assess()/compare_channel() paths
        already treat None as "contributes nothing", identical to every
        other channel's absence. Never raises."""
        try:
            info = webgl_renderer.read(self._webgl_js_exec)
        except Exception:
            return None
        if info.stats_source == "unavailable":
            return None
        return float((info.geometries or 0) + (info.textures_used or 0))

    # ── Calibration ────────────────────────────────────────────────────────
    def calibrate(self, *, allow_getter_reduction: bool = True) -> Dict[str, Any]:
        """Measure idle noise: equality channels that change with no
        interaction are marked noisy (excluded); numeric channels get an
        idle growth rate. Returns the second snapshot (freshest baseline).

        A getter this very first snapshot just measured as slow is, by
        default, excluded from THIS engine instance's active getter set
        immediately — not left in place until the window's own close — and
        s1 is cheaply re-taken against the now-reduced set (fixed
        2026-07-30: previously the exclusion only took effect starting the
        NEXT window, so a newly-discovered slow getter — see this module's
        docstring, one confirmed live at ~50s per call — was still called
        again for s2 below and again for the caller's own after-snapshot:
        one slow call becoming a multi-minute stall inside a single first
        window). This is safe precisely because s1 is calibrate()'s OWN
        first snapshot in the window — nothing else has been captured yet
        for the caller to hold onto, so re-taking s1 before returning
        cannot desync against anything.

        `allow_getter_reduction=False` (plugins/validators/toggles.py's
        multi-channel fallback) disables that redo: it calls calibrate()
        AFTER already capturing and retaining its own baseline snapshot
        earlier in the same window — the exact case above's safety
        argument doesn't hold for it, since redoing s1 here would shrink
        _active_getters out from under that earlier, already-retained
        snapshot and desync its shape against everything captured after.
        With reduction disabled, a getter discovered slow here is still
        recorded (via snapshot()'s own _record_durations() call) and still
        excluded once the window closes — it just isn't paid for one fewer
        time within this specific window. verify()'s own usage (the only
        other caller) is always calibrate()'s first snapshot in its
        window, so its default of True is unaffected by this parameter's
        existence."""
        s1 = self.snapshot()
        if allow_getter_reduction and self._newly_slow_this_cycle:
            self._active_getters = [
                g for g in self._active_getters
                if g not in self._newly_slow_this_cycle
            ]
            s1 = self.snapshot()
        time.sleep(self._idle_window)
        s2 = self.snapshot()
        elapsed = max(s2["_t"] - s1["_t"], 1e-3)

        noisy = set()
        rates: Dict[str, float] = {}
        for ch in EQUALITY_CHANNELS:
            if s1.get(ch) is not None and s2.get(ch) is not None and s1[ch] != s2[ch]:
                noisy.add(ch)
        for ch in NUMERIC_CHANNELS:
            v1, v2 = s1.get(ch), s2.get(ch)
            if isinstance(v1, (int, float)) and isinstance(v2, (int, float)):
                rates[ch] = max(v2 - v1, 0) / elapsed

        self._noisy = noisy
        self._idle_rates = rates
        if self._logger and noisy:
            self._logger.info(
                f"Verification calibration: noisy channel(s) excluded — {sorted(noisy)}",
                module="VERIFY",
            )
        return s2

    # ── Assessment ─────────────────────────────────────────────────────────
    def assess(
        self,
        before: Dict[str, Any],
        after: Dict[str, Any],
        target_values: Optional[Dict[str, Any]] = None,
    ) -> VerificationResult:
        """Compare two snapshots into a weighted verdict.

        `target_values`, when supplied, is an OPTIONAL {channel: expected
        value} map — e.g. {"api_state": {"getCurrentColor": "Red"}} or
        {"url": "https://.../red"}. For each channel with a supplied
        target, the resulting ChannelEvidence additionally records whether
        the AFTER value matches that target (see `matches_target`). This
        answers "did it change to X", not just "did it change" — but it is
        purely additive: matched_target is never read below, so the
        CONFIRMED/REJECTED/INCONCLUSIVE verdict is identical whether or not
        a target was supplied, always. No existing caller passes this
        parameter yet.

        api_state's `before`/`after` dicts are always built from the same
        frozen getter set within one verify() cycle (see verify()), so a
        plain equality comparison here — same as every other equality
        channel — stays correct without needing to intersect keys.
        """
        noisy = self._noisy or set()
        evidence: List[ChannelEvidence] = []
        unavailable: List[str] = []
        elapsed = max(after.get("_t", 0) - before.get("_t", 0), 1e-3)
        targets = target_values or {}

        for ch, weight in EQUALITY_CHANNELS.items():
            b, a = before.get(ch), after.get(ch)
            if b is None or a is None:
                unavailable.append(ch)
                continue
            if ch in noisy:
                continue
            changed = b != a
            matched_target = matches_target(a, targets[ch]) if ch in targets else None
            detail = "value changed" if changed else "no change"
            evidence.append(ChannelEvidence(ch, weight, changed, detail,
                                            matched_target=matched_target))

        for ch, weight in NUMERIC_CHANNELS.items():
            b, a = before.get(ch), after.get(ch)
            if not isinstance(b, (int, float)) or not isinstance(a, (int, float)):
                unavailable.append(ch)
                continue
            delta = a - b
            threshold = (self._idle_rates.get(ch, 0.0) * elapsed * NUMERIC_NOISE_FACTOR
                         + NUMERIC_NOISE_FLOOR)
            changed = delta > threshold
            evidence.append(ChannelEvidence(
                ch, weight, changed,
                f"delta={delta:.0f} threshold={threshold:.0f}"))

        changed_weight = sum(e.weight for e in evidence if e.changed)
        observed_weight = sum(e.weight for e in evidence)
        confidence = min(changed_weight, 1.0)
        changed_channels = [e.channel for e in evidence if e.changed]

        if changed_weight >= CONFIRM_WEIGHT:
            verdict, reason, failure = CONFIRMED, (
                f"independent evidence from {changed_channels} "
                f"(weight {changed_weight:.2f} ≥ {CONFIRM_WEIGHT})"
            ), ""
        elif changed_weight == 0 and observed_weight >= REJECT_MIN_OBSERVATION:
            verdict, reason = REJECTED, ""
            failure = (
                f"no change on any quiet channel "
                f"(observation weight {observed_weight:.2f})"
            )
        else:
            verdict, reason = INCONCLUSIVE, ""
            if changed_weight > 0:
                failure = (
                    f"weak evidence only: {changed_channels} "
                    f"(weight {changed_weight:.2f} < {CONFIRM_WEIGHT})"
                )
            else:
                failure = (
                    f"insufficient observation power "
                    f"(quiet channels weight {observed_weight:.2f} < "
                    f"{REJECT_MIN_OBSERVATION}; noisy={sorted(noisy)}, "
                    f"unavailable={unavailable})"
                )

        return VerificationResult(
            verdict=verdict, confidence=confidence, evidence=evidence,
            channels_noisy=sorted(noisy), channels_unavailable=unavailable,
            reason=reason, failure_reason=failure,
        )

    # ── Frozen windows (see module docstring) ──────────────────────────────
    def _begin_frozen_window(self) -> None:
        """Open a frozen window: fix `_active_getters` from the shared,
        session-wide registry as of this instant, and reset the cycle-local
        newly-slow accumulator. From here until `_end_frozen_window()`,
        snapshot() only records what it measures — it never shrinks
        `_active_getters` or writes the shared registry itself, so every
        snapshot taken inside this window agrees on an identical getter
        set. Callers: verify() (one window per call), StateCapture (one
        window per capability execution — see its own module docstring),
        and plugins/validators/toggles.py's multi-channel fallback (one
        window around its own hand-rolled snapshot/calibrate/assess
        sequence).

        Not reentrant: opening a second window on an instance whose first
        window is still open would reset `_active_getters`/the newly-slow
        accumulator out from under it, and the inner window's own close
        would end the outer one's protection too. No caller today shares
        one VerificationEngine between two overlapping windows (every
        StateCapture builds or receives one engine used for exactly one
        batch), so this is a documented constraint, not a runtime check —
        a future caller that shares an engine across overlapping windows
        would need its own reference-counting scheme on top of this."""
        exclusions = _slow_getters_for(self._driver)
        self._active_getters = [g for g in self._candidate_getters if g not in exclusions]
        self._newly_slow_this_cycle = set()
        self._freeze_active = True

    def _end_frozen_window(self) -> None:
        """Close a frozen window: merge whatever this window discovered
        into the shared, session-wide registry exactly once, so the NEXT
        window opened by ANY VerificationEngine sharing this driver starts
        already excluding it. Safe to call even if nothing was discovered
        (no-op merge) or if no window was open (idempotent — just clears
        the flag).

        Also refreshes THIS instance's own `_active_getters` from the
        registry immediately (the same expression _begin_frozen_window()
        uses) — without this, a getter just merged above would still sit
        in `_active_getters` until something else recomputed it, so a
        bare snapshot() call made on this same instance right after
        close(), before any new window opens, would request it one more
        time before self-correcting. Cheap (no driver round trip) and
        makes this instance's state consistent with the registry the
        instant a window closes, not just at the next window's start."""
        if self._newly_slow_this_cycle:
            _slow_getters_for(self._driver).update(self._newly_slow_this_cycle)
            if self._logger:
                self._logger.info(
                    "Verification: excluding slow runtime-API getter(s) for "
                    f"the rest of this session — {sorted(self._newly_slow_this_cycle)}",
                    module="VERIFY",
                )
            self._newly_slow_this_cycle = set()
            exclusions = _slow_getters_for(self._driver)
            self._active_getters = [g for g in self._active_getters if g not in exclusions]
        self._freeze_active = False

    # ── Full verify flow ───────────────────────────────────────────────────
    def verify(
        self,
        action: Callable[[], Any],
        target_values: Optional[Dict[str, Any]] = None,
    ) -> VerificationResult:
        """Calibrate (first call only) → snapshot → action → adaptive poll.

        Returns as soon as evidence reaches CONFIRMED; otherwise keeps
        polling until max_wait (a 3D model swap legitimately takes long),
        then returns the final REJECTED/INCONCLUSIVE assessment.

        `target_values` is optional and passed straight through to every
        assess() call below — see assess()'s docstring. Omitting it (every
        existing call site) is identical to today's behavior.

        Getter-health bookkeeping: this whole call is one frozen window
        (_begin_frozen_window()/_end_frozen_window(), see the module
        docstring's "Frozen windows" section) — the active getter set is
        fixed at the top of this call and never shrinks until it returns,
        so every snapshot taken here (calibrate's, the before, every poll)
        agrees on which getters are in play; assess()'s api_state
        comparison never needs an intersection-based key comparison. The
        one exception is calibrate()'s own optional, narrower correction
        (see its docstring) for a getter its own first snapshot just
        measured as slow — safe only because nothing else has been
        captured yet in this window at that point. Whatever this window
        discovers is merged into the shared registry in `finally`, once,
        after the verdict is already decided — visible to the next window
        on this or any other VerificationEngine sharing this driver, never
        to this one already in flight.
        """
        t0 = time.monotonic()
        self._begin_frozen_window()
        try:
            if self._noisy is None:
                before = self.calibrate()
            else:
                before = self.snapshot()

            try:
                action_ok = action()
            except Exception as exc:
                on_low_confidence("verification", 0.0, reason=f"action raised: {exc}",
                                   driver=self._driver)
                return VerificationResult(
                    verdict=REJECTED, confidence=0.0,
                    reason="", failure_reason=f"action raised: {exc}",
                    duration_s=time.monotonic() - t0,
                )
            if action_ok is False:
                on_low_confidence("verification", 0.0, reason="action reported failure",
                                   driver=self._driver)
                return VerificationResult(
                    verdict=REJECTED, confidence=0.0,
                    reason="", failure_reason="action reported failure",
                    duration_s=time.monotonic() - t0,
                )

            deadline = time.monotonic() + self._max_wait
            result = self.assess(before, self.snapshot(), target_values=target_values)
            while not result.confirmed and time.monotonic() < deadline:
                time.sleep(self._poll)
                result = self.assess(before, self.snapshot(), target_values=target_values)

            result.duration_s = time.monotonic() - t0
            if self._logger:
                self._logger.info(
                    f"Verification {result.verdict.upper()} "
                    f"(confidence={result.confidence:.2f}, "
                    f"channels={result.channels_used() or 'none'}, "
                    f"{result.duration_s:.1f}s)",
                    module="VERIFY",
                )
            on_low_confidence("verification", result.confidence,
                               reason=result.reason or result.failure_reason,
                               driver=self._driver)
            if result.verdict == INCONCLUSIVE:
                on_inconclusive("verification", reason=result.reason or result.failure_reason,
                                 confidence=result.confidence, driver=self._driver)
            return result
        finally:
            self._end_frozen_window()
