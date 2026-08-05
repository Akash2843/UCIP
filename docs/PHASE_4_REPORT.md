# UCIP v3 — Phase 4 Completion Report: Lifecycle Formalization + Capability Matrix

**Status:** Historical — phase completion record from the 2026-07-02/03 v3 architecture-audit track (distinct from the unrelated, later 2026-07-24/25 AI-Assisted/RCA/Historical-Intelligence/Reporting phase track -- see docs/HISTORICAL_INTELLIGENCE_ARCHITECTURE.md's own note on this naming collision). The code this describes is still live, not superseded. See `docs/PROJECT_STATUS_FINAL.md` for current status.
**Date:** 2026-07-03 · **Status:** ✅ Complete — awaiting approval to begin Phase 5

---

## 1. Regression Results

| Metric | Phase 3 baseline | After Phase 4 |
|---|---|---|
| Tests | 209 | **228** (+19) — all passing |
| Suite runtime | ~23 s | ~25 s |
| Coverage (engine packages) | 64 % | **66 %** |
| — `discovery/pipeline.py` (new) | — | 100 % |
| — `reports/self_evaluation.py` (new) | — | 100 % |
| — `discovery/analyzer.py` | 97 % | 98 % |
| — `discovery/capability_engine.py` | 94 % | 96 % |
| Behavior changes on existing runs | **None** (all thresholds default to pre-Phase-4 semantics; artifacts are additive) |

## 2. What Was Built

### 2.1 The lifecycle is now explicit and observable (`discovery/pipeline.py`)
`analyzer.analyze()` (signature unchanged) is restructured onto a `DiscoveryPipeline` of named phases — **stabilize → website_fingerprinting → region_segmentation → runtime_api_detection → semantic_discovery (incl. Learning Mode cache) → variant_discovery → component_enrichment** — each producing a timed `PhaseRecord` (status/duration/summary/error) that rides on the blueprint into reports and the Self-Evaluation. A failing phase is recorded and logged, and the pipeline continues with degraded artifacts (never-abort policy); the engine appends its own `capability_planning` record, completing the understand→plan timeline. Per the spec, no phase can be silently skipped — every run shows all phases with their outcome.

### 2.2 Discovery confidence is real (audit: `Component.confidence` was always 1.0)
| Evidence tier | Confidence | `verification_method` |
|---|---|---|
| Behaviorally verified (variant selection proven by the Phase 1 engine) | 1.0 | `behavioral_verification` |
| Always-on baseline | 1.0 | `always_on` |
| Pattern DOM-confirmed / API inventory / adapter-declared | 0.9 | `pattern_dom_match` / `api_inventory` / `adapter_declared` |
| Tooltip/ARIA toggle evidence, radio groups | 0.6 | `tooltip_evidence` / `structural_heuristic` |
| Structural class-name heuristics | 0.5 | `structural_heuristic` |
| Keyword clusters | 0.4–0.7 (graded by score) | `keyword_heuristic` |

`verification_method` is a new Component field (additive; old Learning Mode cache entries deserialize with a source-based fallback).

### 2.3 The Capability Matrix + Plugin Compatibility Matrix (`capability_engine`)
`build_plan()` now emits the spec's matrix: per capability — **verification method, confidence, required plugin, supported/unsupported with the exact reason** (`no validation plugin registered` / `confidence 0.50 below plugin 'x' minimum 0.80`), plus frequency. Plugins may declare `min_confidence`; a below-threshold component is *not scheduled* and appears in the matrix + recommendations (all shipped plugins default to 0.0, so nothing changes today — the mechanism exists for plugins that need trustworthy discoveries). The Plugin Compatibility Matrix lists every registered plugin with its kinds, priority, frequency, thresholds, declared requirements, and what it matched on this blueprint. Both ride into the JSON/HTML reports via `plan.to_dict()`.

### 2.4 Plugin capability requirements, gate-enforced
`CapabilityRequirement(kind, min_confidence)` on `ValidationPlugin.requires`; the precondition gate (new step 3 of 5) checks each requirement against the discovered blueprint before the plugin's own precheck — unmet requirement = silent SKIP with a precise reason, never a FAIL. `ComparePlugin` is the exemplar (`requires variants`), consistent with its existing ≥2-variants precheck, so no behavior changes. This completes the spec's "plugins execute only when capability verified" as a *declarative* contract.

### 2.5 The Self-Evaluation artifact (`reports/self_evaluation.py`)
Computed after every run from recorded data only (zero extra probing; can never fail a run) and attached to every JSON report (`self_evaluation`) plus a compact HTML section: discovery counts/sources/confidence profile, variant sources + implicit-run flag, execution PASS/FAIL/SKIP + inconclusive-check count, capability coverage (supported/unsupported/unmatched), the full phase timeline, and — per the spec — **false-positive candidates** (low-confidence discoveries whose validation FAILed → likely misclassification, an *engine* improvement signal) and **false-negative candidates** (inconclusive verifications). Recommendations always point at strengthening the engine, never at patching a site.

## 3. Architectural Decisions

1. **Pipeline is generic, phases live with their domain.** The runner knows nothing about what phases do; analyzer owns discovery phases, the engine appends planning. Adding a lifecycle phase is now adding a `(name, fn)` tuple — the Phase 4 groundwork the audit called for.
2. **Planning stays in `build_plan`, not the discovery pipeline.** The matrix needs picker-declared capabilities and the resolved variant count — facts that exist only at execution time. The pipeline records the understanding; the engine records the planning; both land in one timeline.
3. **Thresholds ship inert.** `min_confidence = 0.0` everywhere means Phase 4 adds *information* without changing a single scheduling decision — the dual-run gate should show byte-equivalent execution with richer reports. Raising thresholds is a future, per-plugin, test-locked decision.
4. **Self-evaluation is derivation, not measurement.** It reads what the run already recorded, so it is free, deterministic, and safe. False-positive/negative *candidates* are labeled as candidates — the artifact flags for review, it doesn't judge.

## 4. Metrics

| Metric | Before Phase 4 | After Phase 4 |
|---|---|---|
| Lifecycle observability | Log lines only | 8 timed PhaseRecords per run, in blueprint + reports + self-eval |
| Component confidence | Constant 1.0 (meaningless) | 6-tier evidence-based scale + per-component verification method |
| Capability Matrix (spec artifact) | Absent | Emitted every plan: method/confidence/plugin/supported/reason |
| Plugin Compatibility Matrix (spec artifact) | Absent | Emitted every plan for all registered plugins |
| Plugin capability gating | Imperative prechecks only | Declarative `requires` + gate enforcement (+ prechecks retained) |
| Self-Evaluation (spec artifact) | Absent | Every JSON report + HTML section: accuracy profile, FP/FN candidates, coverage, phase timings, recommendations |
| Scheduling decisions changed | — | **Zero** (thresholds inert by default) |
| Regression pass rate | 209/209 | **228/228** |

## 5. Phase 4 Test Additions (+19)

- `tests/unit/test_pipeline_and_matrix.py` (13) — pipeline ordering/timing, failure isolation + continuation, PhaseRecord serialization; classifier confidence-tier sweep; matrix supported/unmatched/threshold-exclusion/pre-Phase-4-cache fallback; plugin-compatibility contents; plan serialization; gate requirement matrix (missing kind / low confidence / satisfied / no-blueprint / no-requirements back-compat).
- `tests/unit/test_self_evaluation.py` (6) — section counts, false-positive candidate flagging (low-conf FAIL flagged, high-conf FAIL not), implicit-run and inconclusive recommendations, graceful degradation without blueprint/plan.
- Updated: analyzer integration tests (phase-record timeline, failed-phase recording, verified-variant confidence), JSON schema regression (locks `self_evaluation`).

## 6. Recommended Manual Gate (before approving Phase 5)

```
python launcher.py --url https://www.nexaexperience.com/configurator/grand-vitara
python launcher.py --url https://cars.mgmotor.co.in/visualizer/majestor
```
Expected: identical PASS/FAIL/SKIP outcomes versus the Phase 3 gate (thresholds are inert); reports now contain the `capability_matrix`, `plugin_compatibility`, `phases` timeline, and `self_evaluation` sections; the log ends with per-phase timing and `capability_planning` summary.

## 7. Next (on approval)

**Phase 5 — Durable selectors + Learning Mode repair** (audit D6/D7): generic scanners record re-derivable selector recipes alongside the ephemeral `data-mcap-*` tags; a `re_resolve()` helper re-tags after re-render or cache load, fixing the guaranteed false results on Learning Mode cache hits; cache grows to store the full blueprint artifacts behind the same signature gate.
