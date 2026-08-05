# UCIP Flight Recorder — Universal Diagnostic & Observability Framework

**Status:** Current reference — design doc for the Flight Recorder diagnostic capture system, still the live implementation (disabled by default; see `config.json`'s `flight_recorder.enabled`).

Status: **Implemented and live-verified (2026-07-11).** Core framework (§1-14) shipped first with
only the `FAIL` trigger wired; then extended, in the same additive/optional/backward-compatible
discipline, to 7 more trigger types (§15). `UNKNOWN_COMPONENT` remains gated-but-unfired — see §15.

## 1. Purpose

Today, explaining *why* something failed on an unfamiliar configurator means re-running the site
by hand and hoping to catch the same state twice — exactly what happened in
`docs/RCA_TOGGLE_OFF_FAILURE.md`, where 24 synthetic reproduction attempts came back clean while
the real failure kept recurring in production runs. The Flight Recorder exists so that the *next*
unexplained failure — on MSIL, or on a configurator UCIP has never seen before — comes with a
complete evidence package attached automatically, instead of requiring a fresh investigation from
zero.

This is not a fix for the DOORS/ORVM/WHEELS issue. It is infrastructure so that issue class never
requires 24 blind reproduction attempts again.

## 2. Principles (non-negotiable, per your direction)

1. **Optional.** Disabled by default. When disabled, it costs one boolean check and nothing else.
2. **Never affects normal execution.** It cannot change a pass/fail outcome, a timing value, a
   selector, or control flow. It only *observes* and *writes files*.
3. **Universal.** No manufacturer assumptions, no hardcoded selectors. Every capturer uses
   generic WebDriver/JS/Performance APIs that work identically on MSIL, a brand-new configurator,
   or anything in between.
4. **Best-effort and fail-safe.** A capture step that throws is caught, logged into the
   snapshot's own manifest as a partial-capture note, and never propagates — a broken capturer
   can degrade its own evidence, never the test run.
5. **Self-contained.** One snapshot must be enough, on its own, to reconstruct what the page
   looked like and what the engine believed, without re-running anything.

## 3. Non-Goals

- Not a retry mechanism, not a fix, not a confidence booster — it changes nothing about what
  gets reported as PASS/FAIL.
- Not a replacement for `reports/self_evaluation.py`, the JSON/HTML reporters, or the Discovery
  Coverage Analyzer — those summarize outcomes across a run. The Flight Recorder captures raw
  forensic evidence for individual events. (A future, separate change could have the reporters
  link to a snapshot per failed check — out of scope here.)
- Not always-on in CI by default.

## 4. Relationship to Existing UCIP Systems (reuse, not duplication)

Several requested capture types already have a working implementation elsewhere in UCIP. The
Flight Recorder calls these directly instead of reimplementing them:

| Requested evidence | Existing UCIP source reused |
|---|---|
| Screenshot | `utils/screenshot.py` (`ScreenshotCapture`) |
| Browser console / JS errors | `pages/base_page.py` (`get_js_errors` pattern — `driver.get_log("browser")`) |
| Network activity | `utils/waits.py` (`SmartWait.for_network_idle`'s `performance.getEntriesByType('resource')` script) |
| Runtime API inventory | `discovery/runtime_api/`, `discovery/one3d_inventory.py` (already-discovered inventory object, serialized, not re-probed) |
| Capability Matrix / Blueprint | `discovery/blueprint.py`, `discovery/capability_engine.py` (already-built objects for the run, referenced/serialized, not regenerated) |
| Verification timeline / confidence | `discovery/verification.py` (`VerificationEngine` channel scores, already computed per Phase 1) |
| Discovery timeline | `discovery/analyzer.py`'s `DiscoveryPipeline` `PhaseRecords` (Phase 4) |
| Unknown-component reporting | Directly fulfils the existing CLAUDE.md requirement ("Unknown Interactive Component" must ship with location/DOM path/screenshot/confidence/reason/recommendation) — this framework *is* that mechanism, not a separate one |

Net new code is the orchestrator, the capturers that don't exist yet (DOM snapshot, mutation
summary, element state, plugin/adapter state), and the storage/manifest layer.

## 5. High-Level Architecture

```
                 ┌───────────────────────────────────────────┐
                 │   Any validator / plugin / page / the      │
                 │   VerificationEngine — UNCHANGED           │
                 │   (still just calls logger.fail(), or      │
                 │    produces a Verdict with a confidence)   │
                 └───────────────────┬─────────────────────────┘
                                     │ (existing call, untouched)
                                     ▼
                 ┌───────────────────────────────────────────┐
                 │   ONE optional hook (see §9)                │
                 │   fires a TriggerEvent, fire-and-forget     │
                 └───────────────────┬─────────────────────────┘
                                     ▼
                 ┌───────────────────────────────────────────┐
                 │           diagnostics/flight_recorder.py    │
                 │  • enabled? sampled? rate-limited? dedup?   │
                 │  • bounded capture budget (default 2s)      │
                 │  • never raises                             │
                 └───────────────────┬─────────────────────────┘
                                     ▼
        ┌────────────────────────────────────────────────────────────┐
        │                 diagnostics/capture/*.py                    │
        │  dom · screenshot · console · network · mutation · element  │
        │  runtime_api · blueprint · verification_timeline ·           │
        │  discovery_timeline · plugin_state · adapter_state           │
        │  — each: try/except, generic APIs only, no site assumptions │
        └────────────────────────────────┬─────────────────────────────┘
                                          ▼
                 ┌───────────────────────────────────────────┐
                 │   diagnostics/snapshots/<run>/<snapshot>/    │
                 │   manifest.json + one file per capturer      │
                 └───────────────────────────────────────────┘
```

## 6. Trigger Model

A capture is *offered* (not forced) whenever one of these already-existing signals fires:

| Trigger | Source (existing, unmodified) | Config gate |
|---|---|---|
| A check reports FAIL | `logger.fail(...)` (every validator/plugin/page already calls this) | `trigger.on_fail` |
| A verdict's confidence drops below threshold | `discovery/verification.py` `Verdict.confidence` | `trigger.on_low_confidence` + `confidence_threshold` |
| A verdict is `inconclusive` / `rejected` | `discovery/verification.py` | `trigger.on_inconclusive` |
| An interactive component can't be classified | `discovery/component_classifier.py` "unknown" path | `trigger.on_unknown_component` |
| Developer-forced capture of everything | `developer_mode` config flag (already exists) | `trigger.capture_all_in_developer_mode` |

Each `TriggerEvent` carries only plain data — no engine object is mutated:
`status, confidence, variant, module, browser_id, check_name, reason, component_ref (optional),
timestamp`. The recorder decides, from config alone, whether to actually spend the capture
budget — callers never need to know or care whether a capture happened.

## 7. Snapshot Contents

One snapshot = one directory, one `manifest.json`, one file per successfully-captured item.
Every item maps directly to something you listed:

| Your requirement | File | How captured |
|---|---|---|
| Verification timeline | `verification_timeline.json` | Serialize the component's channel history + confidence trend from `VerificationEngine` |
| Discovery timeline | `discovery_timeline.json` | Serialize relevant `PhaseRecords` (timed phases) from the run's `DiscoveryPipeline` |
| DOM snapshot | `dom.html` (capped, default 2 MB) or `dom_summary.json` if over cap | `document.body.outerHTML`, plus a structural tag/class/id summary as a fallback |
| Runtime API inventory | `runtime_api.json` | Serialize the already-discovered inventory object (no re-probing) |
| Capability Matrix | `capability_matrix.json` | Serialize the run's existing matrix object |
| Blueprint | `blueprint.json` (or a hash-linked pointer if it's large and shared across many snapshots in the same run, to avoid duplicating megabytes per snapshot) |
| Browser console | `console.json` | `driver.get_log("browser")`, full recent buffer, not just SEVERE |
| JavaScript errors | included in `console.json`, filtered view | same source, `level in (ERROR, SEVERE)` |
| Network activity | `network.json` | `performance.getEntriesByType('resource')` — name/duration/size/startTime, recent window |
| CSS classes / attributes | `element_state.json` | If a selector is known: `getAttribute('class')`, all attributes, computed transition/animation state, `getBoundingClientRect()`, visibility. If no selector is known: skipped, never guessed |
| Tooltip state | included in `element_state.json` if the element exposes `tooltip-target` (generic attribute read, not Nexa-specific — any attribute name can be requested) |
| Plugin state | `plugin_state.json` | Calls an **optional** `describe_state()` a plugin MAY implement; absent on any plugin that doesn't define it (every existing plugin needs zero changes) |
| Adapter state | `adapter_state.json` | Same optional-method pattern against the active adapter |
| Screenshot | `screenshot.png` | `ScreenshotCapture` (existing, reused as-is) |
| Mutation summary | `mutation_log.json` | A generic, lazily-installed `MutationObserver` ring buffer (same technique proven in the RCA probes), draining only what changed since the trigger's check began, not the whole page history |
| Performance information | `performance.json` | `performance.now()`, `performance.timing`/`navigation` entries, resource counts, memory info where Chrome exposes it |
| Anything else that helps | `manifest.json` | Trigger metadata, which capturers ran/skipped/errored, capture duration per capturer, truncation flags |

## 8. Storage Layout & Retention

```
diagnostics/
  snapshots/
    <run_id>/
      <ISO-timestamp>__<variant>__<module>__<check>/
        manifest.json
        screenshot.png
        dom.html
        element_state.json
        console.json
        network.json
        mutation_log.json
        runtime_api.json
        capability_matrix.json
        blueprint.json
        verification_timeline.json
        discovery_timeline.json
        plugin_state.json
        adapter_state.json
      snapshots_index.json      # one row per snapshot in this run, for quick scanning
```

Retention mirrors the existing `learning_mode.max_age_hours` pattern already in `config.json` —
same shape, same idiom, nothing new to learn: `flight_recorder.retention.max_age_hours` (default
72h), swept at launcher startup, purely additive.

## 9. Integration Footprint — the only part that touches existing files

Everything above is 100% new code under a new `diagnostics/` package. To actually *fire*
automatically, exactly **two** existing files need one small, additive, config-gated line each —
nothing existing is changed or removed:

1. **`utils/logger.py`** — add one optional hook, following the *exact same pattern already in
   this file* for GUI updates (`set_gui_callback` / `_emit_gui`, called from inside `fail()` /
   `pass_()` today). A new `set_diagnostic_hook(callback)` + one `self._emit_diagnostic(...)` call
   at the same point `_emit_gui` is already called. When no hook is registered (default), this is
   a single `if self._diagnostic_hook:` check — identical cost profile to the GUI hook that
   already ships in production today.
2. **`runner/browser_manager.py`** — one additive line after driver creation,
   `if flight_recorder.enabled: flight_recorder.register_driver(browser_id, driver)`, so the
   hook in (1) can find which live driver a given `browser_id` refers to when it fires. No
   existing line is changed; nothing is removed; the call is a no-op when the feature is off.

No other file changes. Nothing in `pages/`, `validators/`, `plugins/`, `discovery/`, or any MSIL
adapter code is touched. **I'm flagging this explicitly for your sign-off before writing any
code**, since you've been strict about "do not modify" — this is the one place that qualifies as
touching an existing file, and I want that decision made deliberately, not slipped in.

## 10. Safety & Isolation Guarantees

- Top-level `try/except` around the entire `maybe_capture()` call — it can never raise into the
  caller.
- Wall-clock capture budget (default 2000 ms total); on overrun, partial snapshot is saved and
  `manifest.json["truncated"] = true`.
- Thread-safe driver registry (same lock idiom already used in `BrowserManager._id_lock`), safe
  under `parallel_browsers` > 1.
- Zero additional navigation, clicks, or state-changing JS — purely read-only observation.
- Sampling/rate-limit knobs (`max_snapshots_per_run`, `max_snapshots_per_check`) so a check that
  fails in a tight loop can't fill the disk or slow the run down.

## 11. Universality Guarantee

Every capturer is written against generic Selenium/DOM/Performance/console APIs only. The only
configurator-specific input any capturer accepts is an *optional* selector/xpath passed in the
`TriggerEvent` (when the caller happens to know which element failed) — if absent, the capturer
falls back to page-level generic evidence instead of guessing a selector. This is the same
discipline already mandated for the rest of UCIP's universal layer, applied to observability.

## 12. Configuration Surface (additive block, off by default)

```json
"flight_recorder": {
  "enabled": false,
  "trigger": {
    "on_fail": true,
    "on_low_confidence": true,
    "on_inconclusive": true,
    "on_unknown_component": true,
    "confidence_threshold": 0.5,
    "capture_all_in_developer_mode": false
  },
  "capture": {
    "dom": true, "screenshot": true, "console": true, "network": true,
    "mutation": true, "element_state": true, "runtime_api": true,
    "capability_matrix": true, "blueprint": true, "verification_timeline": true,
    "discovery_timeline": true, "plugin_state": true, "adapter_state": true
  },
  "limits": {
    "max_snapshots_per_run": 50,
    "max_snapshots_per_check": 3,
    "capture_timeout_ms": 2000,
    "max_dom_bytes": 2000000
  },
  "retention": { "max_age_hours": 72 }
}
```

## 13. Open Decisions Needing Your Input

1. **Integration footprint (§9)** — **DECIDED (2026-07-11): approved.** Proceed with the two
   additive hooks in `utils/logger.py` and `runner/browser_manager.py` as described.
2. **Default confidence threshold** (0.5 proposed) — proceeding with 0.5 as a config default;
   trivially changeable in `config.json`, not load-bearing on the architecture.
3. **Reporting linkage** — deferred. Proposed as a separate, later change against `reports/`,
   not part of this first cut.

### The zero-touch alternative, for completeness

A pure `logging.Handler` attached externally to the existing logger (Python's `logging` module
supports multiple handlers on one logger natively) would need **no file changes at all** — but
without a driver registry it can only capture the *log timeline* (every PASS/FAIL/timing line,
already rich — verification/discovery sequencing, confidence, module/variant/browser stamps),
not physical evidence (screenshot, DOM, console, network, mutation, element state). Given your
list explicitly asks for screenshots, DOM snapshots, and console/network activity, I'm
recommending the two-line integration in §9 over this alternative, but it's your call.

## 14. Phased Implementation Plan (once approved)

- **Phase A** — core orchestrator, storage/manifest layer, the two integration hooks, and the
  capturers that reuse existing UCIP code as-is (screenshot, console, network, runtime API,
  blueprint, verification timeline). Gets the framework live end-to-end on the simplest path.
- **Phase B** — the net-new capturers: DOM snapshot/summary, mutation ring buffer, element state,
  plugin/adapter optional `describe_state()`.
- **Phase C** (optional, separate approval) — reporting linkage in `reports/`.

Each phase gets its own regression test pass (fake-driver based, no live browser needed for most
of it) before moving to the next, per the project's existing phase discipline. Nothing in this
plan touches MSIL or changes Universal Engine behavior at any phase.

## 15. Extension: the 7 additional triggers (2026-07-11)

Phase A shipped with only `FAIL` wired (via `utils/logger.py`'s hook). The user asked to activate
the remaining trigger types "in a similarly additive manner." Before writing any code, an
Explore agent mapped where each concept already exists in the engine today — the rule was: hook
only a **real, pre-existing decision**, never invent one. Findings:

| Trigger | Real existing decision? | Where |
|---|---|---|
| LOW_CONFIDENCE | Yes | `discovery/verification.py`, all 3 `VerificationResult` return points |
| INCONCLUSIVE | Yes | `discovery/verification.py`, the same final return (verdict check) |
| UNSUPPORTED_COMPONENT | Yes | `runner/precondition_gate.py`'s capability-requirement gate (2 branches) |
| DISCOVERY_ANOMALY | Yes (partial) | `discovery/pipeline.py`'s per-phase exception handler — only "phase raised," not "phase timed out" or "phase found zero components" (neither exists in code) |
| PLUGIN_EXCEPTION | Yes | `runner/execution_engine.py`'s `_run_module()`, the `except Exception` around `plugin.run()` |
| RUNTIME_API_MISMATCH | Yes | `validators/one3d_api_validator.py`, DOORS/LIGHTS/SUNROOF `_fail()` branches (ORVM/WHEEL deliberately excluded — their getters are already documented as unreliable and no longer checked) |
| ADAPTER_FALLBACK | Yes | `discovery/variant_discovery.py`, the adapter-tier-exhausted → generic-DOM-heuristic transition |
| BLUEPRINT_MISMATCH | Yes | `discovery/analyzer.py`'s `_phase_persist()`, the Learning-Mode cached-vs-live variant-drift check |
| **UNKNOWN_COMPONENT** | **No** | Every discovered element already gets *some* kind (a named pattern, `toggle_generic`, `interactive_cluster`, or `feature_cluster`) — there is no "could not classify at all" branch anywhere. Inventing one would be a new classifier behavior, not an observability hook, so **nothing calls this trigger**. `diagnostics/hooks.on_unknown_component` and the config toggle exist and are tested, ready for if/when such a branch is deliberately added — a decision for the user, not assumed here. |

**Implementation**: `diagnostics/hooks.py` (new) — one thin, self-protecting function per trigger
that never raises and costs one dict lookup when disabled; `diagnostics/flight_recorder.py`'s
`_should_trigger()` generalized from an if/elif chain to a config-key lookup table (adding a
future trigger type needs no further changes there). `TriggerEvent` gained an optional `driver`
field so call sites that hold a driver reference but no `browser_id` (e.g. `VerificationEngine`)
still get full screenshot/DOM/console capture rather than degrading to context-only.

**Footprint**: 7 existing files touched, each with a small, additive, no-op-when-disabled
snippet (an import + 1-3 line call at an existing decision point) — `discovery/verification.py`,
`runner/execution_engine.py`, `runner/precondition_gate.py`, `discovery/pipeline.py`,
`validators/one3d_api_validator.py`, `discovery/variant_discovery.py`, `discovery/analyzer.py` —
plus `config/config.json` (6 new trigger toggles, all default-on, `flight_recorder.enabled`
stays `false`).

**Verification**: 346 tests green (was 333; +13 new, zero regressions). Live-verified twice
against real browsers: (1) the original FAIL path re-confirmed still works; (2) `ADAPTER_FALLBACK`
fired correctly end-to-end against a real, unfamiliar non-Nexa configurator (MG Majestor,
`cars.mgmotor.co.in`) — all 8 capturers succeeded, producing a real screenshot, DOM, console
(genuine WebGL warnings), 128 real network entries, and memory/performance data. Both smoke-test
snapshot artifacts were deleted after verification.
