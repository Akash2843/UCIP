# UCIP v3 — Enterprise Architecture Audit

**Status:** Historical — the v3 enterprise architecture audit (2026-07-02) that drove the completed Phase 0-6 audit track (the 2026-07-02/03 v3 architecture-audit track (distinct from the unrelated, later 2026-07-24/25 AI-Assisted/RCA/Historical-Intelligence/Reporting phase track -- see docs/HISTORICAL_INTELLIGENCE_ARCHITECTURE.md's own note on this naming collision)). Audit is complete; see `docs/PROJECT_STATUS_FINAL.md` for current status.

**Date:** 2026-07-02
**Scope:** Full codebase (~85 Python modules, 12 packages)
**Evidence base:** Source read in full + live execution log `logs/run_20260702_183945.log`
(MG Majestor visualizer, `https://cars.mgmotor.co.in/visualizer/majestor`) — a genuinely
non-MSIL configurator, which is exactly where the remaining legacy assumptions surface.

> **Verdict in one paragraph:** The v2 refactor built real universal *mechanisms*
> (adapter registry, plugin registry, precondition gate, generic scanners, behavioral
> probes, API inventory) — but the universal *contract* is still the MSIL/NEXA workflow
> in disguise. The engine's picker interface IS `pages/variant_page.py`'s method list;
> launch readiness, per-variant reset, compare orchestration, the ONE3D validator's
> checklist, and the execution order are all Nexa-derived; and the verification layer
> that should replace those assumptions produces false negatives (proven: the MG site's
> `changeVariant` method was found and rejected, forcing a `DEFAULT_VARIANT` run despite
> the platform *knowing* 6 variants exist). v3 is not "add more fallbacks" — it is
> "invert the contract": adapters and verified evidence define behavior; the engine
> defines only the lifecycle.

---

## 1. Architecture Report

### 1.1 What the system actually does today (observed flow)

```
launcher.py / gui.app
   └─ TestRunner (1 browser)  or  ParallelRunner (N browsers + 1 discovery browser)
        └─ ExecutionEngine.run(url)                     runner/execution_engine.py
             1. LaunchPage.open(url)                    ← waits 20s for Nexa button first
             2. analyzer.analyze()                      discovery/analyzer.py
                  ├─ SmartWait.for_full_stable_state()
                  ├─ framework_detector.detect()        (record-only)
                  ├─ region_segmenter.segment()         (tags chrome in live DOM)
                  ├─ one3d_prober.probe()               (+ one3d_inventory enumeration)
                  ├─ blueprint_cache (opt-in Learning Mode)
                  ├─ component_classifier.classify()    pattern-first → dom_scanner →
                  │                                     generic_feature_scanner
                  └─ discover_variants() callback → variant_discovery.discover()
                       ├─ every ConfiguratorAdapter     (only MSILNexaAdapter exists)
                       ├─ GenericVariantPage + behavioral confirmation
                       └─ ApiVariantPicker (ONE3D) + behavioral verification
             3. capability_engine.build_plan()          match components ↔ plugins
             4. per-variant loop: precondition_gate → plugin.run() per PlanStep
             5. one-time compare step
        └─ HTMLReporter / JSONReporter
```

### 1.2 Structural strengths (keep these)

| Mechanism | Where | Why it's right |
|---|---|---|
| Self-registering plugin registry keyed by `kind` | `plugins/registry.py` | Engine never imports validators; OCP-compliant extension point |
| Self-registering adapter registry | `adapters/registry.py` | Same pattern, correct direction |
| Precondition gate (exists → interactive → plugin-precheck → stable) | `runner/precondition_gate.py` | SKIP-not-FAIL semantics, cheapest-first short-circuit |
| API inventory before API calls | `discovery/one3d_inventory.py` | Prototype-walk enumeration; the right primitive for runtime-API discovery |
| Behavioral confirmation of heuristic candidates | `discovery/behavioral_probe.py`, `variant_discovery._behaviorally_confirmed` | "Looks like a picker" ≠ "is a picker" — correct philosophy |
| Signature-validated blueprint cache | `discovery/blueprint_cache.py` | Opt-in, 3-signature invalidation — sound Learning-Mode skeleton |
| Composed settle waits | `utils/waits.py` | DOM-count + canvas-frame stability instead of naked sleeps (where used) |
| "New Component Detected" instead of drop/force | `discovery/capability_engine.py` | Honest reporting of coverage gaps |

### 1.3 Structural weaknesses (systemic, not bugs)

**W1 — The universal picker contract is the Nexa page object.**
`adapters/base.py` requires every picker to implement `open_panel`,
`open_change_variant_dialog`, `reset_filters`, `click_customise`, `click_explore`,
`add_to_compare` — that is `VariantPage`'s method list, i.e. the MSIL workflow reified
as the platform contract. `GenericVariantPage` and `ApiVariantPicker` must *fake success*
(`open_panel() → True` for a panel that doesn't exist) to satisfy it. The engine's
per-variant reset (`ExecutionEngine._reset_for_next`) drives that same Nexa dialog
choreography from inside the universal engine.

**W2 — Verification is weaker than the assumptions it replaced.**
The behavioral state signature (`behavioral_probe._SIGNATURE_JS`) is
`canvas.toDataURL()` length + `document.title` + first price-regex match. On a WebGL
canvas without `preserveDrawingBuffer` (the default for Three.js/One3D), `toDataURL()`
returns a constant/blank image — the signature *cannot* change. `wait_for_change` caps
at 6 s while a full 3D variant-model swap routinely takes longer. Result (proven in the
log): the MG API's `changeVariant` — the literally-correct method — was called, worked,
and was **rejected as unverified**, so the run degraded to `DEFAULT_VARIANT`.
The verification layer is now the bottleneck of universality.

**W3 — Layering inversions: the universal engine imports the legacy layer.**
- `discovery/variant_discovery.py` → `pages.variant_page.VariantPage` (used as default `vp`)
- `discovery/one3d_prober.py` → `validators.one3d_api_validator.detect_one3d_alias`
- `runner/execution_engine.py` → `pages.LaunchPage`, `pages.VariantPage`
- `plugins/validators/*` → `pages/*` (acceptable for adapters-as-plugins, but these are
  registered as the *universal* handlers for `colors`, `doors`, `interior`, …)

Discovery (universal) must never depend on pages (legacy/adapter). Today it does, in
three places.

**W4 — Discovery recall on a non-Nexa site is near zero.**
Log evidence: on MG Majestor the entire rich UI collapsed to **4 components**
(`dom_baseline`, `one3d_api`, `compare`, one `feature_cluster:colors`). The pattern
library confirmed nothing (expected), and the generic layers found one keyword cluster.
The generic scanners are selector-vocabulary scanners (`[class*='card']`,
`[class*='tab']`, English keywords) — semantic discovery by CSS-name proxy, not by
behavior. The lifecycle's "Semantic Discovery / Region Segmentation / Blueprint" phases
exist but are shallow (region segmentation = chrome tagging only; blueprint = flat list).

**W5 — Fixed cost of legacy fast paths is paid by every non-legacy site, twice.**
Same log: launch waited **~27 s** for `button.variant__expand-icon` before falling back;
`MSILNexaAdapter.discover_variants → VariantPage.open_panel → wait_for(_EXPAND_BTN)`
burned **30 s** (default timeout) before declaring no-match; the API-picker verification
added ~26 s of doomed polling. ParallelRunner then **re-ran the whole thing per worker**
(85 s discovery browser + 83 s worker rediscovery). Total: ~3 min 20 s wall-clock for
23 s of actual validation — **~88 % overhead**, all of it Nexa-assumption fallout.

**W6 — Hardcoded execution flow.**
`compare` and `dom_baseline` Components are appended unconditionally by
`component_classifier.classify()` (compare is *not* discovered — its "discovery" is a
constant). `KIND_ORDER` in `pattern_library.py` fixes execution order globally.
`capability_engine._estimate` hardcodes per-kind cost constants. The compare step is
special-cased in `ExecutionEngine.run()` rather than being a plan-scheduling property
(`once_per_run` vs `per_variant`).

**W7 — Plugin execution is only partially capability-gated.**
The precondition gate checks existence/interactivity/precheck — good — but no plugin
declares *capability requirements*, and there is no Capability Matrix artifact
(capability → verification method → confidence → plugin → supported/unsupported). The
`one3d_api` plugin still runs a **fixed, MSIL-derived checklist** (doors, lights,
sunroof, ORVM, wheel, color, variant, camera, `ChangeEnv('day'/'night'/'studio')`,
`getDevice`, `captureScreenshot`) — inventory-gated per call, but the list itself and
the environment argument vocabulary are assumptions, not discoveries.

**W8 — No self-evaluation, no tests.**
`tests/` is empty. No discovery-accuracy metrics, no false-positive/negative accounting,
no post-run self-evaluation report — the spec's Learning/Self-Evaluation phases have no
implementation hooks at all yet (Learning Mode caches components only).

---

## 2. Dependency Graph

Arrows point at dependencies. **Bold** edges are layering violations.

```
main.py ──► gui.app ──► runner.{test_runner, parallel_runner} ──► runner.execution_engine
launcher.py ──► runner.* , reports.*

runner.execution_engine
   ├─► discovery.{analyzer, variant_discovery, capability_engine}
   ├─► plugins.registry , runner.precondition_gate
   ├─► **pages.{LaunchPage, VariantPage}**            ← violation (engine → legacy)
   └─► config.settings , utils.logger

discovery.analyzer
   ├─► discovery.{framework_detector, region_segmenter, one3d_prober,
   │              component_classifier, blueprint, blueprint_cache}
   └─► utils.waits , config.settings

discovery.variant_discovery
   ├─► adapters.registry  (correct: via registry, not concrete)
   ├─► discovery.{generic_variant_page, api_variant_picker, behavioral_probe, one3d_prober}
   └─► **pages.variant_page**                         ← violation (fallback vp)

discovery.one3d_prober ──► **validators.one3d_api_validator** ← violation (detection logic
                                                        lives in the legacy validator)
discovery.component_classifier ──► discovery.{dom_scanner, generic_feature_scanner,
                                              pattern_library, feature_vocabulary, blueprint}
discovery.{generic_variant_scanner, generic_feature_scanner} ──► discovery.region_segmenter

adapters.msil_nexa_adapter ──► pages.variant_page      (correct: adapters MAY own pages)

plugins.validators.{colors,toggles,interior,accessories,environment,views,compare,variants}
   ──► pages.*                                          (see W3 — these are "universal"
                                                         handlers wrapping Nexa pages)
plugins.validators.{dom_baseline, generic_component} ──► validators.dom_validator (clean)
plugins.validators.one3d_api ──► validators.one3d_api_validator

pages.* ──► pages.base_page ──► utils.{waits, logger, screenshot}, config.settings
reports.{html,json}_reporter ──► discovery.blueprint, runner.execution_engine (types only)
everything ──► config.settings (mutable global singleton)
```

Cycle risk: `discovery ⇄ pages ⇄ plugins` is not a Python import cycle today (deferred
imports hide it), but it is a conceptual cycle: the universal layer and the legacy layer
each call into the other.

---

## 3. Module Classification

| Module | Class | Why |
|---|---|---|
| `runner/execution_engine.py` | **Execution** (with Legacy residue) | Orchestrates plan execution; but hardcodes DEFAULT_VARIANT, Nexa reset flow, compare special-case |
| `runner/test_runner.py`, `runner/parallel_runner.py` | Execution | Session lifecycle wrappers; parallel_runner carries DEFAULT_VARIANT residue |
| `runner/precondition_gate.py` | **Verification** | Verify-before-execute gate; correctly universal |
| `runner/browser_manager.py` | Infrastructure | WebDriver factory |
| `discovery/analyzer.py` | **Discovery** (orchestrator) | Composes fingerprint→segment→probe→classify→variants |
| `discovery/framework_detector.py` | Discovery / Fingerprinting | Read-only architecture probe; universal |
| `discovery/region_segmenter.py` | Discovery / Segmentation | Chrome tagging; universal |
| `discovery/dom_scanner.py` | Discovery | Generic structural crawl; universal |
| `discovery/component_classifier.py` | Discovery (pattern-first — Legacy-leaning) | Verifies Nexa patterns first; unconditionally injects `compare` |
| `discovery/pattern_library.py` | **Legacy** (declared data, quarantined) | Verbatim Nexa selectors + KIND_ORDER; belongs inside the MSIL adapter |
| `discovery/feature_vocabulary.py` | Universal | Generic English concept vocabulary |
| `discovery/generic_variant_scanner.py`, `generic_feature_scanner.py` | Discovery | Heuristic clustering + scoring; universal but selector-proxy semantics |
| `discovery/generic_variant_page.py` | Adapter (generic) | Fallback picker; forced to fake the Nexa contract (LSP issue) |
| `discovery/variant_discovery.py` | Discovery (merger) | Correct 3-tier strategy; **imports pages.VariantPage** (violation) |
| `discovery/behavioral_probe.py` | **Verification** | State-signature diffing; core primitive, currently too weak (W2) |
| `discovery/api_variant_picker.py` | Discovery + Adapter (runtime-API) | Verb-noun method search + verification; right idea, wrong verification signal |
| `discovery/one3d_prober.py`, `one3d_inventory.py` | Discovery / Runtime-API | Inventory is universal; prober hardcodes `getVariantList/getColorList/getCameraList` calls and depends on the legacy validator for detection |
| `discovery/blueprint.py` | Universal (data model) | Clean dataclasses; `One3DInfo` embeds a vendor concept in the core model |
| `discovery/blueprint_cache.py` | Infrastructure (Learning) | Signature-validated cache; has a stale-tag defect (D7) |
| `discovery/capability_engine.py` | **Capability/Planning** | Blueprint→plan matching; estimates hardcoded; no confidence/verification fields |
| `adapters/base.py`, `registry.py` | Adapter SDK | Right pattern; contract too fat (W1) |
| `adapters/msil_nexa_adapter.py` | Adapter | Correct home for Nexa logic; today only wraps variant discovery — the rest of the Nexa knowledge still lives outside it |
| `plugins/base.py`, `registry.py` | Plugin SDK | Clean; lacks capability-requirement declaration |
| `plugins/validators/dom_baseline.py`, `generic_component.py` | Plugin (universal) | DOM-validator based; no page dependency |
| `plugins/validators/{colors,toggles,interior,accessories,environment,views,variants,compare}.py` | Plugin (**Legacy-backed**) | Thin wrappers over Nexa page objects registered as the universal handler for generic kinds |
| `plugins/validators/one3d_api.py` | Plugin (Legacy-backed) | Delegates to fixed-checklist validator |
| `pages/*.py` (13 page objects + mixin + locators) | **Legacy** (future: MSIL adapter internals) | All selector constants + Nexa flows; battle-tested logic worth keeping *inside the adapter* |
| `validators/base_validator.py`, `dom_validator.py`, `element_validator.py`, `js_validator.py` | Utility (assertion toolkit) | Universal check primitives |
| `validators/one3d_api_validator.py` | **Legacy** (Runtime-API validator v0) | Fixed MSIL method checklist + alias detection requiring `toggleDoors` |
| `utils/waits.py` | **Smart Wait Engine** | Universal; missing network-idle and event-driven signals |
| `utils/logger.py` | Infrastructure | Solid; default name `"GrandVitara"` is vehicle residue |
| `utils/retry.py`, `utils/screenshot.py` | Utility | Generic |
| `config/settings.py`, `config/config.json` | Configuration | Singleton; `modules` map still enumerates MSIL kinds |
| `reports/html_reporter.py`, `json_reporter.py` | Reporting | Blueprint+plan aware; HTML pass/fail math counts SKIP as FAIL (D8) |
| `gui/*` | UI | URL-in, progress-out; appropriately thin |
| `pipeline/*` | Infrastructure (CI) | Runs launcher.py |
| `tests/` | — | **Empty** |

---

## 4. Legacy Assumption Report

Each item: the assumption, where it lives, and the observed cost on the MG run.

| # | Assumption | Location(s) | Observed impact (log 2026-07-02 18:39) |
|---|---|---|---|
| L1 | `button.variant__expand-icon` = "configurator ready" | `pages/launch_page.py:15,50` (20 s timeout), `pattern_library.LAUNCH_PATTERN` | ~27 s dead wait at launch, **per browser session** (×2 in parallel mode) |
| L2 | Nexa panel flow tried first with unbounded cost | `MSILNexaAdapter` → `VariantPage.open_panel` → `wait_for(_EXPAND_BTN)` (default 30 s timeout) | 30 s dead wait per session before "no adapter matched" |
| L3 | `DEFAULT_VARIANT` placeholder | `runner/execution_engine.py:211`, `runner/parallel_runner.py:89` | Run executed under a fabricated variant name while `VARIANT_LIST` (6 real variants) simultaneously PASSED in the same run — spec explicitly forbids this |
| L4 | ONE3D detection requires `.toggleDoors` to be a function | `validators/one3d_api_validator.py:detect_one3d_alias` | An aliased API without doors would be invisible; detection vocabulary is MSIL's |
| L5 | Fixed ONE3D validation checklist incl. `ChangeEnv('day'/'night'/'studio')`, `getDevice`, `captureScreenshot` | `validators/one3d_api_validator.py` (whole class), aliases `["t","one3d","One3D"]` | Passed on MG only because MG uses the same One3D vendor; any other 3D runtime gets zero API validation and this one gets an assumed env vocabulary |
| L6 | One3D getters called by fixed name during probe (not inventory-gated) | `discovery/one3d_prober.py:37-60` | Silent try/except hides absence; inventory exists but isn't consulted |
| L7 | `compare` capability exists on every site | `discovery/component_classifier.py:254` (unconditional append), special-cased in `ExecutionEngine.run()` | Phantom plan step + a guaranteed SKIP/FAIL pathway on every non-Nexa site |
| L8 | Per-variant reset = Nexa dialog choreography (`click_explore → open_panel → open_change_variant_dialog → reset_filters`), 8 s fixed refresh sleep | `runner/execution_engine.py:_reset_for_next` | Engine hardcodes a manufacturer workflow; fallback pickers must stub it |
| L9 | Picker contract = VariantPage method list (incl. `click_customise`, `add_to_compare`) | `adapters/base.py` docstring contract, both fallback pickers | Every future adapter must implement Nexa concepts as no-ops (LSP violation by design) |
| L10 | English tooltip pairs ("Open Door"/"Close Door"…), `tooltip-target` attribute, `active` class = toggle state | `pattern_library.TOGGLE_PATTERNS`, `pages/_toggle_mixin.py`, `dom_scanner` toggle detection | Toggle validation is impossible on any site not using this exact convention/language |
| L11 | `Customise` / `Explore` / `Change Variant` / `Confirm Variant` / `Add to Compare` English UI text | `pattern_library.VARIANT_PATTERN`, `pages/variant_page.py` | Accessories discovery keys off the literal text "Customise" (`component_classifier._classify_accessories`) |
| L12 | `carColor` radio name claimed for colors | `component_classifier.classify():234` | Manufacturer-specific input name in universal code |
| L13 | Fixed execution order `KIND_ORDER` + hardcoded per-kind time estimates | `pattern_library.py:190`, `capability_engine._estimate` | Execution order is configuration, not discovery |
| L14 | Logger default name `"GrandVitara"` | `utils/logger.py:114,122` | Cosmetic, but a vehicle name in the infrastructure layer |
| L15 | `config.json.modules` enumerates MSIL module kinds | `config/config.json` | Config vocabulary mirrors legacy modules |
| L16 | ONE3D as a first-class field of the universal blueprint | `discovery/blueprint.py:One3DInfo`, `WebsiteBlueprint.one3d` | Core data model names a vendor; should be generic `runtime_apis: List[RuntimeApiInfo]` |

**Root-cause finding (most important):** L3 (`DEFAULT_VARIANT`) is not a missing-feature
bug — it is a **verification false-negative** bug. The engine *found* the variants (API
reported 6) and *found* the right method (`changeVariant`), then rejected it because the
behavioral signature (canvas `toDataURL` on a non-preserved WebGL buffer, 6 s window)
is blind on exactly the class of sites the platform targets. Deleting the
`DEFAULT_VARIANT` string is trivial; making verification strong enough that the fallback
is never reached is the actual v3 work.

---

## 5. Technical Debt Report

| # | Debt item | Severity | Detail |
|---|---|---|---|
| D1 | **Zero automated tests** (`tests/` empty) | Critical | Every refactor so far was verified only by live runs; no regression safety net for the pure-logic modules (scanner scoring, cache signatures, plan building, result normalisation) that are trivially unit-testable |
| D2 | Verification signal too weak (W2) | Critical | `toDataURL` blind on WebGL; 6 s cap; no network-activity, no runtime-state getters (`getCurrentVariant` was available and unused for verification), no WebGL `readPixels`, no MutationObserver counts |
| D3 | Discovery side effects are not cleaned up | High | `api_variant_picker._verify_method` calls candidate methods with fabricated args (`loadAnimationModel(0)`!) and never restores state; `_behaviorally_confirmed` clicks variants and leaves the site on variant #2. "Understand first" currently mutates what it observes |
| D4 | Double discovery in parallel mode | High | ParallelRunner's scout browser does full launch+variant discovery (85 s), then every worker repeats it (83 s each). The scout's blueprint/variant map is thrown away except for the name list |
| D5 | Fallback-timeout stacking | High | 20 s (launch pattern) + 30 s (adapter) + ~26 s (API verify) ≈ 76 s of serial dead time per session on any non-Nexa site — and it scales linearly with each future adapter added, because adapters are tried sequentially with full page-object timeouts instead of a cheap bounded sniff |
| D6 | `data-mcap-*` tagging is ephemeral | High | Scanner-assigned attributes (`data-mcap-variant-card`, `data-mcap-feature-*`) are the *only* selector recorded for generic components — but a framework re-render (React/Angular reconciliation) or navigation wipes them. Selection later in a long run, and any precondition re-check, can silently fail. |
| D7 | Learning-Mode cache restores components whose selectors reference tags that no longer exist | High | A cache HIT skips `classify()`, so `[data-mcap-feature-*]` selectors in cached components match nothing on the fresh DOM → guaranteed false SKIP/FAIL for feature_clusters on every cache hit |
| D8 | HTML report counts SKIP as FAIL | Medium | `html_reporter._build_html`: `failed = total - passed` — contradicts the SKIP-is-not-failure policy the rest of the platform carefully enforces (launcher.py counts correctly) |
| D9 | 91 raw `time.sleep()` call sites | Medium | SmartWait exists but fixed sleeps dominate pages/, generic pickers (1.5 s per click), engine reset (8 s). Violates the Smart Wait mandate and inflates runtime |
| D10 | `Settings` mutable global singleton | Medium | CLI overrides mutate shared state (`cfg.set("parallel_browsers", …)`); any test isolation or concurrent multi-config run is impossible; class-level `_config` shared across "instances" |
| D11 | Plan summary math (`1/2 PASS 0/2 FAIL`) counts synthetic VARIANT_COMPARE rows in totals | Low | Confusing operator output; synthetic once-per-run rows should be reported as their own category |
| D12 | `precondition_gate._CSS_KEYS` order can validate the wrong element | Low | For pattern dicts, `matched`/`css` may point at an entry control while the plugin acts on children; "indeterminate" fall-through is fine, but key priority is convention-coupled |
| D13 | Duplicate variant names collapse | Low | `discover_variants` dedupes by innerText; two trims with identical visible text (common: same trim, 2 fuel types rendered alike) lose one silently |
| D14 | `GenericVariantPage.select_and_confirm` exact-innerText match | Low | Whitespace/re-render drift between discovery-read text and selection-read text breaks selection; needs normalized matching |

---

## 6. SOLID Review

**Single Responsibility — mixed.**
- `ExecutionEngine.run()` owns launch, discovery orchestration, variant-list policy
  (incl. DEFAULT_VARIANT), debug limiting, planning, progress, the variant loop, reset
  choreography, and compare special-casing — at least five reasons to change.
- `component_classifier.classify()` mixes pattern verification, generic scanning,
  feature scanning, ONE3D injection, and the unconditional compare/dom_baseline
  injections — discovery policy and discovery mechanics in one function.
- Counter-examples done right: `precondition_gate`, `blueprint_cache`,
  `one3d_inventory`, `region_segmenter` are each one clean responsibility.

**Open/Closed — good bones, leaky in practice.**
- Adding a plugin or adapter requires zero engine changes (registries) — genuinely OCP.
- But: adding a picker *kind* means editing `GenericVariantPage.select_and_confirm`'s
  if-chain; adding a lifecycle phase means editing `analyzer.analyze()` inline; adding a
  once-per-run step means editing `ExecutionEngine` (compare is special-cased); adding a
  runtime-API family means a new hardcoded validator.

**Liskov Substitution — violated by design (W1/L9).**
`GenericVariantPage.open_panel() → True` (lie), `click_explore() → False` where
`VariantPage.click_explore()` returning False means *failure* — same signature, opposite
semantics. Callers compensate with `getattr(vp, "supports_compare", True)` sniffing,
which is the tell-tale of a broken substitution contract.

**Interface Segregation — violated.**
The 8-method picker interface forces Nexa concepts on every implementation. The minimal
true interface is 3 methods (`list_options`, `select`, `reset`) plus declared optional
capabilities. `ValidationPlugin` is appropriately small (good), but lacks the capability
declaration the spec requires.

**Dependency Inversion — half-done.**
Engine→plugins and discovery→adapters go through registries (correct). But
engine→`LaunchPage`/`VariantPage` and discovery→`pages`/`validators` are concrete
downward-layer dependencies (W3). `Settings()` reached into from everywhere is a hidden
global dependency, not an injected abstraction.

---

## 7. Refactoring Plan

Ordered by (risk ↓, leverage ↑). Each phase leaves the platform releasable.

### Phase 0 — Safety net (before any behavior change)
1. Unit tests for the pure modules: `blueprint_cache` signatures, `capability_engine`
   planning, `ExecutionEngine._normalise_result`, `ParallelRunner._split`,
   scanner scoring (via JSDOM-style fixture HTML through a fake `js_exec`),
   `feature_vocabulary`, `precondition_gate` (fake driver).
2. Golden-artifact harness: check in the MG + Nexa JSON reports as fixtures; a replay
   test asserts blueprint/plan JSON shape stability.
3. Fix D8 (HTML SKIP≠FAIL) and D11 now — reporting must be trustworthy before refactors.

### Phase 1 — Verification Engine v2 (kills DEFAULT_VARIANT at the root)
1. Replace the state signature with a **multi-channel evidence model**, each channel
   independent and cheap:
   - WebGL: `gl.readPixels` sample grid via injected hook, or re-render frame counter
     (`requestAnimationFrame` delta), instead of `toDataURL`.
   - Network: `PerformanceObserver` resource-count delta (model/texture fetches are the
     loudest signal of a real variant swap).
   - DOM: MutationObserver mutation count within the configurator region.
   - Runtime state: if an API inventory exists, snapshot every 0-arg `get*`/`current*`
     getter before/after (on MG, `getCurrentVariant` alone would have verified
     `changeVariant` instantly).
2. Adaptive verification window: poll until network-idle + canvas-active-then-idle, with
   a hard cap from config, not a fixed 6 s.
3. Discovery hygiene: snapshot state before probing; restore (re-select original
   variant / reload if needed) after verification (fixes D3).
4. Delete the `DEFAULT_VARIANT` literal. The no-picker fallback becomes an explicit
   `ImplicitWholePageVariant(title)` marked `synthetic=True` in the variant map and
   reported as such — never a fabricated name presented as a variant.

### Phase 2 — Invert the picker contract (removes the Nexa workflow from the engine)
1. New minimal protocol in `adapters/base.py`:
   `VariantPicker: list_options() / select(option) → VerifiedSelection / reset()`,
   plus `capabilities: set[str]` (e.g. `{"compare", "customise"}`) — optional concepts
   become declared capabilities, not mandatory no-op methods.
2. `ExecutionEngine._reset_for_next` → `picker.reset()`; the Nexa
   explore/panel/dialog/filters choreography moves verbatim into `MSILNexaAdapter`.
3. Adapters gain a **bounded sniff gate**: `matches(fingerprint, dom_probe) → bool`
   answered in ≤2 s from already-collected blueprint data (URL, framework, one cheap
   selector count) before any page-object timeout is spent. Fixes D5; adapter cost stops
   scaling with adapter count.
4. `LaunchPage` readiness: generic settle first; adapters may *shorten* readiness via
   their sniff — never lengthen the generic path (removes L1's 20 s tax).
5. Compare becomes an adapter-declared capability + plugin precheck; delete the
   unconditional component injection (L7) and the engine special-case (schedule steps by
   a `frequency: per_variant | once_per_run` field on PlanStep).

### Phase 3 — Runtime API Engine (generalizes ONE3D)
1. Move detection out of `validators/one3d_api_validator.py` into
   `discovery/runtime_api/`: detect *any* global exposing a 3D-ish method surface
   (heuristic: ≥N methods matching verb-noun vehicle vocabulary), not just
   `toggleDoors`-bearing aliases (L4).
2. Replace the fixed checklist with an **inventory-driven test generator**: group
   enumerated methods by verb-noun semantics (toggle*/get*/set*/change*), generate
   paired checks (toggle+state-getter) only for what exists, verify behaviorally before
   asserting. `One3DAPIValidator` survives as the MSIL adapter's optimized checklist.
3. Blueprint model: `One3DInfo` → generic `RuntimeApiInfo` (alias, inventory, verified
   capabilities); `one3d` field deprecated with a property shim (L16).
4. Environment arguments (`day/night/studio`) become discovered (from a `getEnv*`
   getter or DOM) or SKIPPED — never assumed (L5).

### Phase 4 — Lifecycle formalization + Capability Matrix
1. Restructure `analyzer.analyze()` into an explicit phase pipeline
   (fingerprint → detect → segment → semantic-discovery → verification → variant
   discovery → feature discovery → capability matrix → plugin compatibility → plan),
   each phase a callable producing a typed artifact attached to the blueprint;
   phases composable, observable, and individually testable.
2. `capability_engine` emits the spec's **Capability Matrix**: per capability —
   verification method, confidence, required plugin, supported/unsupported — and the
   Plugin Compatibility Matrix. `Component.confidence` (already modeled, always 1.0
   today) becomes real: pattern-verified 0.9+, behavior-verified 1.0, keyword-cluster
   0.4–0.7; plugins declare a minimum confidence.
3. Plugins declare `requires: List[CapabilityRequirement]`; the precondition gate
   checks declarations against the matrix (completes the spec's plugin gating).
4. Self-Evaluation reporter: post-run artifact computing discovery counts vs executed
   vs skipped vs unmatched, per-phase timing, false-positive/negative candidates
   (behaviorally-rejected candidates are logged as such), and recommendations — the
   engine-improvement feedback loop the spec mandates.

### Phase 5 — Durable selectors + Learning Mode repair
1. Generic scanners record a **re-derivable selector recipe** (tag + class signature +
   normalized text + region path) alongside the ephemeral `data-mcap-*` tag; a
   `re_resolve()` helper re-tags after re-render or cache load (fixes D6, D7).
2. Cache entries store the recipe; on cache HIT, re-tagging runs as a cheap validation
   pass (also strengthens the cache-validity check with a component-level spot check).
3. Learning Mode grows to cache the full blueprint artifacts (fingerprint, variant map,
   capability matrix, API inventory) per the spec, all behind the same signature gate.

### Phase 6 — Runtime & hygiene
1. Parallel mode: scout browser serializes its blueprint + variant map; workers consume
   it (re-validating via the Phase-5 recipes) instead of re-discovering (fixes D4;
   ~halves wall-clock on multi-browser runs).
2. Replace the 91 `time.sleep` sites in engine/generic paths with SmartWait signals
   (network-idle added to `for_full_stable_state`); legacy pages keep theirs until they
   move into the adapter.
3. `Settings` → injected config object (constructor parameter, singleton kept only as
   the composition-root default); logger default name `"GrandVitara"` → `"UCIP"`;
   `config.json.modules` keyed by discovered kind names only (documented as an
   override map, not a module list).
4. Developer Mode: GUI/report toggle that dumps every phase artifact (blueprint,
   region map, component tree, variant map, capability matrix, plugin mapping, API
   inventory, confidence, timings); Production Mode keeps today's minimal output.

---

## 8. Migration Strategy

**Pattern: strangler fig.** The public surfaces (`launcher.py` CLI flags, GUI, runner
`run(url)` signatures, report file formats) never break. Each phase lands behind the
existing behavior until validated.

1. **Compatibility shims first.** The new `VariantPicker` protocol ships with an
   auto-wrapper for anything exposing the old 8-method surface, so `VariantPage`,
   `GenericVariantPage`, `ApiVariantPicker` all keep working unmodified while callers
   migrate. Same for `blueprint.one3d` → `runtime_apis[0]` property shim.
2. **Quarantine, then move, the Nexa knowledge.** `pattern_library.py` is already the
   single collection point — relocate it to `adapters/msil_nexa/patterns.py` and have
   `component_classifier` consume patterns *from registered adapters* (an adapter
   optionally contributes pattern candidates). The universal engine's imports of
   `pages/` and `validators/one3d_api_validator` are severed in the same step. Page
   objects move under `adapters/msil_nexa/pages/` unchanged — their internals are
   battle-tested and stay byte-identical.
3. **Dual-run validation gates between phases.** After each phase: run against
   (a) the Nexa Grand Vitara configurator, (b) MG Majestor, (c) at least two additional
   public configurators of different stacks (one non-One3D/WebGL, one non-canvas
   DOM-swap configurator) — per the spec, used to strengthen the engine, never
   hardcoded. Gate = old-vs-new JSON report diff: no PASS→FAIL regressions on (a);
   monotone improvement in discovered/verified counts on (b)–(d); no new false FAILs
   anywhere (SKIP is always acceptable, FAIL requires evidence).
4. **Feature flags in config.json** (`engine.verification_v2`, `engine.picker_protocol_v2`,
   `engine.runtime_api_v2`) default-off for one phase, default-on the next, deleted the
   phase after — flags are migration tools, not permanent configuration.
5. **Deletion criteria.** A legacy element may be deleted only when: no universal-layer
   import references it, the MSIL adapter owns its replacement, and the dual-run gate
   has passed with the flag on. Expected end state: `pages/`, `pattern_library`,
   `One3DAPIValidator` all live under `adapters/msil_nexa/`; `discovery/`, `runner/`,
   `plugins/base`, `capability engine` contain zero manufacturer strings (enforced by a
   CI grep test: `nexa|msil|variant__expand|GrandVitara|carColor|Customise|DEFAULT_VARIANT`
   must match nothing outside `adapters/`).

**Sequencing note:** Phase 1 (verification) deliberately precedes the contract inversion
— it is the highest-leverage change (it converts the MG run from "1 fake variant" to
"6 real variants" with zero interface churn) and every later phase depends on trusting
the verification layer.

---

*End of audit. No production code was modified.*
