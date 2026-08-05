# UCIP / MSIL E-Vitara Automation Validation Framework — Production Documentation

**Status:** Current reference — MSIL Framework production documentation (Version 1.0, pre-freeze). Describes the permanently-frozen MSIL/NEXA implementation per `CLAUDE.md`; not superseded.

Version: MSIL Framework 1.0 (pre-freeze)
Date: 2026-07-20
Companion documents: `docs/ARCHITECTURE_AUDIT.md` (the v3 audit that triggered
Phases 0-6), `docs/PHASE_0_REPORT.md` through `docs/PHASE_6_REPORT.md` (the
six-phase rebuild), `docs/ONE3D_API_INVENTORY.md`,
`docs/FLIGHT_RECORDER_DESIGN.md`, `docs/PRODUCTION_FREEZE_AUDIT.md` (the
final audit this document follows).

---

## 1. Framework Architecture

UCIP is a **Universal Configurator Intelligence Platform**: an automation
framework that discovers, classifies, and validates a car configurator
website's capabilities without assuming anything about its DOM structure,
CSS selectors, runtime APIs, or manufacturer-specific workflow. It ships
today validating a real production site (MSIL's e-vitara Nexa configurator)
end-to-end, while carrying a separate, additive Universal Engine designed to
work on any other configurator.

**The central architectural decision governing everything below:** the
MSIL/NEXA implementation (`pages/*.py`'s MSIL-shaped classes,
`discovery/pattern_library.py`, `adapters/msil_nexa_adapter.py`) is **frozen**
— the trusted regression baseline, never redesigned or refactored. All new
capability is built as **additive Universal layers** that sit beside it:
generic discovery scanners that classify what pattern-matching misses,
behavioral/multi-channel verification that confirms what a heuristic only
guesses, a Runtime API test generator that validates whatever a site's own
3D-engine global exposes, and a Functional Outcome Validation Engine (FOVE)
that cross-checks DOM-level "it worked" claims against independent runtime
evidence. Every one of these layers degrades to exactly today's behavior
when its feature flag is off, and none of them may report a false PASS.

```
                    ┌─────────────────────────────────────┐
                    │      Frozen MSIL/NEXA Baseline       │
                    │  pages/*.py, discovery/pattern_       │
                    │  library.py, adapters/msil_nexa_      │
                    │  adapter.py — never modified          │
                    └──────────────┬────────────────────────┘
                                   │ wrapped by (never replaced)
    ┌──────────────────────────────┼───────────────────────────────────┐
    │                    Universal Engine (additive)                   │
    │  Discovery: dom_scanner, region_segmenter, framework_detector,    │
    │    generic_variant_scanner, generic_feature_scanner,              │
    │    behavioral_probe, one3d_prober/one3d_inventory,                │
    │    component_classifier, capability_engine, blueprint_cache       │
    │  Verification: discovery/verification.py (multi-channel engine),  │
    │    slider_confirmation, generic_capability_confirmation            │
    │  Runtime API: discovery/runtime_api/* (vendor-neutral detector +  │
    │    test generator), plugins/validators/runtime_api.py             │
    │  Functional Outcome: engines/functional_outcome/* (StateCapture,  │
    │    oracles, confidence scoring, baseline_store) + per-plugin hooks │
    │  Execution: runner/execution_engine.py, precondition_gate,        │
    │    parallel_runner, plugin registry                                │
    │  Reporting: reports/* (self-evaluation, coverage, unknown         │
    │    components, HTML/JSON reporters)                                │
    └─────────────────────────────────────────────────────────────────┘
```

---

## 2. Folder Structure

```
config/            Settings singleton + config.json (all runtime feature flags)
discovery/         Universal Discovery: DOM scanning, region segmentation,
                    framework/technology detection, component classification,
                    variant discovery, runtime-API probing/inventory,
                    capability planning, blueprint + Learning Mode cache
adapters/          The one existing ConfiguratorAdapter (MSIL/NEXA) behind a
                    registered, swappable interface for variant discovery
pages/             Frozen MSIL/NEXA Page Objects (one per capability) +
                    base_page.py/launch_page.py (semi-universal)
plugins/           Plugin contract (base.py) + registry + one validator
                    plugin per capability kind (plugins/validators/*.py)
validators/        Low-level, reusable check primitives (DOMValidator,
                    One3DAPIValidator; two dead classes flagged in the audit)
engines/            functional_outcome/ — the FOVE reconciliation engine
                    (StateCapture, oracles, confidence scoring, baseline store)
runner/            ExecutionEngine (the per-run/per-variant orchestrator),
                    precondition_gate, browser_manager, parallel_runner,
                    test_runner
diagnostics/       Flight Recorder (opt-in forensic snapshotting), console
                    harvester, function tracer, plugin-exception hooks
reports/           HTML/JSON reporters, self-evaluation, unknown-component
                    reporting, developer-mode extras, generated report_*
                    artifacts (loose files — no git, no .gitignore yet)
utils/             Logger, SmartWait, screenshot capture, retry (unused)
gui/               Desktop GUI (Tkinter) — dashboard/execution/reporting UI
tests/             945+ pytest tests (unit/integration/regression), all
                    against fakes — no real browser in the test suite
docs/              This document + every phase/audit report referenced above
pipeline/          CI/CD scaffolding (Jenkinsfile, GitHub Actions) — infra,
                    not engine code
validation/        Test fixtures for the test suite
logs/, cache/,
assets/            Generated run logs, Learning Mode blueprint cache, static
                    GUI assets
launcher.py        CLI entry point
main.py            Alternate/legacy entry point
```

`pages/` and `discovery/` intentionally coexist as two different trust
levels: `pages/*.py` is where MSIL-specific interaction strategy lives
(frozen), while `discovery/` and `plugins/validators/*.py` are where
manufacturer-independent logic lives (open to improvement). A small number
of `pages/*.py`/`discovery/pattern_library.py` files are **on the
manufacturer ratchet's frozen violation list** (`tests/regression/
test_manufacturer_ratchet.py`) — a deliberately curated, shrink-only
allowlist of exactly where MSIL-specific strings are permitted to remain in
the scanned universal directories.

---

## 3. Execution Flow

Entry point: `launcher.py` → `runner/test_runner.py` (single browser) or
`runner/parallel_runner.py` (N variant browsers + 1 discovery browser) →
`runner/execution_engine.py::ExecutionEngine.run(url)`:

1. `LaunchPage.open(url)` — hybrid readiness check (MSIL selector first,
   generic `SmartWait.for_full_stable_state()` fallback).
2. `discovery/analyzer.py::analyze()` — the full Universal Execution
   Lifecycle (see §4).
3. `discovery/capability_engine.py::build_plan()` — matches discovered
   components to registered plugins by `kind`, builds the capability matrix
   and an ordered `ExecutionPlan`.
4. **Per-variant loop**: for each target variant, `runner/precondition_gate.py`
   gates every planned step (exists → interactive → `plugin.precheck()` →
   `SmartWait.for_react_settle()`) before `plugin.run()` executes; a failed
   gate is a silent SKIP, never a FAIL. Steps run in `KIND_ORDER`/plugin
   `priority` order (variants first, compare last per variant —
   `plugins/validators/compare.py` runs at `priority=95`, the highest of any
   per-variant plugin).
5. Each module's result passes through `ExecutionEngine._normalise_result`
   (flattens whatever native shape a plugin/page returns into a uniform
   `List[{"name","status"}]` check list) and is upgraded to the worst
   severity found among its checks (`FAIL > WARNING > PASS`).
6. Module Exit Cleanup: `discovery/overlay_guard.py` confirms the UI is back
   to a clean, interactive state after every module — win, fail, or
   exception — before the next module starts.
7. `HTMLReporter`/`JSONReporter` (`reports/*.py`) render the final report;
   `reports/self_evaluation.py` computes coverage/quality statistics from
   the same discovery/plan/execution data, purely derived, never re-probing.

---

## 4. Discovery Flow (Universal Execution Lifecycle)

Per CLAUDE.md's mandated lifecycle, as actually implemented in
`discovery/analyzer.py` and the modules it calls:

**Website Fingerprinting / Technology Detection** —
`discovery/framework_detector.py` (record-only signal: React/Vue/Angular/
vanilla, bundler hints).

**Region Segmentation** — `discovery/region_segmenter.py` tags chrome
(header/nav/footer) in the live DOM structurally (computed styles, landmark
roles), never by manufacturer-specific class names.

**Semantic + Interactive Component Discovery** —
`discovery/dom_scanner.py` (structural census: every interactive-shaped
element, tag+class+role), `discovery/component_classifier.py` (pattern-first
classification for the 6 MSIL-named capability kinds it recognizes, falling
through to `discovery/generic_feature_scanner.py`'s keyword-scored clusters
and `discovery/generic_variant_scanner.py` for anything pattern-matching
misses).

**Variant Discovery** — `discovery/variant_discovery.py` tries, in order:
every registered `ConfiguratorAdapter` (today, only `MSILNexaAdapter`), then
`discovery/generic_variant_page.py` + behavioral confirmation, then
`discovery/api_variant_picker.py` (ONE3D-driven) + behavioral verification.
Never assumes which one will work — the first that behaviorally confirms
wins.

**Runtime API Discovery** — `discovery/one3d_prober.py` +
`discovery/one3d_inventory.py` (prototype-walk enumeration of whatever a
site's 3D-engine global actually exposes — see §6) and the vendor-neutral
`discovery/runtime_api/detector.py`.

**Capability Verification / Behavioral Confirmation** —
`discovery/behavioral_probe.py`, `discovery/generic_capability_confirmation.py`,
`discovery/slider_confirmation.py` — "looks like a picker" is never treated
as "is a picker" without an independently observable state change
confirming it (see §5's `VerificationEngine`).

**Capability Matrix / Execution Planning** —
`discovery/capability_engine.py::build_plan()` produces the ordered plan the
engine executes; unmatched/unclassified components are reported as **New
Component Detected**, never silently dropped.

**Learning Mode** — `discovery/blueprint_cache.py`, opt-in, signature-gated
reuse of a prior discovery pass to skip re-discovery cost on repeat runs
against the same site.

---

## 5. Validation Flow

Every discovered component with a `kind` is matched to the single
highest-priority registered plugin for that kind (`plugins/registry.py`) —
never a hardcoded allowlist. Each plugin (`plugins/validators/*.py`)
implements `ValidationPlugin` (`plugins/base.py`):

- `precheck()` — a cheap, plugin-specific re-confirmation that its actual
  entry control is live, turning a slow, repeated false FAIL into one fast
  SKIP (implemented by ~10 of 14 plugins; the rest either can't cheaply
  pre-check or self-guard internally — see `docs/PRODUCTION_FREEZE_AUDIT.md`).
- `run()` — the real validation, almost always a thin adapter delegating to
  an existing (frozen, for MSIL capabilities) Page Object, never
  reimplementing its DOM strategy.

For capabilities with **no dedicated page class** (a generically-discovered
tab/carousel/slider/dropdown/gallery/feature-cluster), two additional
plugins cover the gap universally: `GenericComponentPlugin` (existence-only,
for anything not behaviorally confirmable) and `GenericCapabilityPlugin`/
`SliderCapabilityPlugin` (click-and-multi-channel-verify or
read-ground-truth-value-and-interact, for clusters that discovery's
behavioral confirmation already promoted). **Doors, windows, ORVM, lights,
wheels, and hotspots are not six separate modules** — they are all one
data-driven `TogglePlugin` (`plugins/validators/toggles.py`) dispatching to
whichever dedicated page class (or a generic click-and-verify fallback)
applies; this is the intended Universal-Discovery design, not a gap.
Similarly, **rear-seat validation is not separate from interior validation**
— it is the `seat_switch` front↔rear transition inside `InteriorPlugin`/
`InteriorPage`.

**Result normalization**: `ExecutionEngine._normalise_result` flattens
whatever shape a plugin returns (`List[dict]`, `Dict[str,bool]`,
`Dict[str,CheckResult]`, `Dict[str,Dict]` for nested per-item results like
accessories, a bare bool, or `None`) into one canonical check-row format,
sharing its nested-dict-to-verdict logic (`plugins.base.
status_from_nested_dict`) with the same transform `fold_reconciliation()`
performs on the FOVE side — see `docs/PRODUCTION_FREEZE_AUDIT.md` Finding 1
for why this normalization step is itself load-bearing for False Pass
Prevention, not just plumbing.

---

## 6. Runtime API Integration

Two parallel mechanisms exist by design, serving different eras of the
codebase:

- **Vendor-neutral (current)**: `discovery/runtime_api/detector.py` +
  `discovery/runtime_api/test_generator.py`, surfaced as the
  `runtime_api` component kind and validated by
  `plugins/validators/runtime_api.py`. Generates validation directly from
  whatever the discovered API's own inventory contains — never a hardcoded
  method vocabulary.
- **Legacy ONE3D-specific**: `discovery/one3d_prober.py` +
  `discovery/one3d_inventory.py` (prototype-walk enumeration of a
  `window.ONE3D`-shaped global, gated on the alias actually exposing a
  `toggleDoors`-shaped surface) + `validators/one3d_api_validator.py`,
  surfaced as the `one3d_api` kind and validated by
  `plugins/validators/one3d_api.py`. Only reachable today via a restored
  pre-Phase-3 Learning Mode cache — `component_classifier.py` no longer
  emits this kind for a fresh discovery run — and re-validates the
  blueprint still reports a present API before running, so a stale cached
  component degrades to SKIP rather than running against a possibly-absent
  API.

`discovery/one3d_inventory.py`'s enumeration approach (walk the prototype
chain, record every real method name, never assume one exists) is the
"harm-reduction layer done right" referenced throughout
`docs/ARCHITECTURE_AUDIT.md` — every later runtime-API mechanism in the
codebase (vendor-neutral detector, FOVE's runtime_api_crosscheck oracle)
builds on the same enumerate-don't-assume discipline. Full method inventory
for the current production site: `docs/ONE3D_API_INVENTORY.md`.

---

## 7. One3D Integration

For the MSIL e-vitara site specifically, `window.ONE3D` is the 3D-engine
global. Beyond the generic runtime-API mechanisms in §6, two capabilities
use ONE3D directly as corroborating evidence, not as the sole source of
truth:

- **Colors** (`plugins/validators/colors.py`): when discovery's inventory
  confirms `getColorData` exists, it's read through `execute_script`'s
  native return channel (immune to DOM null/undefined stringification) as
  a *third*, independent signal alongside the two DOM proxies (checked-radio
  attribute, display-text span) — never the only signal, and only ever
  called when the live inventory proved it exists.
- **Accessories** (`pages/accessories_page.py` + FOVE oracles): `getAddedAccList()`
  is the runtime ground truth for which accessories are actually attached
  in the scene — see §8 for the full native-presentation integration.

---

## 8. Accessories Native Presentation

**What it is**: an optional (`accessories.camera_alignment_enabled`, off by
default), narrowly-scoped feature that calls the site's own
`ONE3D.setAccessorieCamera(partId)` after an accessory is added — letting
the *engine's own* native camera/presentation logic run, rather than
leaving the camera in its pre-add position — and `ONE3D.exitAccessoriesView()`
to restore it afterward.

**Evolution (v1 → v3), each step evidence-driven, not speculative:**
- **v1**: called `setAccessorieCamera` only, no exit/restore call.
- **Root-cause investigation** (production sign-off mismatch): traced
  `setAccessorieCamera`'s internal calls to confirm it was a real, safe,
  idempotent presentation call, not a destructive one.
- **v2**: added `exitAccessoriesView()` cleanup after validation, restoring
  the pre-accessory camera state — shipped, still off by default pending
  further live validation.
- **v3 (this campaign)**: live instrumentation (function-interception +
  call-depth-tracking JS, correlated against Python timestamps via a shared
  `performance.now()`/`time.time()` anchor) proved the ADD side already
  waited correctly (`SmartWait.for_canvas_stable()` after presentation
  apply) but the **cleanup side had no equivalent wait** before the REMOVE
  path could proceed — a real, narrow synchronization gap. Fixed by adding
  `self._wait.for_canvas_stable()` after `_exit_accessory_presentation()`
  succeeds. A follow-up, independent, fine-grained (100ms) multi-accessory
  instrumentation pass (two accessories with deliberately different
  animation-tail lengths) found **no further gap** — attachment, camera
  move, and animation completion were all already correctly subsumed by the
  existing `for_canvas_stable()` call once the v3 fix was in place.

**BEFORE/AFTER validation correctness** (a later, separate investigation,
code-inspection only, no implementation change — none was needed): the
`acc_before`/`acc_after` comparison that decides `scene_confirmed_add`/
`remove` is a pure `ONE3D.getAddedAccList()` runtime-state read (a mesh-name
string array) — never camera- or pixel-dependent — captured and compared
entirely *before* the camera ever moves. The "was BEFORE captured from a
different camera than AFTER" concern doesn't apply: the validation compares
runtime mesh-list state, not visual/pixel data, so camera movement between
capture and validation is structurally irrelevant to this specific check.

**Why still off by default**: `config.json`'s comment documents the v3 live
validation as complete and successful, with no stated remaining technical
blocker — this is a staged-rollout/product decision, not an unresolved
engineering question (see `docs/PRODUCTION_FREEZE_AUDIT.md` §12).

---

## 9. Compare Validation

Compare is a genuine per-variant capability, not a once-per-run afterthought
and not a separate "Compare Video" module — both are recurring
misconceptions this campaign had to disprove with live evidence before any
change was made.

**Architecture**: `plugins/validators/compare.py::ComparePlugin` defaults to
`frequency="per_variant"` — every discovered variant gets its own
compare-page validation. Video checks (`pages/compare_page.py::
_validate_videos()`, `_check_after_feature_click()`) already run *inside*
that same per-variant pass; there has never been a separate "Compare Video"
kind/plugin/capability anywhere in the codebase (confirmed by exhaustive
grep, any spelling, zero hits).

**Companion selection**: every variant needs a second variant in the
compare tray for the site's own Compare button to render at all.
`_pick_companion()` selects the **next** variant in discovered order,
wrapping to the first — a genuine circular round (A→B, B→C, C→D, D→A),
never all-pairs, never a hardcoded name, never nested loops. (Previously
paired every variant against the first discovered variant — changed to
circular-next by explicit request; live-validated on real e-vitara variants
before and after: 19/19 and 57/57 checks PASS across all variants, zero
regressions.)

**Why "Compare Video not executing" was reported**: almost certainly
`--debug` mode's `execution.debug_variant_limit: 1` truncating a run to
exactly 1 variant, colliding with compare's own structural precondition
(`len(target_variants) < 2` → SKIP). A silent SKIP under `--debug` is easily
misread as "broken," not "correctly declining because this debug run has
too few variants to exercise it."

---

## 10. Synchronization Strategy

**No fixed sleeps for correctness-critical waits.** The framework's
synchronization primitive is `utils/waits.py::SmartWait`, built on real,
observable signals:

- `for_canvas_stable()` — polls `canvas.toDataURL()`'s length until two
  consecutive reads match (needs exactly 3 reads when the signature is
  already constant from the first poll: one baseline + two matching) —
  the primitive reused by every camera/presentation-adjacent wait in the
  codebase (accessories add/remove/cleanup, view switches, environment
  changes).
- `for_full_stable_state()` / `for_react_settle()` — DOM-count + framework-
  aware settle checks used at launch and before every plugin's `run()`.
- `for_attribute()`/`for_class()` — generic attribute/class-state polling.

**Multi-channel behavioral confirmation** (`discovery/verification.py::
VerificationEngine`) is the same discipline one layer up: "did clicking this
produce ANY independently observable change" across
text/aria/canvas/dom_shape/resources/mutations/url channels, with idle-noise
calibration before the first real measurement — never a single brittle
signal, and never assumed without a real click-and-observe round-trip.

**One flagged inconsistency** (`docs/PRODUCTION_FREEZE_AUDIT.md` Finding 5):
"wait for a class-state flip" is implemented three separate ways
(`SmartWait.for_class`, frozen MSIL's `_toggle_mixin.py::
_toggle_state_condition`, and `plugins/validators/toggles.py::
_wait_class_state`'s own deadline loop) — the Universal-layer instance could
compose `SmartWait` instead of re-implementing the poll; a real,
low-urgency consolidation opportunity, not a correctness bug (all three are
independently correct today).

---

## 11. Configuration Guide

All runtime behavior is controlled by `config/config.json` through the
`config/settings.py::Settings` thread-safe singleton (`Settings().get(key,
default)`, `cfg.set(...)`/`cfg.save()`/`cfg.reload()` for live GUI edits).
Every feature flag defaults to **off**, preserving today's exact behavior
byte-for-byte until explicitly enabled, and every flag in `config.json`
carries its own detailed rationale comment — verified during the Production
Freeze audit to be self-documenting with no accidental/stale entries. Key
flags:

| Flag | Default | What it gates |
|---|---|---|
| `execution.debug_variant_limit` | `1` | Truncates `--debug` runs to 1 variant — explains why compare/multi-variant capabilities SKIP under `--debug` |
| `functional_outcome.enabled` | `true` | FOVE observation probes run (never affect DOM validation's own PASS/FAIL) |
| `functional_outcome.reconciliation_enabled` | `false` | Whether a FOVE finding may fold into a plugin's reported result as an extra FAIL/WARNING check |
| `runtime_api.require_corroboration` | `false` | Stricter runtime-API cross-check gating |
| `accessories.camera_alignment_enabled` | `false` | Native `setAccessorieCamera`/`exitAccessoriesView` presentation (§8) — validated working, staged off |
| `discovery.generic_capability_confirmation.enabled` | `false` | Behavioral confirmation for generic feature clusters |
| `discovery.structural_capability_confirmation.enabled` | `false` | Structural confirmation variant of the above |
| `discovery.slider_interaction_confirmation.enabled` | `false` | Ground-truth-value slider confirmation |
| `discovery.broadened_toggle_detection.enabled` | `false` | Wider toggle-candidate detection (previously fixed a false-positive; awaiting a differently-built site to confirm end-to-end) |

---

## 12. Developer Guide

- **Adding a new capability plugin**: create `plugins/validators/<name>.py`,
  subclass `ValidationPlugin`, set `kinds`/`name`/`priority`, implement
  `run()` (and `precheck()` if a cheap live-control re-check is possible),
  decorate with `@register_plugin`. The engine never needs to know it
  exists — `plugins/registry.py` picks it up by `kind` automatically.
- **Never modify** anything under the frozen-MSIL surface (`pages/*.py`
  strategy code, `discovery/pattern_library.py`, `adapters/
  msil_nexa_adapter.py`) — extend via a plugin or a Universal-layer
  discovery module instead.
- **Before touching any of the 11 files on the manufacturer ratchet's
  `KNOWN_VIOLATIONS` list** (`tests/regression/test_manufacturer_ratchet.py`):
  re-run its two tests; the list only ever shrinks, never grows silently.
- **FOVE hooks**: every plugin that adds one follows the same shape (gate on
  `functional_outcome.enabled` → `StateCapture` → labeled captures around
  the real action → an oracle → `reconcile_findings`/`fold_reconciliation`)
  — copy an existing plugin's hook (e.g. `colors.py` or `views.py`) rather
  than inventing a new shape. A shared capture-gate helper is a known,
  low-urgency refactor opportunity (Finding 9).
- **Diagnostics**: `diagnostics/flight_recorder.py` (opt-in forensic
  snapshotting, see `docs/FLIGHT_RECORDER_DESIGN.md`),
  `diagnostics/console_harvester.py` (shared, cursor-based browser console
  buffer — never drain the driver's log directly, or other consumers miss
  entries), `diagnostics/function_tracer.py` (record-then-call-through JS
  instrumentation for engine-call evidence).

---

## 13. Test Execution Guide

```
pytest.ini:  testpaths = tests, addopts = -q --strict-markers
markers:     unit (fast, no browser/network), integration (fake drivers),
             regression (schema/behavior locks — change only deliberately)
```

- `python -m pytest` — full suite (949 tests as of this freeze; no real
  browser, no network, no Tkinter — everything driver-shaped is faked via
  `tests/conftest.py`'s `FakeDriver`/`FakeLogger`).
- `python -m pytest tests/regression/test_manufacturer_ratchet.py -v` —
  re-verify the frozen MSIL-string violation list hasn't drifted before any
  change to a scanned universal directory.
- Live/production validation is deliberately **not** part of the automated
  suite (no real browser in `tests/`) — it is run via `launcher.py` directly
  against the real site, as documented in the phase reports and this
  freeze's own Phase 3 verification.

---

## 14. Troubleshooting Guide

- **A multi-variant capability (compare) always SKIPs** → check
  `execution.debug_variant_limit` and whether `--debug` is active (§9, §11).
- **A module always reports PASS despite visible failures in the log** →
  check whether that module returns a nested `Dict[str,Dict]` shape; before
  2026-07-20 this was a structural gap (`docs/PRODUCTION_FREEZE_AUDIT.md`
  Finding 1, now fixed) — if a *new* plugin introduces this shape, confirm
  `status_from_nested_dict()` covers it (it does so generically, no new
  plumbing needed).
- **A toggle reports SKIP instead of PASS/FAIL** → check for a non-"active"-
  class state convention (aria-pressed, a different class token) — the
  multi-channel fallback (`TogglePlugin._multi_channel_toggle_check`)
  usually catches this; if it still SKIPs, the control likely opened a
  guided tour or a one-shot action panel instead of being a real toggle.
- **A historical report shows an accessory's "status" as a stringified
  Python dict** → that report predates the Finding-1 fix; the real
  per-field evidence (`add`/`remove`/`thumbnail`/`scene_confirmed_*`) is
  still in that same dict, just not rolled up into a top-level verdict.
- **Discovery misses a capability entirely** → check the Self-Evaluation
  report's `unknown_components` / `New Component Detected` entries before
  assuming it's absent from the site — CLAUDE.md's False Pass Prevention
  means an undiscovered capability is reported as uncertain, never silently
  treated as PASS or omitted.

---

## 15. Engineering Decisions

**Approaches deliberately rejected, and why:**

- **Hardcoded logic** (manufacturer-specific selectors/strategy baked into
  universal layers) — rejected because it directly contradicts the
  project's primary objective (complete, assumption-free website
  understanding for *any* configurator) and would silently break on the
  first non-MSIL site. Where MSIL-specific logic must exist (the frozen
  `pages/*.py`), it is isolated behind a plugin/adapter boundary and
  tracked by the manufacturer ratchet so it can never expand unnoticed.
- **Fixed sleeps** — rejected everywhere a real signal exists, because a
  fixed delay is either wastefully slow (worst-case padding) or intermittently
  wrong (too short on a slow network/device) — replaced by `SmartWait`'s
  polled, signal-based waits (§10) and the multi-channel `VerificationEngine`.
- **Preview simulation** — rejected as a substitute for a real state-change
  observation; every confirmation in this codebase (behavioral probes,
  generic capability confirmation, FOVE oracles) requires an *actually
  observed* independent change, never a simulated/assumed one.
- **Long-press simulation** — rejected for the same reason as preview
  simulation: an assumed interaction result is exactly the kind of
  unverified claim CLAUDE.md's False Pass Prevention forbids.
- **Manual camera mapping** — rejected in favor of the native
  `setAccessorieCamera`/`exitAccessoriesView` presentation calls (§8):
  letting the site's own 3D engine own its camera logic avoids maintaining
  a parallel, inevitably-drifting mapping of part IDs to camera positions.
- **Accessory categorization** (grouping accessories by a fixed taxonomy to
  drive validation logic) — rejected; validation is driven entirely by
  discovered, per-item runtime evidence (`add`/`remove`/`thumbnail`/
  `scene_confirmed_*`), never by which "category" an accessory happens to
  fall into.
- **All-pairs comparison** (testing every variant against every other
  variant in Compare) — rejected as unnecessary combinatorial cost; a
  single circular round (§9) exercises the Compare capability exactly once
  per variant, which is sufficient since the companion's only role is
  activating the site's Compare button, not itself being the subject under
  test.

**Why the final implementation follows the production One3D engine**: every
capability that could plausibly be validated by inference or DOM-only proxy
instead defers to the site's own runtime engine state when discovery proves
that state is available (colors' `getColorData`, accessories'
`getAddedAccList()`, the runtime API test generator's inventory-driven
checks) — the engine's own ground truth is strictly more reliable than any
DOM proxy this framework could construct independently, and using it is
what makes the difference between "the button looks clicked" and "the
scene actually changed."

**The complete engineering journey** (see the referenced phase reports for
full detail on each):

1. **v2 (MCAP)** — an MSIL/NEXA-specific Selenium framework, functional but
   not universal (branding residue from this era — "MCAP v2" — is flagged
   as a cosmetic cleanup item in `docs/PRODUCTION_FREEZE_AUDIT.md` Finding 7).
2. **2026-07-02 — `docs/ARCHITECTURE_AUDIT.md` (v3 audit)**: found that v2's
   universal *mechanisms* (adapter registry, plugin registry, precondition
   gate) were real, but the universal *contract* was still the MSIL/NEXA
   workflow in disguise — proven live against a genuinely non-MSIL site
   (MG Majestor) whose correct `changeVariant` method was found and
   rejected by an over-narrow verification signal.
3. **Phases 0-6 (2026-07-02, same day, sequential, each with its own
   completion report)**: Phase 0 (safety net/regression baseline), Phase 1
   (Multi-Channel Verification Engine — replacing the single-signal
   behavioral probe), Phase 2 (Picker Contract Inversion — decoupling the
   universal contract from `VariantPage`'s own method list), Phase 3
   (Runtime API Engine — the vendor-neutral detector/test-generator, §6),
   Phase 4 (Lifecycle Formalization + Capability Matrix), Phase 5 (Durable
   Selectors + Learning Mode Repair), Phase 6 (Runtime & Hygiene).
4. **Functional Outcome Validation Engine (FOVE) roadmap** (post-Phase-6
   through this campaign): additive per-plugin observation hooks
   (colors/toggles/environment/interior/variants/views/accessories) cross-
   checking DOM-level success claims against independent runtime-API and
   self-consistency evidence — off by default, gated by
   `functional_outcome.enabled`/`reconciliation_enabled`, never able to
   replace a plugin's own real validation result, only additively fold in
   a confirmed finding.
5. **Accessories Native Presentation v1→v3** (this campaign, §8) — from a
   camera-alignment call with no cleanup wait, through root-cause
   investigation and a v2 cleanup call, to a v3 fix closing the one proven
   synchronization gap, confirmed via live, fine-grained, multi-accessory
   instrumentation.
6. **Compare architecture verification + circular-next companion fix**
   (this campaign, §9) — disproving a "standalone Compare Video capability"
   premise with live evidence, then implementing the one real, narrowly-
   scoped gap found (companion selection).
7. **Production Freeze audit** (this campaign, `docs/
   PRODUCTION_FREEZE_AUDIT.md`) — a full-repo sweep finding and fixing one
   CRITICAL false-PASS-immune reporting gap (accessories module status),
   plus a set of lower-severity dead-code/documentation/consistency
   findings carried forward as known limitations rather than fixed in this
   pass, per explicit scope ("do not implement new features"). A second
   CRITICAL finding (Finding 13) surfaced only once Phase 3's own fresh,
   full, non-`--debug` 3-variant live run was performed for the first time
   this campaign: the runtime API test generator false-FAILed all 3
   variants on 3 specific methods, root-caused to a slow/hanging getter
   never excluded from that code path, and toggle-shaped methods called
   with the wrong arity. Fixed, including a regression self-caught and
   corrected mid-fix (an overly strict arity threshold briefly turned 6
   genuinely-working toggles into false SKIPs before live re-verification
   caught it) — both CRITICAL findings closed, live-re-verified twice more,
   and a final, definitive fresh 3-variant run completed with 51/51 modules
   passing, 0 FAIL, 0 exceptions, before Production Freeze was declared.
