# UCIP v3 — Phase 1 Completion Report: Multi-Channel Verification Engine

**Status:** Historical — phase completion record from the 2026-07-02/03 v3 architecture-audit track (distinct from the unrelated, later 2026-07-24/25 AI-Assisted/RCA/Historical-Intelligence/Reporting phase track -- see docs/HISTORICAL_INTELLIGENCE_ARCHITECTURE.md's own note on this naming collision). The code this describes is still live, not superseded. See `docs/PROJECT_STATUS_FINAL.md` for current status.
**Date:** 2026-07-02 · **Status:** ✅ Complete — awaiting approval to begin Phase 2

---

## 1. Regression Results

| Metric | Phase 0 baseline | After Phase 1 |
|---|---|---|
| Tests | 126 | **154** (+28) — all passing |
| Suite runtime | ~35 s | **~18 s** (fast-timing fixture replaced fixed sleeps) |
| Coverage (engine packages) | 57 % | **61 %** |
| — `discovery/verification.py` (new) | — | 95 % |
| — `discovery/variant_discovery.py` | 60 % | 97 % |
| — `discovery/api_variant_picker.py` | 83 % | 85 % |
| Manufacturer-ratchet violations | 16 files | **14 files** (execution_engine, parallel_runner cleaned) |
| `DEFAULT_VARIANT` in production code | 2 sites | **0** (exists only in tests, as the guarded-against string) |

## 2. What Was Built

### `discovery/verification.py` — the Multi-Channel Verification Engine (new, ~430 lines)

**Eight independent evidence channels**, all standards-based or runtime-discovered — none knows what React/Angular/Vue/Three.js/One3D are:

| Channel | Weight | Source | Kind |
|---|---|---|---|
| `api_state` | 1.0 | Inventory-verified read-only runtime-API getters | equality |
| `resources` | 0.8 | Performance API resource-entry count (network activity) | numeric-rate |
| `text` | 0.7 | Hash of visible body text (specs, prices, labels) | equality |
| `aria` | 0.6 | `aria-selected/pressed/checked/current` state hash | equality |
| `mutations` | 0.6 | MutationObserver activity counter | numeric-rate |
| `canvas` | 0.5 | toDataURL length + WebGL readPixels sample | equality |
| `dom_shape` | 0.4 | Node count + tag histogram | equality |
| `url` | 0.3 | Routing/hash changes | equality |

**Pipeline per verification:** idle-noise calibration (once per engine, reused across candidates) → before-snapshot → action → adaptive polling with early exit on confirmation (default cap 12 s, configurable via `verification.*` config keys; a 3D model swap gets the time it needs, a fast site confirms in milliseconds).

**Verdicts:** `CONFIRMED` (weighted evidence ≥ 0.6) / `REJECTED` (zero change with real observation power ≥ 0.6) / `INCONCLUSIVE` (the honest third state — insufficient evidence either way, never fabricated into a negative).

**Every result carries:** confidence score (capped sum of changed-evidence weights), per-channel evidence with weights and details, channels used / noisy / unavailable, human-readable reason, failure reason, duration — serialized into the Variant Map and therefore into JSON/HTML reports.

### Consumers rewired (public signatures unchanged)

- `discovery/api_variant_picker.py` — verification now multi-channel and inventory-aware (the runtime API verifies *itself* through its own getters). Adds **discovery hygiene**: the originally-active variant is read from a verified getter before probing and restored afterwards. Inconclusive outcomes log "Verification Inconclusive" verbatim. The winning picker carries `verification` evidence.
- `discovery/variant_discovery.py` — generic-tier `_behaviorally_confirmed` returns evidence (or None); the **navigation guard is preserved and outranks all evidence** (a click that changes URL is site navigation, period). Variant Map entries now include verification evidence for both the generic and runtime-API tiers.
- `runner/execution_engine.py` — variant-list policy extracted to pure, tested `_resolve_target_variants()`. When nothing is discovered, the run is one **honestly-named implicit whole-page pass** (page title, or "Implicit Whole-Page Validation"), annotated `{"source": "implicit_whole_page"}` in the Variant Map. `DEFAULT_VARIANT` is gone.
- `runner/parallel_runner.py` — pool-sizing placeholder is now `IMPLICIT_CHUNK`, explicitly filtered so it can never leak into a variant name or restrict a worker that did discover real variants.

## 3. Architectural Decisions

1. **Idle-noise calibration instead of trusting any channel.** A continuously-rendering WebGL loop, a ticking clock, analytics polling — all change state with no interaction. Two idle snapshots before the action classify each equality channel quiet/noisy (noisy ⇒ excluded) and give numeric channels an idle *rate* (burst threshold = rate × elapsed × 3 + 5). This is what makes "more channels" safe: sensitivity without false positives.
2. **Absolute weighted threshold, not a ratio.** CONFIRMED requires summed changed-weights ≥ 0.6. Any strong channel (API state, network burst, visible text, mutation burst) confirms alone; weak channels (canvas, DOM shape, URL) can only confirm in combination. A structural test locks this weight/threshold relationship so future tuning is deliberate.
3. **Three verdicts.** REJECTED requires observation power (≥ 0.6 of quiet available weight saw *nothing*). A page offering no usable evidence yields INCONCLUSIVE — reported in those words, per spec — because "we couldn't see" must never be reported as "nothing happened". That distinction is precisely the bug class that produced DEFAULT_VARIANT.
4. **Runtime API participation is triple-gated:** method must be in the enumerated inventory, getter-named (`get*/is*/has*/current*`) with no action verb, and zero-arity re-checked in the page (`function.length === 0`). No assumed methods, no guessed arguments; absent API ⇒ channel unavailable ⇒ automatic fallback to the other channels.
5. **The navigation guard stayed consumer-side.** "URL changed" means opposite things per tier (generic DOM tier: nav link — reject; a hash-routing configurator might legitimately update the URL). The engine reports the evidence; the tier applies the semantics.
6. **Backward compatibility by containment.** `discover()` signatures unchanged; picker interface unchanged; adapters and plugins untouched; `behavioral_probe.py` retained as-is (deprecated in place, still tested) so nothing external breaks. Verification metadata rides on existing structures (Variant Map, picker attribute) rather than new signatures.

## 4. Metrics

| Metric | Before (v2, single-channel) | After (Phase 1) |
|---|---|---|
| Variant verification accuracy — MG scenario (simulated end-to-end) | **0/6** (correct `changeVariant` rejected → DEFAULT_VARIANT) | **6/6** confirmed, confidence 1.0, evidence = api_state + resources |
| False negatives | Blind canvas vetoed real changes | Eliminated by design: a blind channel contributes nothing and vetoes nothing (locked by `test_mg_false_negative_prevented`, 2 variants of it) |
| False positives | Possible: canvas animation noise could "confirm" | Blocked: noisy channels calibrated out; weak channels can't confirm alone (2 dedicated locks) |
| Verification confidence | Not a concept — boolean | 0.0–1.0 + per-channel evidence in every result, Variant Map, and report |
| Evidence sources | 1 composite (canvas+title+price) | 8 independent, dynamically selected |
| Verification window | Fixed 6 s cap | Adaptive: early exit on confirmation, 12 s cap (configurable), calibration reused across candidates |
| Discovery side effects | Probing left the site on a probe variant; `loadAnimationModel(0)` fired and abandoned | Original variant restored via verified getter after probing |
| Inconclusive handling | Indistinguishable from rejection | Distinct verdict, logged as "Verification Inconclusive", placeholders never invented |
| Execution-time impact | — | Confirmed paths: typically *faster* (early exit vs fixed polling). Rejected paths: up to 12 s vs 6 s per candidate — the deliberate price of not fabricating results; tunable via `verification.max_wait`. Calibration ~0.6 s once per session tier. |
| Regression pass rate | 126/126 | **154/154** |

**Confidence distribution (by construction, test-asserted):** strong multi-channel confirmations saturate at 1.0; single-strong-channel confirmations land at that channel's weight (e.g. text-only = 0.7); sub-threshold evidence surfaces as INCONCLUSIVE with its partial confidence (e.g. canvas-only = 0.5) — visible in reports for exactly the cases a human should review.

## 5. Phase 1 Test Additions (+28)

- `tests/unit/test_verification_engine.py` (15) — positive confirmations, late-arriving changes, **the blind-canvas MG case**, idle-animation false-positive lock, mutation-trickle vs burst, weak-single-channel lock, no-observation-power honesty, action failure/raise, getter gating, missing-API fallback, result contract, weight/threshold invariant.
- `tests/unit/test_verification.py` (api-picker section rewritten, +2 net) — **permanent MG regression** (`test_mg_false_negative_prevented`, six real Majestor variant names), state restoration, no-change rejection, inconclusive reporting, no-candidates/no-inventory guards.
- `tests/integration/test_behavioral_confirmation.py` (5) — real generic-tier confirmation over the engine: evidence-backed confirm, **nav-guard outranks evidence**, inert-first-click/second-click-confirms, no-change rejection, inconclusive logging.
- `tests/unit/test_execution_units.py` (+6) — `_resolve_target_variants` policy incl. implicit naming and IMPLICIT_CHUNK filtering.
- Updated: variant-discovery integration tests (verification metadata in Variant Map), manufacturer ratchet (2 files cleaned).

## 6. Recommended Manual Gate (before approving Phase 2)

```
python launcher.py --url https://cars.mgmotor.co.in/visualizer/majestor
python launcher.py --url https://www.nexaexperience.com/configurator/grand-vitara
```
Expected on MG: the log shows calibration, `Verified runtime-API variant selector: ONE3D.changeVariant()` with confidence + evidence channels, **6 real variants run** (no implicit fallback), and the report's Variant Map carries per-variant verification evidence. Expected on Nexa: unchanged results (adapter tier untouched); the only difference is richer Variant Map metadata on non-adapter tiers.

## 7. Next (on approval)

**Phase 2 — Invert the picker contract**: minimal `VariantPicker` protocol + declared capabilities, bounded adapter sniff gates, Nexa reset choreography moved into the MSIL adapter, compare as an adapter-declared capability, generic launch readiness first. The locked classifier tests (`compare` injection) and the picker-contract locks in `test_generic_variant_page.py` are the designated conscious-change points.
