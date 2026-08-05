# WebGL Runtime Layer — Integration Plan (Phase 1: Research + Design Only)

**Status:** Historical — WebGL integration planning record, background for (and preceding) the shipped WebGL Runtime Layer. See `docs/WEBGL_LAYER_ARCHITECTURE.md` for current reference.

**Baseline Freeze (2026-07-21):** see `docs/PROJECT_STATUS_FINAL.md` for
the current, authoritative project-wide status. The as-built notes further
down in this document (WebGL Validation Layer, FOVE Integration) already
record what was actually built vs. this Phase 1 plan; both are confirmed
production-stable.

**Status:** Research/architecture only. This document describes *where and
how* the layer would connect to the existing framework if/when implementation
is approved. No code changes accompany this document. Every touch point below
is classified by exactly how invasive it is, and none of them modify MSIL/
NEXA behavior, `pages/*`, `pattern_library.py`, or `validators/
one3d_api_validator.py`.

**WebGL Validation Layer as-built (2026-07-21) — narrower than this plan:**
what actually shipped is items #1 and #2 below exactly as sketched, plus a
much lighter version of #4: instead of a new `discovery/pipeline.py` phase
and a `blueprint.webgl` field (#3/#4), `component_classifier.classify()`
calls `discovery.webgl.detector.detect()` directly and evidence-gates one
`Component(kind="webgl_runtime")` — no pipeline phase, no blueprint field,
no config flag (#7), no report/GUI sections (#8/#9). #5 (FOVE) was still
unbuilt as of that phase.

**FOVE Integration as-built (2026-07-21, same day, next phase) — item #5,
closely matching this plan's own sketch:** `discovery/verification.py`
gained `CHANNEL_WEIGHTS["webgl_scene"]` exactly as item #5 predicted, with
one deliberate deviation — weight **0.7**, not the `0.9` originally
sketched here, corrected once a brand-new, never-live-validated channel's
appropriate confidence was actually reasoned through (see
`WEBGL_RUNTIME_DESIGN.md`'s "FOVE Integration" addendum for the full
rationale). The "one new capture call in `snapshot()`" part of item #5
landed exactly as described — no new oracle, no `self_consistency.py`/
`confidence.py`/`state_capture.py` changes were needed at all, since both
were already fully generic over `CHANNEL_WEIGHTS`. Items #3/#4/#6/#7/#8/#9
(blueprint field, pipeline phase, capability-matrix kind, config flag,
report/GUI sections) remain unbuilt, still valid options for a later phase,
not commitments made by either shipped increment.

---

## 1. Touch-point inventory, classified by invasiveness

| # | Touch point | File(s) | Classification |
|---|---|---|---|
| 1 | New package | `discovery/webgl/**` (new files only) | Zero risk — nothing imports it yet |
| 2 | New plugin | `plugins/validators/webgl.py` (new file) | Zero risk — additive registry entry, per §5 of the architecture doc |
| 3 | New blueprint field | `discovery/blueprint.py`: `WebsiteBlueprint.webgl: Optional[WebGLSnapshot] = None` | Additive dataclass field, default `None`, existing constructors/call sites unaffected |
| 4 | New discovery phase | `discovery/pipeline.py` phase list / `discovery/analyzer.py::analyze()` | Small, necessary core-file edit — one appended phase call |
| 5 | New verification channel | `discovery/verification.py`: `CHANNEL_WEIGHTS["webgl_scene"] = 0.9` + one new capture call in `snapshot()` | Small, necessary core-file edit — additive dict entry + one call |
| 6 | New capability-matrix kind(s) | `discovery/capability_engine.py`: join `DYNAMICALLY_RESOLVED_KINDS`, or a small static `EXPECTED_OUTCOMES` addition | Additive — decision deferred to Phase 2 design (see §4) |
| 7 | New config flag | `config/config.json` + `config/settings.py` | Additive, default-off, exact existing pattern |
| 8 | New report sections | `reports/html_reporter.py`, `reports/json_reporter.py` | Additive, self-degrading sections, exact existing pattern |
| 9 | New GUI section | `gui/panels/right_panel.py` (+ `gui/app.py` wiring) | Additive `CollapsibleSection`, exact existing pattern |
| 10 | Precondition gate | `runner/precondition_gate.py` | **No change required** — handled via the new plugin's own `precheck()` override |
| 11 | Execution engine | `runner/execution_engine.py` | **No change required** |
| 12 | `plugins/base.py` | — | **No change required** |
| 13 | `adapters/*` | — | **No change required** |

Items 4 and 5 are the only genuinely core-file edits; both are additive,
small, and independently gated so a WebGL-layer bug cannot regress anything
that doesn't opt in.

---

## 2. Discovery-phase wiring (touch point #4)

`discovery/analyzer.py::analyze()` runs a fixed 8-phase sequence today
(`stabilize → website_fingerprinting → region_segmentation →
runtime_api_detection → semantic_discovery → variant_discovery →
component_enrichment → learning_persistence`), each phase wrapped by
`discovery/pipeline.py::DiscoveryPipeline.run()`'s existing try/except/
"never abort" policy and recorded as a `PhaseRecord`.

**Proposed insertion:** a new `webgl_introspection` phase immediately after
`runtime_api_detection` (phase 4) and before `semantic_discovery` (phase 5) —
same rationale the existing ordering already established for
`runtime_api_detection` itself (its inventory is a direct input to later
phases): a `WebGLSnapshot`, once captured, could similarly inform
`component_classifier.classify()`'s confidence scoring for 3D-driven
components in the future (not proposed for Phase 1 — see
`WEBGL_FUTURE_ROADMAP.md`), and the discovery-time inventory needs to exist
before it's available on `blueprint.webgl` for planning/reporting regardless.

```python
def _phase_webgl(ctx: PipelineContext) -> str:
    if not Settings().webgl_runtime_enabled:
        return "skipped (flag off)"
    inspector = WebGLInspector(ctx.driver, ctx.logger)
    if not inspector.is_available():
        return "no WebGL canvas detected"
    inspector.install_instrumentation()
    inspector.calibrate_idle_baseline()
    ctx.data["webgl"] = inspector.capture(fast=False)
    return f"engine={ctx.data['webgl'].detection.engine}"
```

This mirrors `_phase_runtime_api`'s existing shape almost exactly (`discovery/
analyzer.py`) — a config-flag-gated, self-describing summary string, stored
on `ctx.data` for the final `WebsiteBlueprint` assembly step to pick up.
When the flag is off (default), the phase is a single boolean check and an
immediate return — indistinguishable in cost from not having the phase at
all.

---

## 3. Verification-channel wiring (touch point #5)

`discovery/verification.py::VerificationEngine.snapshot()` already calls
`_SNAPSHOT_JS` then conditionally `_API_SNAPSHOT_JS` (only if inventory-
verified getters exist). The proposed addition follows the same
conditional shape:

```python
if Settings().webgl_runtime_enabled and self._webgl_inspector.is_available():
    webgl_snapshot = self._webgl_inspector.capture(fast=True)
    out["webgl_scene"] = webgl_snapshot.runtime.draw_calls_since_install  # + baseline-adjusted delta, see design doc §3.2
```

`CHANNEL_WEIGHTS` gains `"webgl_scene": 0.9` unconditionally (a dict entry
costs nothing when the channel is never populated — `check_pair()` already
skips channels absent from a given capture). This means:

- With the flag off (default), behavior is **byte-identical** to today: the
  channel is declared but never appears in any real capture, so it never
  participates in any comparison.
- With the flag on, `self_consistency.py`'s existing, unmodified
  `_relevant_channels()`/`check_pair()` logic automatically starts using it —
  no oracle-side code change, confirmed by direct reading of that module
  (see `WEBGL_RUNTIME_DESIGN.md` §3.3).

**Recommended rollout sequence for this specific flag** (mirrors this
project's own established discipline for `functional_outcome.
reconciliation_enabled`): ship with `webgl_runtime.enabled = false` in
`config.json` for at least one full dual-run validation cycle
(MSIL/NEXA baseline unaffected + a real WebGL-heavy non-MSIL site) before
ever proposing a default flip — this is a decision for whoever runs Phase 2+
validation, not something this research phase should schedule a date for.

---

## 4. Capability engine / plugin wiring (touch points #2, #6)

### New plugin

`plugins/validators/webgl.py` (new file):
```python
@register_plugin
class WebglPlugin(ValidationPlugin):
    kinds = ["webgl_renderer", "webgl_scene", "webgl_camera",
             "webgl_mesh", "webgl_material", "webgl_texture",
             "webgl_animation"]
    name = "webgl"
    priority = 90   # same tier as runtime_api / one3d_api

    def precheck(self, driver, component, context=None) -> PreconditionResult:
        blueprint = (context or {}).get("blueprint")
        if not blueprint or not blueprint.webgl or not blueprint.webgl.detection.present:
            return PreconditionResult(False, "no WebGL runtime discovered")
        return PreconditionResult(True)

    def run(self, driver, logger, component, variant="", context=None):
        ...
```

Whether this ships as **one** plugin covering multiple kinds (mirroring
`TogglePlugin`'s 6-kind precedent) or **split** into several single-kind
plugins (mirroring `ColorsPlugin`/`ViewsPlugin`'s one-kind-per-file
precedent) is a genuine open question deliberately **not resolved in this
research phase** — it depends on how independently each validation kind
needs its own `min_confidence`/`requires`/config-toggle in practice, which is
better decided during Phase 2 implementation against a real site than
guessed here. Both precedents already coexist in the codebase today, so
either choice is consistent with house style.

### Capability matrix entries

Recommend joining `DYNAMICALLY_RESOLVED_KINDS` (`discovery/
capability_engine.py`, currently `{"runtime_api", "one3d_api"}`) rather than
adding static `EXPECTED_OUTCOMES` table rows — same reasoning that already
justifies `runtime_api`'s dynamic treatment: what's actually checkable (which
meshes exist, whether a scene graph is available, how many cameras are
named) varies per-site and is only known after discovery's `WebGLSnapshot`
exists, exactly like the JS-business-API case. A per-site
`ExpectedOutcomeEntry` generator (the WebGL-layer analogue of `discovery/
runtime_api/test_generator.py`) is a plausible Phase 2+ deliverable, not
specified in detail here — see `WEBGL_FUTURE_ROADMAP.md`.

### Precondition gate

No change to `runner/precondition_gate.py` itself — its existing 5-step
sequence (exists → interactive → capability requirements → plugin precheck →
state-stable) already accommodates a new plugin `kind` for free, and the
"WebGL runtime discovered" gate belongs in `WebglPlugin.precheck()` (step 4
of that sequence), exactly where `RuntimeApiPlugin`/`One3DApiPlugin` already
put their own equivalent gates.

---

## 5. Reporting wiring (touch point #8)

Both reporters already have a proven, load-bearing pattern for exactly this
kind of additive section — `unknown_components` and `functional_outcome`
were both added this way with zero disruption to the rest of the report:

**JSON** (`reports/json_reporter.py::_build_payload()`):
```python
payload["webgl_runtime"] = webgl_report.build_section(
    results, blueprint=blueprint, plan=plan
)
```
`webgl_report.build_section()` (new module, `reports/webgl_report.py`,
mirroring `reports/unknown_components.py`'s shape) degrades to
`{"available": False}` when `blueprint.webgl is None` or the flag was off for
that run — never a `KeyError`/missing key for older reports being diffed
against newer ones.

**HTML** (`reports/html_reporter.py::_build_html()`): one more
`self._webgl_section(blueprint)` private method, same shape as
`_unknown_components_section()` — returns `""` when inert.

---

## 6. GUI wiring (touch point #9)

`gui/panels/right_panel.py` gains a 7th `CollapsibleSection` ("WebGL
Runtime"), fed by a new `update_webgl(snapshot: Optional[WebGLSnapshot])`
method — same shape as the existing `update_blueprint()`/`update_plan()`
methods (read-only rendering of an already-computed object, never inventing
data). Wired from `gui/app.py` alongside the existing
`_blueprint_seen`/`_plan_seen` polling in `_on_progress()` (a `_webgl_seen`
flag checking `getattr(self._runner, "last_blueprint", None) and
self._runner.last_blueprint.webgl`), and again at `_generate_reports()` time
for the final state — mirroring exactly how `blueprint`/`plan` are already
threaded through both the live-progress and final-report paths today.

When the section has nothing to show (flag off, or no WebGL detected), it
renders a single "Not applicable to this site" line rather than being
hidden entirely — consistent with `RightPanel`'s general philosophy of never
silently omitting a section a user might otherwise wonder about.

---

## 7. Config flag wiring (touch point #7)

`config/config.json`, new namespaced block (exact existing pattern):
```json
"webgl_runtime": {
    "_comment": "WebGL Runtime Layer (research phase, see docs/WEBGL_*.md). Off by default. Instrumentation touches the page only via prototype-method wrapping (observational, never mutates behavior) but has not yet been dual-run validated against a live site. Enable only after that validation.",
    "enabled": false,
    "instrumentation_enabled": false,
    "verification_channel_enabled": false
}
```
Three sub-flags, not one, because they gate genuinely independent risk
tiers: `enabled` (discovery-only capture, safest — matches how
`functional_outcome.enabled` gates pure observation), `instrumentation_enabled`
(installs the prototype-wrapping bootstrap — a slightly larger, still
observational, page-touching step), `verification_channel_enabled` (lets
`webgl_scene` actually participate in FOVE reconciliation — the highest-
leverage but also highest-scrutiny flag, mirroring `functional_outcome.
reconciliation_enabled`'s own separate-from-`enabled` precedent exactly).

`config/settings.py` gains three matching `@property` accessors, each a
one-line `self.get("webgl_runtime.<flag>", False)` read with a docstring,
identical in shape to `functional_outcome_reconciliation_enabled`.

---

## 8. Cross-platform / cross-OEM support without touching validator logic

The design achieves "supports Desktop, Mobile, and future OEMs without
validator-logic changes" the same way the existing framework already
achieves it for configurator conventions — by mediating every plugin through
a stable data contract (`WebGLSnapshot`) rather than site-specific globals:

- **Desktop vs. Mobile:** `renderer.py`/`runtime.py` (§2A/passive
  introspection in the design doc) are identical Web-standard GL APIs on
  both; the only expected difference is *values* (lower `MAX_TEXTURE_SIZE`,
  more frequent `context_lost` events on memory-constrained mobile GPUs —
  `runtime.py`'s context-lost counter is specifically valuable here), never
  *API shape*. No plugin code branches on platform; a plugin comparing
  `RuntimeStats.context_lost_events` behaves identically whether the number
  came from a desktop or mobile Chrome session — `runner/
  browser_manager.py`'s existing software-WebGL headless flags already
  confirm the framework runs a full WebGL pipeline in both cases today.
- **Future OEMs (MG, Hyundai, Kia, Toyota, unknown):** the `EngineAdapter`
  registry (architecture doc §4.3) is the entire answer — a new OEM site
  either matches an existing adapter (`threejs_adapter`/`babylon_adapter`) or
  falls through to `generic_raw_adapter`, exactly mirroring how a new OEM's
  configurator convention either matches `MSILNexaAdapter` or falls through
  to the fully generic DOM path today (`adapters/registry.py`). No plugin in
  `plugins/validators/webgl.py` ever imports or references an adapter
  directly — it only ever sees the resulting `WebGLSnapshot`.
- **What genuinely varies per OEM without any code change:** richness of
  `SceneGraph`/`MeshInfo`/`MaterialInfo` data (full for a recognized engine
  with a reachable scene instance, absent-but-honest for an unrecognized
  one) — never correctness of what's reported, and never a crash/silent skip
  where a recognized site would have gotten a real answer.

---

## 9. Recommended phased rollout (Phase 2 onward — not started, sequencing only)

Numbered independently of CLAUDE.md's own "Phase 1/Phase 2" framing (this
section proposes *sub-phases within* the eventual implementation phase,
should it be approved):

1. **Package skeleton + passive introspection only** (`bridge.py`,
   `detector.py`, `renderer.py`, `runtime.py`'s passive half,
   `generic_raw_adapter.py`, `snapshot.py`, `inspector.py`). No
   instrumentation, no verification channel, no plugin yet — pure read-only
   capture, wired into the GUI/report as an inert, informational section
   first. Lowest risk possible increment; independently valuable (renderer
   capability visibility alone is new information no existing tool in this
   codebase surfaces).
2. **Active instrumentation** (`bootstrap.js`'s prototype wrapping,
   `runtime.py`'s counters, idle-baseline calibration). Still no
   verification-channel participation — counters surface in reports/GUI only.
3. **Verification channel** (`CHANNEL_WEIGHTS["webgl_scene"]`, the new
   capture call in `VerificationEngine.snapshot()`) — the piece that
   actually addresses the FOVE reconciliation blocker. Requires its own
   dual-run validation gate before `verification_channel_enabled` ever
   defaults on, per this project's own established discipline.
4. **Engine-native adapters** (`threejs_adapter.py`, `babylon_adapter.py`) —
   richer scene/mesh/material/camera/animation data where obtainable.
5. **Validation plugin** (`plugins/validators/webgl.py`) — the first point
   at which WebGL data can cause a PASS/FAIL/WARNING, not just inform
   reporting/reconciliation. Deliberately last: every earlier step is purely
   additive/observational and reversible by flipping a flag; this step is
   the first one a user-facing verdict depends on.

Each numbered step is independently shippable and independently
flag-gated — none requires the next to already exist, matching this
project's "one task per turn, regression-test, wait for approval" discipline
exactly.
