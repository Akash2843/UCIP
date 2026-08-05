# UCIP v3 — Phase 2 Completion Report: Picker Contract Inversion

**Status:** Historical — phase completion record from the 2026-07-02/03 v3 architecture-audit track (distinct from the unrelated, later 2026-07-24/25 AI-Assisted/RCA/Historical-Intelligence/Reporting phase track -- see docs/HISTORICAL_INTELLIGENCE_ARCHITECTURE.md's own note on this naming collision). The code this describes is still live, not superseded. See `docs/PROJECT_STATUS_FINAL.md` for current status.
**Date:** 2026-07-02 · **Status:** ✅ Complete — awaiting approval to begin Phase 3

---

## 1. Regression Results

| Metric | Phase 1 baseline | After Phase 2 |
|---|---|---|
| Tests | 154 | **188** (+34) — all passing |
| Suite runtime | ~18 s | ~23 s |
| Coverage (engine packages) | 61 % | **62 %** |
| — `adapters/base.py` (Adapter SDK) | 88 % | 94 % |
| — `discovery/variant_discovery.py` | 97 % | 97 % |
| Behavior locks consciously changed | — | Exactly the 2 designated ones (classifier compare-lock, generic-picker contract lock) — nothing else moved |

## 2. What Was Inverted

Before Phase 2, the universal contract was the MSIL/NEXA workflow: every picker had to implement `open_panel / open_change_variant_dialog / reset_filters / click_customise / click_explore / add_to_compare`, the engine hardcoded the Nexa reset choreography, the classifier injected a `compare` step on every site, and launch waited 20 s for a Nexa button on every configurator on Earth. After Phase 2, **the engine defines only the lifecycle; adapters declare everything else.**

### 2.1 `VariantPicker` protocol (`adapters/base.py`) — audit W1/L9 resolved
Three methods + declared capabilities: `list_options()`, `select(name)`, `reset()`, `capabilities: frozenset` with `supports(cap)`. Optional concepts (compare tray, customise tab) are **declared capabilities**, never mandatory methods a generic picker must fake:
- `NexaVariantPicker` (new, in the MSIL adapter) declares `{"compare", "customise", "explore"}` and passes legacy methods through to the wrapped `VariantPage` for the plugins that drive them.
- `GenericVariantPage` and `ApiVariantPicker` are now real `VariantPicker` subclasses declaring **no** capabilities — the "fake `open_panel() → True`" surface survives only as a documented transitional layer, no longer as their identity.
- `VariantsPlugin` prefers `select()`, falls back to the legacy surface; the engine's reset prefers `reset()` with a legacy-sequence fallback for pre-protocol third-party pickers. **Nothing external breaks.**

### 2.2 Nexa choreography moved home — audit L8 resolved
`ExecutionEngine._reset_for_next` is now `picker.reset()` + hard-refresh retry. The exact explore→panel→dialog→filters sequence moved verbatim into `NexaVariantPicker.reset()` inside `adapters/msil_nexa_adapter.py`, locked by a test asserting the call order. The engine contains zero manufacturer workflow.

### 2.3 Bounded sniff gate — audit L2/D5 resolved
`ConfiguratorAdapter.sniff(SniffContext) → bool` runs before `discover_variants()`: one cheap DOM query (`SniffContext.css_count`, never raises) decides whether the adapter's convention is even on the page. The MSIL adapter sniffs for its expand control in **milliseconds instead of burning its 30-second `open_panel` timeout** on every non-Nexa site. A sniff that raises = no-match; an adapter without `sniff()` keeps the old always-try behavior (back-compat). Adapter cost no longer scales with the number of registered adapters.

### 2.4 Generic-first launch readiness — audit L1 resolved
`LaunchPage._wait_for_configurator` no longer knows any selector (`test_launch_page_has_no_manufacturer_selector_left` enforces this). Readiness = generic stable-state signal; adapters may contribute optional `ready_hint` selectors, probed as **one combined query within a 5-second budget** — a hint can only shorten detection, never lengthen it. Nexa sites keep their fast path (the hint matches quickly); the MG site's launch tax drops from ~20 s to ≤5 s.

### 2.5 Compare is a declared capability + `frequency` scheduling — audit L7/W6 resolved
- The classifier's unconditional `compare` injection is **deleted**. `ExecutionEngine._declare_picker_capabilities()` appends a compare component only when the discovered picker declares the capability **and** ≥2 variants will run (idempotent against cached blueprints; attr-less legacy pickers keep v2's assume-yes default).
- `ComparePlugin` gained a real `precheck()` (capability + ≥2 variants), so the precondition gate filters it before `run()` — completing "plugins execute only after capability verification" for this step.
- Plugins declare `frequency: "per_variant" | "once_per_run"` (`ComparePlugin.frequency = "once_per_run"`); `PlanStep` carries it and the engine schedules purely off the field. **No plugin kind is special-cased in engine code anymore** — the `compare` literal is gone from the scheduler.

## 3. Metrics

| Metric | Before Phase 2 | After Phase 2 |
|---|---|---|
| Non-matching-site adapter cost | ~30 s per adapter per session (page-object timeout) | ~milliseconds (one sniff query); bounded as adapters grow |
| Launch readiness on unfamiliar sites | ~20 s hardcoded-selector wait + generic | ≤5 s hint budget + generic (hints only shorten) |
| Estimated MG Majestor dead time (launch+adapter, ×2 sessions in parallel mode) | ~100 s per run | **~10–14 s** per run (~90 % reduction) — to be confirmed by the live gate |
| Phantom compare step on non-compare sites | Injected everywhere, guaranteed SKIP row | Not scheduled at all (declared capability absent) |
| Manufacturer knowledge in engine/launch path | Reset choreography + ready selector + compare special-case | Zero — engine knows `reset()`, `frequency`, declared capabilities |
| Nexa/MSIL behavior | — | Identical by construction: same sniff→panel→dialog flow, same reset sequence (relocated verbatim, order-locked by test), same compare execution, ready path preserved via hint |
| Regression pass rate | 154/154 | **188/188** |

## 4. Architectural Decisions

1. **Wrapper over rewrite for the Nexa picker.** `VariantPage` stays byte-identical (battle-tested); `NexaVariantPicker` adds the protocol and owns the choreography. `pages/` relocation under `adapters/` remains a later mechanical step per the migration strategy — behavior inversion first, file moves second.
2. **Sniff is advisory and fail-closed.** `getattr`-based dispatch keeps pre-protocol adapters working (always-try); a raising sniff means no-match, so a buggy adapter can't stall discovery.
3. **Ready hints flow engine→launch, not pages→adapters.** The runner collects hints from the registry and passes them down — `pages/` never imports `adapters/`, keeping the dependency direction clean.
4. **Capability declaration happens at execution time, not classification time.** Compare existence depends on *which picker won* and *how many variants run* — facts the classifier can't know. This is also the template for Phase 4's full Capability Matrix.
5. **Legacy defaults preserved exactly where third parties could exist.** Attr-less pickers keep v2's assume-yes compare default; adapters without sniff are still tried. Behavior changes only where the platform's own components now declare truth.

## 5. Phase 2 Test Additions (+34)

- `tests/unit/test_adapter_sdk.py` (10) — protocol semantics, abstractness, both fallback pickers are real `VariantPicker`s, `SniffContext` never-raise, default sniff permissive, MSIL sniff gating, `NexaVariantPicker` delegation + **reset choreography order-lock** + legacy passthrough.
- `tests/unit/test_scheduling_and_capabilities.py` (14) — `PlanStep.frequency`, plugin-declared frequency in `build_plan`, all-plugins-valid-frequency sweep, `ComparePlugin.precheck` matrix (capability / ≥2 variants / legacy default), `VariantsPlugin` protocol preference, `_declare_picker_capabilities` matrix (declared/undeclared/<2/idempotent/legacy), `_picker_reset` dispatch.
- `tests/unit/test_launch_readiness.py` (7) — hint short-circuit, absent-hint bounded budget → generic, no-hints → generic, hidden-hint rejected, combined-selector probe, **no-manufacturer-selector source guard**.
- `tests/integration/test_variant_discovery.py` (+3) — sniff gate skips without page cost, sniff exception = no-match, sniff-less adapter back-compat.
- Consciously updated locks: classifier bare-page test (compare no longer injected), analyzer pipeline test, generic-picker contract test (now protocol-based).

## 6. Recommended Manual Gate (before approving Phase 3)

```
python launcher.py --url https://www.nexaexperience.com/configurator/grand-vitara
python launcher.py --url https://cars.mgmotor.co.in/visualizer/majestor
```
Expected on Nexa: identical PASS/FAIL results; log shows `Adapter 'msil_nexa' sniff` passing and the ready-hint fast path. Expected on MG: `Adapter 'msil_nexa' sniff: convention not present — skipped` (no 30 s wait), launch ready in seconds, **no VARIANT_COMPARE row at all**, and total run time reduced by roughly a minute and a half versus the 2026-07-02 18:39 baseline log.

## 7. Next (on approval)

**Phase 3 — Runtime API Engine**: move detection out of `validators/one3d_api_validator.py` into `discovery/runtime_api/`, detect any 3D-ish global (not just `toggleDoors`-bearing aliases), replace the fixed MSIL checklist with an inventory-driven test generator, and generalize `One3DInfo` → `RuntimeApiInfo` with a compatibility shim.
