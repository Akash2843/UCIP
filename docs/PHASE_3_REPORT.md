# UCIP v3 — Phase 3 Completion Report: Runtime API Engine

**Status:** Historical — phase completion record from the 2026-07-02/03 v3 architecture-audit track (distinct from the unrelated, later 2026-07-24/25 AI-Assisted/RCA/Historical-Intelligence/Reporting phase track -- see docs/HISTORICAL_INTELLIGENCE_ARCHITECTURE.md's own note on this naming collision). The code this describes is still live, not superseded. See `docs/PROJECT_STATUS_FINAL.md` for current status.
**Date:** 2026-07-03 · **Status:** ✅ Complete — awaiting approval to begin Phase 4

---

## 1. Regression Results

| Metric | Phase 2 baseline | After Phase 3 |
|---|---|---|
| Tests | 188 | **209** (+21) — all passing |
| Suite runtime | ~23 s | ~23 s |
| Coverage (engine packages) | 62 % | **64 %** |
| — `discovery/runtime_api/detector.py` (new) | — | 94 % |
| — `discovery/runtime_api/test_generator.py` (new) | — | 90 % |
| — `discovery/one3d_inventory.py` / `one3d_prober.py` | 100 % / 85 % | 100 % / 91 % |
| Manufacturer-ratchet violations | 14 files | **12 files** (prober + inventory cleaned) |
| `discovery → validators` imports (audit W3) | 1 (prober → legacy validator) | **0** — layering violation severed |

## 2. What Was Built

### 2.1 Universal detection (`discovery/runtime_api/detector.py`) — audit L4 resolved
The legacy detector required one of three hardcoded aliases (`t`/`one3d`/`One3D`) **and** a `toggleDoors` function — an API without doors, or under any other name, was invisible. The new detector is a pure heuristic: it enumerates the page's own window globals (capped, skip-listed, cross-origin-guarded), walks each candidate's method surface (own + prototype chain), and scores method names against a generic vehicle-configurator **verb–noun vocabulary** (`toggle|change|set|…` × `door|light|variant|camera|env|…`). Verb+noun *pairing* plus a minimum score of 3 keeps standard browser globals at ~0 — an object exposing `changeVariant`/`toggleLights`/`getColorList` qualifies **whatever it is called and whoever built it**. Candidates come back ranked; the winner is mirrored onto the legacy literal as a documented transitional shim (never overwriting an existing one). A source-scan test enforces that the detector payload contains zero vendor tokens.

### 2.2 Inventory-gated probing (`one3d_prober.py` rework) — audit L6 + W3 resolved
The prober no longer imports the legacy validator (discovery no longer depends on validators — one of the audit's three layering inversions is gone) and no longer calls `getVariantList`/`getColorList`/`getCameraList` on faith. Every seed getter is **inventory-gated**: the exact conventional name if the inventory proves it exists, else the first method matching a generic pattern (`get.*variant.*(list|s)` etc.), else **no call at all** — locked by `test_probe_never_calls_getters_missing_from_inventory`. Enumeration itself (`one3d_inventory.enumerate_api`) is generalized over any global name; module names are retained for import compatibility with `RuntimeApiInventory` as the vendor-neutral alias.

### 2.3 Inventory-driven test generation (`runtime_api/test_generator.py` + `RuntimeApiPlugin`) — audit L5/W7 resolved
The fixed MSIL checklist is replaced by checks **generated from the enumerated inventory**:
- **Toggles** — every `toggle<X>` method gets a check, paired with its `is<X>…` state getter when one exists. Outcome = state-getter flip **and/or** multi-channel VerificationEngine confirmation (Phase 1 reused); the toggle is called again afterwards to restore state. No effect = FAIL; no evidence either way = SKIP (inconclusive), never a fabricated verdict.
- **Getters** — every zero-argument, read-only-named method is called once (arity re-checked in the page; action-verb names never called blindly).
- **Environment** — an env-change method is exercised **only with discovered argument values**: from an env-list getter on the API itself, or from the page's own DOM-verified environment component (values ride in on the blueprint — this is how Nexa keeps its day/night/studio coverage without the generator ever containing those words). No discoverable vocabulary → SKIP with the reason. A source-scan test forbids `'day'/'night'/'studio'` and any fixed method name in the generator.

The classifier now emits the vendor-neutral `runtime_api` kind (with the detected global as evidence); `RuntimeApiPlugin` handles it with a real capability `precheck`. The legacy `One3DAPIValidator`/`One3DApiPlugin` remain registered under the legacy `one3d_api` kind — for pre-Phase-3 Learning Mode caches and as the adapter-ownable optimized checklist per the audit.

### 2.4 `RuntimeApiInfo` model — audit L16 resolved
`One3DInfo` → `RuntimeApiInfo` with new fields (`global_name`, `detection`, `score`); `One3DInfo` survives as a deprecated alias so every constructor and import keeps working. `WebsiteBlueprint.runtime_api` is the preferred accessor (property shim over the deprecated `one3d` field); reports carry both keys with identical payloads (additive schema). The `api_variant_picker` and `VerificationEngine` now address the **detected** global name end-to-end — the ONE3D literal survives only as the transitional default and the legacy-shim target.

## 3. Behavior Changes on Real Sites (expected at the manual gate)

| Site | Before | After |
|---|---|---|
| MG Majestor | API found (happens to be ONE3D-named); legacy checklist ran 24 fixed checks, 6 SKIPs from absent methods | Detector finds it by vocabulary (no alias list); generated checks cover exactly the real surface; env checks use discovered values or SKIP honestly |
| Nexa Grand Vitara | Legacy checklist (incl. assumed env vocabulary) | Generated checks ≈ same coverage: toggles verified with state-getter pairing, env values discovered from the page's own environment component |
| A future configurator with `window.Visualizer3D` and no doors | **Invisible** (failed both alias list and toggleDoors requirement) | Detected, inventoried, validated — zero code changes |

Note: any API-level check that used to "pass" merely because a call didn't throw is now verified behaviorally; checks whose effects are genuinely unobservable report SKIP (inconclusive) instead of a hollow PASS. That is a deliberate honesty improvement, not a regression — no false FAILs are introduced.

## 4. Architectural Decisions

1. **Detection by vocabulary, not identity.** Verb+noun pairing with a score threshold is the same principle as the variant-method matcher and the feature vocabulary — the engine recognizes *shape of behavior*, never names. The pairing requirement is what keeps `document`/`navigator`/analytics SDKs from false-positives.
2. **The legacy alias is a shim, not a design.** Mirroring the winner onto the old literal keeps every pre-Phase-3 consumer working today; new code paths all address `RuntimeApiInfo.global_name`. The shim is one function, marked transitional, deletable once the legacy validator moves under the MSIL adapter.
3. **Generation and execution are split.** `build_plan(inventory)` is a pure function (fully unit-tested without a browser); `execute()` owns the live calls and reuses the Phase 1 VerificationEngine rather than growing its own verification logic.
4. **Page-discovered values may feed API checks.** The environment component's DOM-verified values are *discovered facts on the blueprint*, so the generator using them is discovery-driven, not assumption-driven — the mechanism that will generalize in Phase 4's Capability Matrix.
5. **Module names kept, semantics generalized.** `one3d_prober`/`one3d_inventory` keep their import paths (many consumers, zero churn) while their internals and docstrings went vendor-agnostic — the ratchet confirms both files are now manufacturer-string-free.

## 5. Phase 3 Test Additions (+21)

- `tests/unit/test_runtime_api_discovery.py` (rewritten, 13) — detector parsing/never-raise/**vendor-free-payload guard**/legacy-alias rules; generalized inventory; prober: any-global detection, **inventory-gated getter lock**, generic-pattern getter fallback, throw tolerance, **no-validators-import layering guard**; method-matcher contract retained.
- `tests/unit/test_runtime_api_generator.py` (15) — plan pairing (toggle↔state getter), read-only getter selection, env source rules, **vendor/vocabulary-free source guard**, execute: toggle verified+restored, getter PASS/FAIL/SKIP, env via API values / page values / **skip-never-assume**, no-inventory skip, detected-global addressing; `RuntimeApiPlugin` precheck matrix + page-env-value plumbing.
- Updated: analyzer router (detector contract, shim assertion), classifier `runtime_api` kind test, api-picker fakes to the marked call script, ratchet (2 files cleaned).

## 6. Recommended Manual Gate (before approving Phase 4)

```
python launcher.py --url https://cars.mgmotor.co.in/visualizer/majestor
python launcher.py --url https://www.nexaexperience.com/configurator/grand-vitara
```
Expected: log shows `Runtime API detected: window.ONE3D (vocabulary score=N)` on both (found heuristically, not by alias); the RUNTIME_API module runs generated checks with per-check verification evidence; env checks on Nexa use page-discovered values; no new FAILs versus the Phase 2 gate — only PASS→SKIP shifts where a check's effect is genuinely unobservable, each with an explicit reason.

## 7. Next (on approval)

**Phase 4 — Lifecycle formalization + Capability Matrix**: explicit phase pipeline with typed artifacts, real confidence scores on components, the Capability Matrix (capability → verification method → confidence → plugin → supported/unsupported) and Plugin Compatibility Matrix, plugin capability-requirement declarations, and the post-run Self-Evaluation report.
