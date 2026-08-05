# UCIP v3 — Phase 5 Completion Report: Durable Selectors + Learning Mode Repair

**Status:** Historical — phase completion record from the 2026-07-02/03 v3 architecture-audit track (distinct from the unrelated, later 2026-07-24/25 AI-Assisted/RCA/Historical-Intelligence/Reporting phase track -- see docs/HISTORICAL_INTELLIGENCE_ARCHITECTURE.md's own note on this naming collision). **Not the same Phase 5 as `docs/HISTORICAL_INTELLIGENCE_ARCHITECTURE.md`** — this one covers Durable Selectors + Learning Mode Repair. The code this describes is still live, not superseded. See `docs/PROJECT_STATUS_FINAL.md` for current status.
**Date:** 2026-07-03 · **Status:** ✅ Complete — awaiting approval to begin Phase 6

---

## 1. Regression Results

| Metric | Phase 4 baseline | After Phase 5 |
|---|---|---|
| Tests | 228 | **248** (+20) — all passing |
| Suite runtime | ~25 s | ~30 s |
| Coverage (engine packages) | 66 % | **67 %** |
| — `discovery/selector_recipe.py` (new) | — | 90 % |
| — `discovery/analyzer.py` | 98 % | 99 % |
| — `discovery/blueprint_cache.py` | 95 % | 95 % |
| Audit defects resolved | — | **D6** (ephemeral tags) + **D7** (poisoned cache hits) |

## 2. The Problem (audit D6/D7)

The generic scanners tag their winning elements with `data-mcap-*` attributes so discovery and later selection agree on exactly the same elements. Those attributes were the **only** selector recorded — and they are ephemeral:

- **D6** — a framework re-render (React/Angular reconciliation) replaces the DOM nodes, silently wiping the tags. Variant selection later in a long run, generic-component validation, and the precondition gate would all find nothing and fail/skip falsely.
- **D7** — a Learning Mode cache hit skips `classify()`, so the scanners never run on the fresh page: cached components referenced tags that **never existed** in this session, making every cached `feature_cluster` validation a guaranteed false result.

## 3. What Was Built

### 3.1 Selector recipes (`discovery/selector_recipe.py`)
At tag time, both scanners now also record a **re-derivable recipe**: element tag name + exact class signature + normalized option texts (text-bearing clusters), or the radio-group name — with select elements handled too. All signals are structural/generic; a chrome-exclusion guard and placeholder-hygiene test keep recipes manufacturer-free. Recipes ride in `Component.selectors["recipe"]`, so they serialize into the Learning Mode cache automatically.

`re_resolve(js_exec, recipe)` re-finds the elements on the live page (structural match first, text corroboration when labels survive) and re-applies the tag — returning how many matched, 0 meaning "the page no longer contains this".

### 3.2 Self-healing in three consumers
Whenever a `data-mcap-*` selector comes up empty, the recipe re-tags before anyone concludes failure:
- `GenericVariantPage._find_tagged()` — selection after a mid-run re-render now heals and proceeds (locked by a test that wipes the tags between discovery and selection).
- `GenericComponentPlugin.run()` — re-tags before counting, so cached/re-rendered clusters validate instead of false-failing.
- `precondition_gate._find_entry_element()` — re-tags before declaring the component "no longer present".

### 3.3 Learning Mode repaired
A cache hit must now survive **three live validations** (signatures were only the first):
1. DOM + framework signatures match (as before);
2. every recipe-bearing component re-tags successfully on the live page — the D7 fix;
3. a spot check confirms up to 3 pattern components' primary selectors still find elements.

Any failure invalidates the entry with a logged reason and falls through to fresh discovery (which then overwrites the stale entry). The poisoned-cache scenario is a permanent regression test (`test_poisoned_cache_entry_falls_through_to_fresh_discovery`).

### 3.4 Full-artifact persistence + drift detection
A new `learning_persistence` pipeline phase (recorded like every lifecycle phase) saves cache entries with the complete discovery artifact set — framework fingerprint, runtime-API summary, region summary, variant names — via the backward-compatible `CacheEntry.artifacts` field (pre-Phase-5 entries load cleanly). **Reuse stays conservative:** components remain the only thing consumed from cache; artifacts are stored for transparency and compared against the live run — a cached-vs-live **variant drift** is logged as an engine-observability signal, never silently absorbed. (Per the spec's "reuse only after validation": variant selection requires per-session behavioral verification, so cached names are treated as expectations, not substitutes.)

## 4. Architectural Decisions

1. **Heal at the point of use, not with a background watcher.** Re-tagging happens lazily exactly where an empty tag selector would otherwise cause a false verdict — zero cost on healthy pages, no new lifecycle machinery.
2. **Text is corroborating, not required.** Recipes match structurally (tag + exact class) and use recorded texts to narrow when they still match — so re-rendered labels (price updates, localization) degrade gracefully instead of breaking the recipe.
3. **Cache validation is allowed to be strict.** A single failed recipe invalidates the whole entry: Learning Mode is an optimization, and a wrong cache is strictly worse than no cache. Fresh discovery is always the safe fallback.
4. **Persistence moved to its own phase.** Saving after variant discovery (not during semantic discovery) lets the entry carry variant names and keeps the phase timeline honest about when knowledge is written.

## 5. Phase 5 Test Additions (+20)

- `tests/unit/test_selector_recipe.py` (11) — re_resolve contract + never-raise + template hygiene; ensure_component_tagged heal/skip/no-op matrix; re_resolve_components failure reporting; spot-check pass/fail/nothing-checkable/limit.
- `tests/integration/test_learning_mode_repair.py` (7) — **poisoned-cache fall-through (the D7 regression)**, validated hit with re-tag count, spot-check invalidation, full-artifact persistence, variant-drift detection, learning-disabled persistence skip, plugin-layer healing end-to-end.
- Extended: cache artifacts round-trip + pre-Phase-5 entry back-compat (`test_blueprint_cache`), **re-render self-healing during selection** (`test_generic_variant_page`), phase-list lock updated for `learning_persistence`.

## 6. Recommended Manual Gate (before approving Phase 6)

```
# Learning Mode exercises require the flag on:
#   config.json → learning_mode.enabled = true
python launcher.py --url https://cars.mgmotor.co.in/visualizer/majestor   # run twice
python launcher.py --url https://www.nexaexperience.com/configurator/grand-vitara
```
Expected: first MG run logs `blueprint + artifacts persisted`; the second logs the cache hit **with** `N re-tagged from recipes` and identical validation results (before Phase 5, cached feature clusters produced false results here); the cache JSON under `cache/blueprints/` now contains `artifacts`. With learning mode off, results are identical to the Phase 4 gate.

## 7. Next (on approval)

**Phase 6 — Runtime & hygiene** (the audit's final phase): parallel scout-blueprint reuse (fixes D4's double discovery), SmartWait signals replacing engine-path `time.sleep`s, `Settings` injection at the composition root, logger naming cleanup, `config.json.modules` documentation fix, and Developer/Production mode output split.
