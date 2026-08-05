# UCIP Architecture Audit Report — Pre-Refactor

Status: **Audit complete. No code changed.** This report is the required
Audit → Report → Explain → Propose deliverable requested before any
refactoring begins. Nothing below has been implemented.

Scope: full repository (`discovery/`, `adapters/`, `plugins/`, `pages/`,
`validators/`, `runner/`, `config/`, `gui/`, `reports/`, `utils/`,
`main.py`, `launcher.py`). Every claim below is backed by a `file:line`
citation found by direct reading, not by trusting existing docstrings or
the README.

---

## 1. Where the project already succeeded

Before listing violations, it's worth being precise about what's real,
because the honest baseline changes how aggressive the refactor needs to
be:

- **`adapters/`** (`base.py`, `registry.py`, `msil_nexa_adapter.py`) is a
  genuinely correct, minimal Adapter pattern: a self-registering
  `ConfiguratorAdapter` ABC, a registry that the engine calls generically,
  and MSIL/NEXA wired in as one interchangeable implementation. This is
  the template the rest of the refactor should generalize — **but it is
  applied to exactly one capability (variant discovery/selection) out of
  roughly ten.**
- **`discovery/dom_scanner.py`, `region_segmenter.py`,
  `framework_detector.py`, `feature_vocabulary.py`,
  `generic_variant_scanner.py`, `generic_feature_scanner.py`,
  `generic_variant_page.py`, `behavioral_probe.py`** are genuinely
  manufacturer-agnostic — standards-based selectors (ARIA roles, `<select>`,
  `input[type=radio]`, computed `cursor:pointer`), generic English
  vocabulary, no brand/model strings.
- **`config/`, `gui/`, `reports/`, `runner/browser_manager.py`,
  `parallel_runner.py`, `test_runner.py`** are clean. The README's claim of
  "no vehicle picker, no manufacturer dropdown, no module checklist" is
  **verified true** against the actual GUI code.
- **`plugins/base.py`, `plugins/registry.py`, `discovery/capability_engine.py`,
  `discovery/blueprint.py`** implement genuinely dynamic kind→plugin
  matching with no hardcoded allowlist — an unrecognized `kind` is reported
  as "New Component Detected" and skipped, never dropped silently.
- **`runner/precondition_gate.py`** is a real, working 4-step gate
  (exists → interactive → plugin-declared-compatible → state-stable),
  short-circuiting to a silent SKIP on any failure, never a false FAIL.

The rest of this report is about where the "Universal" claim breaks down
in practice.

---

## 2. Dependency Report — every place manufacturer/DOM/order/API assumptions leak

### 2.1 `discovery/` (the layer that must have zero manufacturer knowledge)

| Finding | Location | Detail |
|---|---|---|
| **Primary violation** | `discovery/pattern_library.py` (whole file) | 100% MSIL/NEXA CSS/XPath selector strings (`input[name='carColor']`, `button.interaction__doors-btn`, `button.variant__expand-icon`, `//button[contains(text(),'Confirm Variant')]`, etc.) living directly inside `discovery/`. |
| **Import site of the violation** | `discovery/component_classifier.py:29` | `from discovery import ... pattern_library as pl` — imported directly, not behind any adapter interface. |
| Classification for 6 named capability kinds is pattern-only | `component_classifier.py:77-129` (`_classify_colors`, `_classify_variants`, `_classify_environment`, `_classify_interior`, `_classify_accessories`, `_classify_views`) | Each function's *sole* detection method is "does `pl.X_PATTERN["some_key"]` match ≥1 live element." There is no generic classifier that can ever assign these specific kind names — a non-matching site's colors/environment/etc. fall through to the shallow `feature_cluster` bucket instead. |
| Toggle classification is pattern-only | `component_classifier.py:48-74` (`_classify_toggles`) | Iterates `pl.TOGGLE_PATTERNS` (doors/windows/orvm/lights/wheels/hotspots), all MSIL selector lists. |
| Stray MSIL literal outside `pattern_library.py` | `component_classifier.py:233` | `claimed_radio_names.add("carColor")` — a second, independent hardcoded MSIL string not funneled through `pattern_library.py` at all. |
| DIP leak: universal module imports a concrete manufacturer page class | `discovery/variant_discovery.py:31,99` | `from pages.variant_page import VariantPage` used directly as a final fallback, bypassing its own `AdapterRegistry` pattern one line away. Low practical risk (the adapter loop almost always sets `fallback_vp` first) but it's a real architectural crack. |
| ONE3D-alias detection gated on an MSIL method name | `validators/one3d_api_validator.py:14-39` | Accepts `window.ONE3D`, or one of `["t","one3d","One3D"]` **only if** it exposes a function literally named `toggleDoors`. A ONE3D-shaped API on a different manufacturer's site that doesn't happen to alias `toggleDoors` is invisible. |
| Hardcoded ONE3D method calls | `discovery/one3d_prober.py:37,47,54` | `getVariantList()`, `getColorList()`, `getCameraList()` called by literal name (try/excepted, so safe, but not derived from the enumerated inventory). |
| ~40-method MSIL vocabulary baked into "the" 3D API check | `validators/one3d_api_validator.py:128-376` | 11 check categories (doors/lights/sunroof/orvm/wheel/color/variant/camera/environment/utility) call MSIL-named methods (`toggleDoors`, `isDoorOpen`, `toggleSunroof`, `ChangeEnv`, `getCurrentVariant`, …) directly; only 4 of them are gated through `one3d_inventory`'s real enumerated surface (`getColorData`, `getVariantData`, `getCurrentVariant`, `getDevice`). Opt-in/skippable at the top level (confirmed: `_ensure_api()` returns `False` cleanly on non-ONE3D sites), but "what counts as the API" is one vendor's vocabulary. |
| MSIL empirical workaround permanently baked in | `validators/one3d_api_validator.py:226-232` | `isonOpen()` "exists on every model checked but never reflects real fold state" — downgrades the ORVM check to "call succeeded only." |
| Copy-pasted (not shared) clustering JS | `discovery/generic_variant_scanner.py:43-141` vs `discovery/generic_feature_scanner.py:40-98` | ~60 lines of byte-for-byte-identical `pointerGroups`/computed-cursor clustering logic duplicated across two files instead of one shared module, despite `generic_feature_scanner.py`'s own docstring (lines 7-10) saying it "reuses" the approach. |
| Hand-copied chrome selector (drift risk) | `discovery/dom_scanner.py:33-36` | Duplicates `region_segmenter.CHROME_SELECTOR` as a literal instead of importing it (unlike the two generic scanners, which do import it correctly). |
| Docstring/implementation mismatch | `discovery/blueprint_cache.py:16,165-173` | Docstring and README call this a "3-signature validated cache," but `is_valid()` only checks DOM signature + framework signature; `component_signature` is computed/stored but never gates reuse. Cache keying is safely per-URL (no cross-site leakage), but a same-URL redesign could theoretically slip past the coarse (bucket-of-50) DOM signature. |
| Cosmetic hardcoded lists (low risk, correctly degrade) | `discovery/pattern_library.py:190-210` (`KIND_ORDER`), `discovery/capability_engine.py:53-80` (`_estimate`) | Both have generic fallbacks for unrecognized kinds (sorted-last / `n, n*1.0`) — flagged for completeness, not urgent. |

### 2.2 `pages/` + `plugins/validators/` (the deep-validation execution layer) — the most severe coupling

The README frames `plugins/validators/*.py` as "thin adapters" that only
override selector *strings* on an otherwise-generic Page Object. In
practice, for 6 of 8 non-trivial capabilities, the override mechanism is
incomplete or entirely absent, and the Page Object's DOM **interaction
strategy** (not just its selectors) is MSIL-shaped and non-overridable.

| Capability | Plugin | Page Object | What's actually hardcoded (strategy, not just selectors) |
|---|---|---|---|
| Toggles (doors/windows/orvm/lights/wheels/hotspots) | `plugins/validators/toggles.py` | `pages/_toggle_mixin.py` + 6 page files | State detection = `class` attribute contains literal substring `"active"` **and** a custom `tooltip-target` attribute exact-matches a hardcoded English string (`_toggle_mixin.py:30-55`) — neither mechanism is overridable, only the button *selector* is, and only for 3 of 6 kinds (`toggles.py:39`, `_OVERRIDABLE_SELECTORS = {"doors","windows","orvm"}`). Lights/wheels/hotspots hardcode their selector as an inline string literal with **no override path at all**. |
| Colors | `plugins/validators/colors.py` | `pages/color_page.py` | Plugin overrides `_COLOR_INPUT`/`_NAME_ATTRS` (`colors.py:30-33`), but 3 separate internal methods (`get_active_color_from_dom` L159-167, `_locate_radio_for_color` L321-325, `_wait_for_selected_color` L369-377) hardcode the literal `input[name="carColor"]` directly instead of reading `self._COLOR_INPUT` — the override is silently bypassed for most of the class's own logic. This is a genuine bug, not just a design choice. |
| Environment | `plugins/validators/environment.py` | `pages/environment_page.py` | Full selector override supported (best example in the codebase) — but state detection is still hardcoded to "read `class` attribute, substring match" (`environment_page.py:249-263`), and exactly 3 environments (`day/night/studio`) keyed by a `data-card` attribute is structurally fixed. |
| Interior | `plugins/validators/interior.py` | `pages/interior_page.py` | Assumes one `div.switch-btn` control whose `innerText` toggles between two literal English labels ("Front Seat"/"Rear Seat"), and requires a real WebDriver click instead of a JS click because of one specific site's event-binding quirk (`interior_page.py:24-27`) — a hardcoded workaround with no override point. |
| Accessories | `plugins/validators/accessories.py` | `pages/accessories_page.py` | Plugin overrides `_EXPAND_BTN` (`accessories.py:33`), but `open_panel()`/`close_panel()` hardcode the raw selector string directly in embedded JS instead of reading the (overridden) constant (`accessories_page.py:27-30,109-114`) — override has **zero effect**. |
| Views | `plugins/validators/views.py` | `pages/view_page.py` | Plugin never reads `component.selectors` at all (`views.py:18-20`) — no override path exists. Page docstring hardcodes an MSIL/Nexa/Arena-specific empirical claim ("every Nexa/Arena model checked exposes no dedicated view buttons") that drives its behavior. |
| Compare | `plugins/validators/compare.py` | `pages/compare_page.py` | No override path exists at all. Selectors are embedded directly in JS strings labeled "the real markup on this site" (`compare_page.py:372,419`). A site-specific animation-timing comment ("~4s") is hardcoded as a class default. |
| Variants | `plugins/validators/variants.py` | `pages/variant_page.py` (via the shared `vp` interface) | Plugin itself is clean (delegates entirely to whichever picker the adapter/generic layer chose). `VariantPage` itself is legitimately MSIL-owned — see §3, it's correctly reachable only via the adapter — but two *other* plugins (`accessories.py:29`, `compare.py`) call `vp.click_customise()` / `vp.add_to_compare()` directly, which are Nexa-only concepts that silently return `False` on `GenericVariantPage` — meaning **accessories validation is entirely unavailable on any non-MSIL site**, by design but not by choice. |

**Root cause pattern:** the "plugin overrides selectors, page owns
strategy" split described in the README and in every plugin's own
docstring is real in intent but broken in about half its instances — the
override plumbing was added inconsistently, and even where it exists, page
methods frequently bypass their own overridable class constants and
hardcode the MSIL string a second time inline.

### 2.3 Plugin gating vs. the "Capability / UI / Behavior / State Verified" requirement

`runner/precondition_gate.py:57-96` is real and does 4 short-circuiting
checks. Mapped to the user's four required gates:

1. **Exists** (`_find_entry_element`, L39-54) ≈ *State Verified*
2. **`is_displayed()`/`is_enabled()`** (L74-80) ≈ *UI Verified*
3. **`plugin.precheck()`** (L82-88) ≈ *Capability Verified*
4. **`SmartWait.for_react_settle()`** (L91-94) ≈ *Behavior Verified*

This mapping is **not named anywhere in the code** (the four-term
vocabulary doesn't exist in the repo) — but the mechanism genuinely does
four independent things before any plugin runs. The real problem: **step 3,
`plugin.precheck()`, is a no-op for every plugin in the system.**
`plugins/base.py:37-48` defaults it to always-true, and a full-repo check
confirms **zero** of the 11 registered plugins override it. So
"Capability Verified" — the check that's supposed to say *this specific
plugin actually applies to this specific discovered component* — currently
never runs; only generic DOM presence/interactivity is checked.

Additionally, `_CSS_KEYS = ("matched","css","expand_btn","expand_arrow","panel_btn","tab")`
(`precondition_gate.py:33`) — the vocabulary of selector-dict key names
the gate knows how to re-check — was derived from the MSIL page objects'
own class-constant names. A capability discovered generically under a
different key silently gets treated as "indeterminate" and skips steps 1-2
entirely (not wrong, just an MSIL-shaped naming coincidence baked into
otherwise-generic code).

### 2.4 `pages/launch_page.py` — configurator-ready detection

`open()` (`launch_page.py:38-59`) is genuinely hybrid: tries the MSIL
selector `button.variant__expand-icon` first, falls back to the fully
generic `SmartWait.for_full_stable_state()`. But `is_ready()`
(`launch_page.py:61-63`) has **no fallback at all** — it only ever checks
the MSIL selector, so it under-reports readiness on any site that only
succeeded via the generic path.

### 2.5 Naming/branding legacy residue

- `utils/logger.py:114,122` — `AutoLogger.__new__`/`__init__` default
  `name: str = "GrandVitara"` — a literal MSIL vehicle model name hardcoded
  as the default logger key in an otherwise generic utility.
- Several docstrings (`README.md:2`, `config/settings.py:2`,
  `pages/locators/configurator_locators.py:2`, `runner/execution_engine.py:2`)
  still say **"MCAP v2" / "Modular Configurator Automation Platform"** —
  residue from an earlier rebrand to UCIP that was never fully propagated.
  Cosmetic, but it's exactly the kind of "assumption" the audit was asked
  to surface: the codebase's own self-description is inconsistent about
  what it is.

---

## 3. Architecture Classification Report

Every module classified into **Universal / Adapter / Plugin / Legacy**,
per the requested taxonomy.

### Universal (works on any configurator, contains zero manufacturer knowledge)

```
discovery/dom_scanner.py
discovery/region_segmenter.py
discovery/framework_detector.py
discovery/feature_vocabulary.py
discovery/generic_variant_scanner.py
discovery/generic_feature_scanner.py
discovery/generic_variant_page.py
discovery/behavioral_probe.py
discovery/blueprint.py
discovery/capability_engine.py            (cosmetic MSIL-named ordering hint, degrades safely)
discovery/analyzer.py
discovery/blueprint_cache.py              (doc/impl mismatch bug, not a manufacturer leak)
discovery/one3d_inventory.py              (the harm-reduction layer done right — enumerates, doesn't assume)
plugins/base.py
plugins/registry.py
plugins/validators/dom_baseline.py
plugins/validators/generic_component.py
adapters/base.py
adapters/registry.py
runner/execution_engine.py
runner/precondition_gate.py               (mechanism is universal; key vocabulary is MSIL-shaped, see §2.3)
runner/browser_manager.py
runner/parallel_runner.py
runner/test_runner.py
config/settings.py, config/config.json
gui/*  (all of it)
reports/html_reporter.py, reports/json_reporter.py
validators/base_validator.py, validators/dom_validator.py
utils/waits.py, utils/screenshot.py
utils/logger.py                           (universal except one MSIL default string, §2.5)
main.py, launcher.py
```

### Adapter (manufacturer/configurator-specific optimization behind a registered, swappable interface — the correct pattern)

```
adapters/msil_nexa_adapter.py             — correctly built, the template to replicate
```

Only variant discovery/selection actually has an adapter. Everything else
that *should* be adapter-shaped (see Legacy, below) is instead hardcoded
directly into what's nominally the universal/plugin layers.

### Plugin (feature validation — correctly kind-scoped, registered dynamically)

```
plugins/validators/dom_baseline.py        (also Universal — no manufacturer coupling)
plugins/validators/generic_component.py   (also Universal — no manufacturer coupling)
plugins/validators/one3d_api.py           — correctly opt-in/gated at the top level;
                                             its internal method vocabulary belongs in
                                             an adapter, not hardcoded here (see Legacy)
plugins/validators/variants.py            — clean; correctly delegates to whichever
                                             picker the adapter/generic layer chose
```

The remaining plugin files are Plugin-shaped at the registration layer
(kind-scoped, dynamically dispatched) but their actual validation logic
is Legacy (below), because it's inseparable from an MSIL-shaped Page
Object with no real adapter boundary:

```
plugins/validators/colors.py       + pages/color_page.py
plugins/validators/toggles.py      + pages/_toggle_mixin.py + 6 toggle pages
plugins/validators/environment.py  + pages/environment_page.py
plugins/validators/interior.py     + pages/interior_page.py
plugins/validators/accessories.py  + pages/accessories_page.py
plugins/validators/views.py        + pages/view_page.py
plugins/validators/compare.py      + pages/compare_page.py
```

### Legacy (MSIL/NEXA assumptions that should be removed from the universal layer or isolated into the adapter)

```
discovery/pattern_library.py                          — move to the adapter, wholesale
component_classifier.py's pattern-import + 7 classify functions — refactor to pull
                                                          candidates from AdapterRegistry
                                                          instead of a direct import
component_classifier.py:233 "carColor" literal        — remove/relocate
discovery/variant_discovery.py:31,99 VariantPage import — route through AdapterRegistry only
validators/one3d_api_validator.py                      — ~40-method MSIL vocabulary; gate
                                                          detection/vocabulary through an
                                                          adapter-suppliable descriptor
discovery/one3d_prober.py:37,47,54                     — same, hardcoded method names
pages/variant_page.py                                  — legitimately MSIL-only; correctly
                                                          reached only via the adapter today,
                                                          but misplaced under the "pages/"
                                                          namespace, which implies universality
pages/color_page.py                                    — MSIL strategy + broken override plumbing
pages/environment_page.py                              — MSIL strategy (partial override)
pages/interior_page.py                                 — MSIL strategy + workaround, no override
pages/accessories_page.py                              — MSIL strategy, override silently bypassed
pages/compare_page.py                                  — MSIL strategy, zero override path
pages/view_page.py                                      — MSIL-empirical docstring, zero override path
pages/_toggle_mixin.py + doors/windows/orvm/lights/wheels/hotspots_page.py
                                                        — MSIL strategy (class~="active" +
                                                          tooltip-target), inconsistent override
pages/launch_page.py:61-63 is_ready()                  — MSIL-only, no fallback (open() is fine)
utils/logger.py:114,122 default name="GrandVitara"     — cosmetic MSIL residue
```

### Dead code (neither Universal, Adapter, Plugin, nor Legacy — just unused)

```
utils/retry.py                              — retry()/retry_call()/RetryError, zero callers repo-wide
validators/element_validator.py             — zero callers repo-wide
validators/js_validator.py                  — zero callers repo-wide
discovery/blueprint.py: components_of(), kinds(), unimplemented_components() — zero callers
discovery/blueprint.py: Component.region field — always the literal default, never assigned
plugins/registry.py: PluginRegistry.all_kinds() — zero callers
pages/accessories_page.py: _EXPAND_BTN         — defined, never actually read (see §2.2)
```

---

## 4. Code Quality Findings (beyond manufacturer coupling)

- **`validators/` vs `plugins/validators/` naming collision.** Two
  directories share the name "validators" but are structurally unrelated:
  `validators/` is a low-level generic check-primitive toolkit (only
  `DOMValidator` and `One3DAPIValidator` are actually used by anything;
  `ElementValidator`/`JSValidator` are dead); `plugins/validators/` is the
  actual plugin registration package. This is confusing to navigate and
  should be renamed as part of the refactor (e.g. `checks/` for the
  low-level toolkit).
- **Six near-duplicate toggle page files** (`doors_page.py`,
  `windows_page.py`, `orvm_page.py`, `lights_page.py`, `wheels_page.py`,
  `hotspots_page.py`) each carry ~20 lines whose only real content is
  (selector list, off-tooltip, on-tooltip, hotspot-mode flag) fed into
  `ToggleMixin.validate_toggle()`. `plugins/validators/toggles.py` already
  has a working data-driven dispatch table and a fully generic
  `_GenericToggleHelper` for undiscovered toggles — these six files could
  collapse into one generic page class parameterized by a small data table
  (which is exactly where the discovered/adapter-supplied pattern should
  live instead).
- **Duplicated thumbnail-validation logic** between
  `pages/accessories_page.py:_validate_thumbnail()` (L38-107) and
  `pages/compare_page.py:_validate_img()`/`_validate_thumb_in_container()`
  (L288-362) — near-identical "scroll → wait → check
  `complete`/`naturalWidth`/lazy-src fallback → detect 1×1 placeholder"
  logic implemented twice independently.
- **Selected-color lookup duplicated 3× within one file**
  (`pages/color_page.py` L159-167, 321-325, 369-377) — see §2.2, this is
  also the root cause of the override-bypass bug, not just a style issue.
- **`ComparePage` (677 lines) and `AccessoriesPage` (202 lines) violate
  single-responsibility** — each combines selector storage, low-level DOM
  interaction, multi-attempt retry/staleness handling, pass/fail assertion
  logic, and JS scraping in one class.
- **No automated test suite for the platform itself** — `tests/` contains
  only an empty `__init__.py`. Ironic for a test-automation tool, and a
  real risk for the refactor ahead: there is no regression safety net
  beyond the four manually-run configurator sessions documented in
  `UNIVERSAL_COMPATIBILITY_REPORT.md`.
- **No `.gitignore`, not a git repository.** 32 `report_*.json` + 32
  `report_*.html` + 16 `logs/*.log` files + `__pycache__/` directories are
  currently loose generated artifacts in the working tree with no
  exclusion mechanism in place if/when this becomes a git repo.
- **Stale/contradicted comment**: `utils/__init__.py:5-6` claims
  `screenshot.py` is "intentionally excluded... not implemented," but
  `ScreenshotCapture` is actively used by `pages/base_page.py` and
  `pages/launch_page.py`.

---

## 5. Proposed Target Architecture

Mapping the current codebase onto the structure you specified:

```
UCIP
│
├── Universal Discovery Engine
│     discovery/dom_scanner.py, region_segmenter.py, framework_detector.py,
│     feature_vocabulary.py, generic_variant_scanner.py, generic_feature_scanner.py,
│     generic_variant_page.py, behavioral_probe.py, analyzer.py,
│     component_classifier.py  (refactored: pulls pattern candidates from
│                                AdapterRegistry, no direct pattern_library import)
│
├── Universal Verification Engine
│     runner/precondition_gate.py (generalized: entry-selector key comes from a
│     Component field every discovery source populates, not an MSIL-named key list),
│     validators/base_validator.py, validators/dom_validator.py
│
├── Universal Execution Planner
│     discovery/capability_engine.py, discovery/blueprint.py
│
├── Plugin Registry
│     plugins/base.py, plugins/registry.py, plugins/__init__.py
│
├── Validation Plugins
│     plugins/validators/*.py — each plugin becomes capability-complete: either
│     truly generic (dom_baseline, generic_component — unchanged) or explicitly
│     "generic-shape-aware, adapter-strategy-optional" (colors/toggles/environment/
│     interior/accessories/views/compare), with the override-bypass bugs (§2.2) fixed
│     regardless of the larger refactor's timeline
│
├── Adapter SDK
│     adapters/base.py, adapters/registry.py — contract widened from
│     "discover_variants only" to optionally supply: variant discovery (as today),
│     plus per-capability selector/strategy hints (colors/toggles/environment/
│     interior/accessories/views/compare) and a 3D-API method-name vocabulary,
│     all optional — the Universal Engine must still work with zero adapters loaded
│   └── adapters/msil_nexa/
│         pattern_library.py (moved here, unchanged content)
│         msil_nexa_adapter.py (widened to supply the above)
│         the MSIL-shaped pages/*.py logic (moved here as this adapter's own
│         implementation, no longer living under a namespace named "pages/"
│         that implies universal reusability)
│
├── Learning Engine
│     discovery/blueprint_cache.py (3-signature docstring/impl mismatch fixed)
│
├── Reporting Engine
│     reports/html_reporter.py, reports/json_reporter.py
│
└── UI
      gui/*
```

---

## 6. Refactoring Strategy (incremental, backward-compatible — nothing implemented yet)

Ordered by leverage-vs-risk, each step independently shippable and
individually testable against the existing 4-site validation pass in
`UNIVERSAL_COMPATIBILITY_REPORT.md`:

**Phase 0 — safety net (recommended before touching anything else).**
Add a minimal regression check: re-run the 4 documented sites (or at
least the MSIL/NEXA one, since it's the only one currently exercising the
full deep-validation path) before and after each phase below. There is no
existing automated test suite to lean on.

**Phase 1 — fix the override-bypass bugs (pure bugfix, zero architecture change, lowest risk).**
`ColorPage` (3 methods bypassing `_COLOR_INPUT`/`_NAME_ATTRS`),
`AccessoriesPage` (`open_panel`/`close_panel` bypassing `_EXPAND_BTN`),
and `ViewsPlugin` (never reads `component.selectors` at all). These are
correctness bugs independent of the philosophical refactor — worth doing
first because it de-risks everything after it (once selectors are
reliably overridable everywhere, moving *where the defaults come from* in
later phases is much safer).

**Phase 2 — extract `pattern_library.py` into the adapter, unchanged content.**
Move `discovery/pattern_library.py` to
`adapters/msil_nexa/patterns.py` verbatim. Widen `ConfiguratorAdapter`
with optional methods (default `None`/no-op) for supplying per-capability
patterns. `component_classifier.py` asks `AdapterRegistry` for pattern
candidates instead of importing `pattern_library` directly. For the MSIL
adapter, behavior is byte-identical (same strings, same match logic) — this
phase is a pure relocation, not a behavior change, so it's safe to do before
Phase 3-4.

**Phase 3 — relocate the MSIL-shaped Page Objects.**
Move `color_page.py`, `environment_page.py`, `interior_page.py`,
`accessories_page.py`, `compare_page.py`, `variant_page.py`,
`_toggle_mixin.py`, and the six toggle pages out of `pages/` into
`adapters/msil_nexa/`. `pages/` keeps only `base_page.py` and
`launch_page.py` (fix its `is_ready()` fallback while here). This is the
step that actually removes manufacturer knowledge from a namespace that
currently implies universality — it's a move + import-path update, not a
logic rewrite, so existing behavior is preserved.

**Phase 4 — implement real `precheck()` per plugin.**
Currently a no-op for all 11 plugins. Add real capability checks (e.g. the
colors plugin should confirm the component actually has a `color_input`-
shaped child before running, not just that *some* entry element exists).
This makes "Capability Verified" real instead of aspirational, and reduces
false-FAIL risk on partially-generic discoveries. Also replace
`precondition_gate.py`'s MSIL-named `_CSS_KEYS` vocabulary with a single
`entry_selector` field every `Component` constructor populates,
regardless of discovery source.

**Phase 5 — widen the Adapter contract for the 3D-API vocabulary (lowest priority).**
`one3d_api_validator.py`'s ~40 hardcoded method names move to an
adapter-suppliable descriptor. Already opt-in/skippable today, so this is
about architectural purity more than practical risk — do it last.

**Phase 6 — cleanup (can run in parallel with anything above, no dependencies).**
Remove dead code (`utils/retry.py`, `validators/element_validator.py`,
`validators/js_validator.py`, the 3 dead `blueprint.py`/`registry.py`
methods), fix `utils/logger.py`'s `"GrandVitara"` default, de-duplicate
the `generic_variant_scanner.py`/`generic_feature_scanner.py` clustering
JS into one shared module, make `dom_scanner.py` import
`CHROME_SELECTOR` instead of hand-copying it, resolve the
`blueprint_cache.py` 3-signature docstring/implementation mismatch,
rename `validators/` to something that doesn't collide with
`plugins/validators/`, propagate the UCIP rebrand fully (remove residual
"MCAP v2" docstrings), and add a `.gitignore` for `reports/*.json`,
`reports/*.html`, `logs/*`, `cache/*`, `__pycache__/`.

---

## 7. What I need from you before writing any code

This report is descriptive, not yet a commitment to a specific execution
order. Two decisions actually change what gets built:
