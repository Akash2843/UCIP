# UCIP v3 — Phase 0 Completion Report

**Status:** Historical — phase completion record from the 2026-07-02/03 v3 architecture-audit track (distinct from the unrelated, later 2026-07-24/25 AI-Assisted/RCA/Historical-Intelligence/Reporting phase track -- see docs/HISTORICAL_INTELLIGENCE_ARCHITECTURE.md's own note on this naming collision). The code this describes is still live, not superseded. See `docs/PROJECT_STATUS_FINAL.md` for current status.
**Date:** 2026-07-02 · **Status:** ✅ Complete — awaiting approval to begin Phase 1

---

## 1. Regression Summary

| Metric | Value |
|---|---|
| Test files | 16 (11 unit · 5 integration · 2 regression modules) |
| Tests | **126 — all passing** |
| Suite runtime | ~35 s (no browser, no network — CI-safe) |
| Line coverage (all engine packages) | **57 %** overall |
| Coverage — discovery/ (the Universal Engine core) | **≈ 93 %** (analyzer 97 %, classifier 95 %, cache 95 %, capability engine 94 %, probes/scanners/blueprint 100 %) |
| Coverage — reporting | summary 100 %, json_reporter 100 %, html_reporter 80 % |
| Engine behavior changed | **None** (verified below) |

Low-coverage remainder is exactly the code Phase 0 was forbidden to touch:
browser-bound paths (`browser_manager`, `ExecutionEngine.run` loop,
`One3DAPIValidator` live checks, `pages/*`) that require a real Chrome
session. They are exercised by the live-run gate (see §6), and their pure
helpers (`_normalise_result`, `VariantResult`, `_split`, precondition gate)
are unit-tested.

## 2. Test Coverage by Audited Area

| Requested area | Tests (files) |
|---|---|
| Website Discovery | `test_discovery_probes` (framework/region/dom scanners), `test_blueprint`, `test_analyzer` (full pipeline over fake driver), `test_component_classifier` |
| Variant Discovery | `test_variant_discovery` (3-tier orchestration incl. behavioral rejection + never-abort), `test_generic_variant_page` |
| Feature Discovery | `test_feature_vocabulary` (incl. first-match-wins lock + manufacturer-free guard), feature-scanner tests in `test_discovery_probes` |
| Verification Engine | `test_verification` — behavioral probe channels, `wait_for_change` timing, all 8 precondition-gate outcomes, API-picker verify loop **including the MG false-negative scenario locked as current behavior** (Phase 1's acceptance test in reverse) |
| Capability Engine | `test_capability_engine` — KIND_ORDER planning, New-Component reporting, estimates |
| Plugin Registry | `test_registries` — 25 shipped kinds present, priority sort, default precheck |
| Adapter Layer | `test_registries` (msil_nexa registered, contract abstract, registry isolation), adapter tiers in `test_variant_discovery` |
| Runtime API Discovery | `test_runtime_api_discovery` — inventory, prober (incl. throwing getters), verb-noun method matcher (incl. the `loadAnimationModel` overmatch, locked) |
| Reporting | `test_reporting` (D8/D11 acceptance), `test_report_schema` (schema stability + count consistency) |
| Smart Wait | `test_smart_wait` — stable-count, react-settle, canvas-stable, page-ready, composed settle; never-raises guarantees |
| Learning Mode | `test_blueprint_cache` (signatures, expiry, corruption, schema drift) + `test_analyzer` cache hit/miss/invalidation round-trip |

Plus regression locks: `test_manufacturer_ratchet` freezes the audit's 16
known manufacturer-string violations in universal layers — any **new** one
fails CI, any cleanup must shrink the frozen list (a one-way ratchet toward
the audit's end-state grep rule).

## 3. What Was Changed and Why

**Reporting fixes (the only permitted production changes):**

| File | Change | Audit item |
|---|---|---|
| `reports/summary.py` (new) | Single source of truth for summary math: SKIP is its own bucket; pass-rate over decided (PASS+FAIL) results, `n/a` when nothing decided; synthetic rows in `once_per_run_steps`; `failed_total` preserves exit-code semantics | D8 + D11 |
| `runner/execution_engine.py` | `VariantResult` gains a `synthetic: bool = False` field (set only by `_run_once_step`, included in `to_dict`). Pure metadata — no control flow touched; added so reporters separate once-per-run steps without fragile name-sniffing | D11 |
| `reports/json_reporter.py` | `failed = total - passed` (counted SKIP as FAIL) → canonical summary; adds `skipped` + `once_per_run_steps` | D8, D11 |
| `reports/html_reporter.py` | Same math fix; new Skipped card; synthetic steps moved to an "Once-per-run Steps" table out of the variant totals | D8, D11 |
| `launcher.py` | Summary uses canonical math; "Variants" no longer counts the compare row; exit code still fails on any FAIL including synthetic steps (unchanged semantics, now explicit) | D11 |
| `gui/app.py` | RUN COMPLETE line now reports PASS/FAIL/**SKIP** and once-per-run steps; panel counters unchanged | D8, D11 |

**Safety-net infrastructure (no production behavior):**
- `tests/` — 16 test modules + `conftest.py` (FakeDriver / FakeElement / FakeLogger, shared fixtures), `pytest.ini`.
- `pipeline/github_actions.yml` — new `regression-tests` job on every push/PR; live automation gated behind it (nightly/manual only). **Also repaired a latent CI break:** the workflow still passed `--variants`, a flag `launcher.py` removed in v2 — argparse exited 2 on every scheduled run. Same fix in `pipeline/Jenkinsfile` (+ Regression Tests stage).
- `requirements.txt` — `pytest-cov` added, pytest pin relaxed to `>=`.

## 4. Before / After Metrics

| Metric | Before Phase 0 | After Phase 0 |
|---|---|---|
| Automated tests | 0 (`tests/` empty) | 126 passing, ~35 s |
| Regression pass rate | n/a — no safety net | **100 %** |
| Coverage | 0 % | 57 % overall; ~93 % on discovery/ |
| False FAILs in HTML/JSON reports | Every SKIP counted as FAIL (MG run: 3 "failed" of which 2 were skips) | 0 — SKIP is its own bucket in all four surfaces |
| Variant-count inflation | Compare row counted as a variant (MG: "2 variants") | 0 — synthetic steps separated (MG: "1 variant + 1 step") |
| Manufacturer-string violations in universal layers | 16 files (unguarded) | 16 files (frozen; ratchet test blocks growth) |
| CI | Nightly launcher run, broken by stale `--variants` flag | Test gate on every push + repaired nightly run |
| Discovery/variant/verification accuracy | — | Unchanged by design (Phase 0 forbids engine changes); baselines locked in tests for Phase 1 comparison |

## 5. MSIL/NEXA Backward Compatibility

- **Zero engine-path changes.** The diff touches no discovery, classification,
  variant-selection, plugin-dispatch, wait, or page-object logic. The only
  runner change is an additive constructor default (`synthetic=False`) and a
  keyword argument at one construction site — verified by 126 tests including
  locks on the exact v2 behaviors (pattern claiming, compare/dom_baseline
  injection, Nexa-contract no-ops in fallback pickers, KIND_ORDER planning).
- Result JSON is **additive only** (`synthetic` field, `skipped` +
  `once_per_run_steps` in summary); every pre-existing field kept its name,
  type, and location (`test_report_schema` now enforces this).
- CLI exit-code semantics unchanged: any FAIL (variant or once-per-run step)
  still exits 1.
- All modified modules compile clean, including the Tkinter GUI (AST +
  py_compile checked; GUI is import-safe but not instantiable headlessly).

## 6. Recommended Manual Gate (before approving Phase 1)

One live confirmation run on each baseline, comparing reports to the last
pre-Phase-0 run:
```
python launcher.py --url https://www.nexaexperience.com/configurator/grand-vitara
python launcher.py --url https://cars.mgmotor.co.in/visualizer/majestor
```
Expected deltas: identical PASS/FAIL results per module; MG summary now
reads 1 variant / 1 skipped-step instead of "2 variants, misreported
failures". Any other delta is a regression — report it before Phase 1.

## 7. Next (on approval)

**Phase 1 — Multi-Channel Verification Engine** per the audit: evidence
channels (WebGL frame counter/readPixels, network-resource deltas, DOM
mutation counts, runtime-state getter snapshots), adaptive verification
windows, discovery-side-effect restoration, verification confidence score,
and removal of the `DEFAULT_VARIANT` fabrication. Acceptance target: the MG
Majestor run selects and validates all 6 real variants; the
`test_api_picker_rejects_method_with_no_state_change` lock flips to its
Phase 1 form.
