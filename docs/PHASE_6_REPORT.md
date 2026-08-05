# UCIP v3 — Phase 6 Completion Report: Runtime & Hygiene

**Status:** Historical — phase completion record from the 2026-07-02/03 v3 architecture-audit track (distinct from the unrelated, later 2026-07-24/25 AI-Assisted/RCA/Historical-Intelligence/Reporting phase track -- see docs/HISTORICAL_INTELLIGENCE_ARCHITECTURE.md's own note on this naming collision). **Not the same Phase 6 as `docs/FINAL_REPORTING_INTEGRATION_PROPOSAL.md`** — this one covers Runtime & Hygiene. The code this describes is still live, not superseded. See `docs/PROJECT_STATUS_FINAL.md` for current status.
**Date:** 2026-07-03 · **Status:** ✅ Complete — **final phase of the audit roadmap**

---

## 1. Regression Results

| Metric | Phase 5 baseline | After Phase 6 |
|---|---|---|
| Tests | 248 | **263** (+15) — all passing |
| Suite runtime | ~30 s | ~30 s |
| Coverage (engine packages) | 67 % | **68 %** |
| Manufacturer-ratchet violations | 12 files | **11 files** (utils/logger.py cleaned) |
| Audit defects resolved this phase | — | **D4** (parallel double discovery) + D9 partial (engine-path sleeps) + D10 (Settings global) + L14 (GrandVitara) + L15 (modules catalog) |

## 2. What Was Built

### 2.1 Scout blueprint reuse in parallel mode (audit D4)
The old parallel flow paid full discovery **per browser**: a scout session discovered variants and threw everything else away, then every worker re-ran launch + fingerprint + segmentation + API probe + semantic classification from scratch (~83 s each on the MG baseline).

Now `ExecutionEngine.understand()` is an extracted, reusable Understand step. The scout runs it once and keeps the **whole blueprint**; every worker receives it and — after live re-validation in its own session using the Phase 5 machinery (recipe re-tagging + pattern spot check) — reuses the components, framework fingerprint, region map, and runtime-API info, recording a `scout_blueprint_reuse` phase in its timeline. Validation failure falls back to full fresh discovery (always safe). **Variant discovery still runs live per worker** — selection requires a verified picker bound to that session; reuse never substitutes for verification. Expected effect: the per-worker semantic sweep disappears, roughly halving multi-browser wall-clock discovery overhead.

### 2.2 SmartWait: network-idle signal + engine sleeps replaced (audit D9, engine scope)
- New `SmartWait.for_network_idle()` — resource-timing entry count stable across polls; framework-agnostic; never raises. Composed into `for_full_stable_state()` (page ready → **network idle** → DOM settled → canvas stable), so launch readiness, hard-refresh recovery, and every stabilize phase now wait for models/textures to actually finish instead of hoping.
- The engine's fixed `time.sleep(8)` after a hard refresh is gone — replaced by the composed smart settle (returns as soon as the page is genuinely done, caps at 30 s).
- `for_react_settle` hardened against non-integer poll values (mid-navigation pages).
- Per the audit's scope note, remaining sleeps live in legacy page objects (adapter territory, unchanged by design), the small post-click settles in generic pickers (superseded by the verification engine's adaptive polling for every decision that matters), and the deliberate legacy reset fallback.

### 2.3 Settings injection (audit D10)
`ExecutionEngine`, `TestRunner`, `ParallelRunner`, `JSONReporter`, and `HTMLReporter` all accept `settings=` with the singleton as the composition-root default. Runners thread their settings into the engines and scout they build. Tests and any future multi-config embedding can now pass isolated configuration; zero behavior change for existing callers.

### 2.4 Hygiene (audit L14/L15) + Developer Mode
- `AutoLogger` default name: `"GrandVitara"` → `"UCIP"` — the last vehicle name in infrastructure; `utils/logger.py` leaves the ratchet.
- `config.json.modules` no longer enumerates an MSIL-era module catalog: it is now a documented **override map** ("every discovered kind runs by default; set `'<kind>': false` to disable one") — semantically identical (everything was `true`), vocabulary now discovery-driven.
- **Developer Mode** (`config.json: "developer_mode": true`, default off): `reports/developer_mode.py` renders the full artifact set as text after a run — lifecycle phase timeline, website fingerprint, region map, runtime-API inventory, variant map **with verification evidence**, component tree with confidence, Capability Matrix, Plugin Compatibility Matrix, recommendations. Pure rendering over recorded data; wired into the CLI. **Production Mode** (default) keeps exactly today's minimal output — completing the spec's mode split.

## 3. Phase 6 Test Additions (+15)

`tests/unit/test_phase6_runtime.py` — network-idle true/false/unreadable matrix; react-settle non-int robustness; scout reuse (session blueprint built with deep-copied components + reuse phase record, rejection on recipe failure / spot-check failure, survival of variant-discovery failure, signature locks); Settings injection for engine/reporters/runners; logger default-name lock; developer-mode default-off; artifact rendering completeness + graceful degradation.

## 4. Recommended Manual Gate

```
python launcher.py --url https://cars.mgmotor.co.in/visualizer/majestor --browsers 2
python launcher.py --url https://www.nexaexperience.com/configurator/grand-vitara
# then set "developer_mode": true and re-run one of them
```
Expected: the parallel run's workers log `Reusing scout blueprint — semantic re-discovery skipped` with a `scout_blueprint_reuse` phase (wall-clock discovery roughly halved vs the Phase 5 gate); identical PASS/FAIL/SKIP outcomes; log files named `UCIP` context; with developer_mode on, the artifact dump prints after the summary.

## 5. Migration Roadmap: Complete

All phases of the approved audit (docs/ARCHITECTURE_AUDIT.md §7) are done:

| Phase | Delivered | Report |
|---|---|---|
| 0 | Regression safety net (0 → 126 tests), reporting fixes D8/D11, CI gate | PHASE_0_REPORT.md |
| 1 | Multi-channel Verification Engine, confidence scores, DEFAULT_VARIANT eliminated | PHASE_1_REPORT.md |
| 2 | VariantPicker protocol, adapter sniff gates, Nexa choreography → adapter, compare as declared capability | PHASE_2_REPORT.md |
| 3 | Runtime API Engine: vocabulary detection, inventory-driven test generation, RuntimeApiInfo | PHASE_3_REPORT.md |
| 4 | Lifecycle pipeline, real confidence tiers, Capability + Plugin Compatibility Matrices, Self-Evaluation | PHASE_4_REPORT.md |
| 5 | Durable selector recipes, self-healing re-tagging, Learning Mode repair + full artifacts | PHASE_5_REPORT.md |
| 6 | Scout reuse (D4), network-idle waits, Settings injection, Developer Mode, hygiene | this report |

**Cumulative before/after (v2 baseline → v3):** 0 → 263 automated tests; verification 1 blind channel → 8 weighted channels with confidence; MG variant accuracy 0/6 (fabricated DEFAULT_VARIANT) → 6/6 verified; ~76 s of hardcoded-assumption dead time per non-Nexa session → ~seconds; manufacturer strings in universal layers 16 → 11 files (ratchet-enforced, shrink-only); every spec artifact (fingerprint, blueprint, variant map, capability matrix, plugin compatibility, API inventory, self-evaluation, phase timeline) now produced on every run.

**Remaining long-tail (beyond the phase plan, tracked by the ratchet):** the migration strategy's final deletion criteria — relocating `pages/`, `pattern_library.py`, and `One3DAPIValidator` under `adapters/msil_nexa/` so the universal layers contain zero manufacturer strings. The 11 remaining ratchet entries are exactly that quarantined legacy data plus historical docstring references; the ratchet blocks any new violation and forces each cleanup to shrink the list.

## 6. Next

The audit roadmap is complete. Recommended next steps, in order: (1) run the §4 manual gates on both baseline URLs plus 1–2 additional public configurators per the universal-validation mandate; (2) the pages/pattern-library relocation as a mechanical follow-up; (3) let the Self-Evaluation reports from real runs drive the next round of engine-strengthening priorities.
