# MSIL E-Vitara Automation Validation Framework — Production Freeze Audit (Phase 1)

**Status:** Historical — MSIL Phase 1 freeze audit (2026-07-20), a point-in-time record of the freeze decision. See `CLAUDE.md` for the standing freeze rule this audit established.

Date: 2026-07-20
Scope: complete engineering audit of every production module, per the
Production Freeze request. Every finding below is backed by direct code
inspection (file:line), a live production report, or a full test-suite run —
none are assumed. No code was changed while producing this report.

Method: (1) a full-repo grep sweep for TODO/FIXME/HACK/XXX, debug leftovers,
and commented-out code; (2) a dedicated background audit agent that swept
every module for dead code, duplicate logic, and plugin-architecture
consistency; (3) direct re-reading of all 14 `plugins/validators/*.py` files,
`runner/execution_engine.py`'s result-normalisation path, `config/config.json`,
`tests/regression/test_manufacturer_ratchet.py`, and `utils/`; (4) cross-
checking the most consequential agent finding against a real production
report generated this session (`reports/report_20260720_080106.json`) rather
than trusting the claim on its face; (5) a full test-suite run for the
current pass/fail/skip baseline.

---

## Summary table

| # | Finding | Area | Severity |
|---|---|---|---|
| 1 | Accessories module status can never become FAIL through normal execution | Framework Core / Reporting | **CRITICAL — FIXED** |
| 2 | `pages/locators/configurator_locators.py` is a fully dead Phase-5 scaffold | Universal Discovery (dead code) | HIGH |
| 3 | `reports/ARCHITECTURE_AUDIT_REPORT.md` contradicts the current MSIL-freeze mandate | Documentation | MEDIUM |
| 4 | `InteriorPage.validate()`'s failure branch reports `"None"` instead of a canonical status | Interior / Rear Seat Validation | MEDIUM |
| 5 | "Wait for class-state flip" is implemented 3 independent ways | Universal Verification / SmartWait | MEDIUM |
| 6 | `utils/retry.py` and `validators/element_validator.py`/`js_validator.py` are dead code | Utilities / Validators | MEDIUM |
| 7 | Legacy "MCAP v2" branding residue in 17 files | Documentation | LOW |
| 8 | `utils/__init__.py` docstring falsely claims screenshots are unimplemented | Screenshot System | LOW |
| 9 | FOVE capture-gate scaffold duplicated near-identically across 6 plugins | Universal Verification | LOW |
| 10 | `plugins/validators/compare.py` uses lowercase `module="compare"` (convention outlier) | Compare Validation | LOW |
| 11 | Dead constants: `_COMPARE_CHILD_XPATH`, `_CHIP`/`_CHIP_ACTIVE`, `ONE3D_ALIASES` | Universal Discovery / frozen MSIL | LOW |
| 12 | 3 of 8 config flags document *what* they do but not *when* to flip them | Config | LOW (informational) |
| 13 | Runtime API test generator FAILed on all 3 variants (getModel timeout, high-arity toggles, batch-op toggle) — found during Phase 3, not Phase 1 | Runtime API | **CRITICAL — FIXED** |

Everything not listed above — Universal Discovery core, Variant/Color/View/
Toggle (Doors/Lights)/Compare-page validation logic, Runtime API plugins,
SmartWait's actual wait primitives, Logging, the Reporting modules
themselves, and the test suite's own health — **no production issue found**.
Detail for each area is in the sections below.

---

## 1. CRITICAL — Accessories module status can never become FAIL

**Where:** `runner/execution_engine.py:_normalise_result` (`:891-919`), fed by
`pages/accessories_page.py::validate_all()`'s return shape and
`plugins/validators/accessories.py::run()` (`:52,87`), which returns that
shape unchanged whenever `functional_outcome.reconciliation_enabled` is
`false` (the current, shipped config value).

**What's wrong:** `validate_all()` returns `Dict[str, Dict]` — one nested
dict of fields (`add`, `remove`, `thumbnail`, `scene_confirmed_add`, …) per
accessory. `_normalise_result` only special-cases a bare `bool` value
(`:911-912`); for anything else it falls through to
`status = getattr(v, "status", str(v))` (`:914`). A nested dict has no
`.status` attribute, so `status` becomes the **stringified Python repr of
the entire nested dict** — never the literal string `"FAIL"`. The subsequent
upgrade check (`if "FAIL" in check_statuses: status = "FAIL"`, `:719-722`)
can therefore never fire for an accessory-level failure, and the module's
`status` stays whatever it was initialised to: `"PASS"` (`:669`), unless an
uncaught Python exception occurs.

**Live proof, not a theoretical read:** `reports/report_20260720_080106.json`
(a real run generated this session) line 861 shows
`"accessories": {"status": "PASS", ...}` while every one of its 10 per-item
`checks` entries has `"status"` set to a raw stringified dict, e.g.:

```
{"name": "SUN SHADE (REAR WINDSHIELD)", "status": "{'price': '₹550', 'add': True, 'remove': True, 'thumbnail': True, ...}"}
```

In this particular run every accessory happened to pass, so the `"PASS"`
module status was coincidentally correct — but nothing in the code path
would have caught it if `add` or `thumbnail` had been `False`. This is
confirmed structurally, not just by this one lucky run: any accessory
whose `add`/`remove`/`thumbnail` field is `False`, or whose
`scene_confirmed_add`/`conflict_finding` indicates a defect, still produces
a stringified-dict status, never `"FAIL"`.

**Blast radius:** this corrupts every consumer of the module-level status —
the run report's `accessories.status`, the GUI's pass/fail coloring, the
variant-level status fold (`_run_variant`'s own FAIL-upgrade logic one layer
up), and `reports/self_evaluation.py`'s `modules_passed`/`modules_failed`
tallies and Discovery Coverage Analyzer percentages, all of which key off
this same corrupted status string.

**Why this matters for the freeze decision:** CLAUDE.md's False Pass
Prevention principle is explicit — "Never report PASS simply because
something was never discovered." This is a stricter case: the underlying
per-item evidence *is* discovered and *is* correctly computed (every
`add`/`remove`/`thumbnail`/`scene_confirmed_*` field is real, verified data —
nothing about the underlying accessories validation logic built this
session is wrong), but a normalisation gap in the Universal Engine's
reporting layer prevents that evidence from ever reaching the reported
verdict as `FAIL`. `InteriorPage`'s similarly-shaped `Dict[str, Optional[bool]]`
return has the same class of gap (see Finding 4) but is not false-pass-risky
in practice, because its one `None`-bearing branch always co-occurs with a
real `bool` `False` that already forces the escalation — Accessories has no
such safety net.

**STATUS: FIXED (2026-07-20), by explicit user direction after this finding
was presented.** Added `plugins/base.py::status_from_nested_dict()` — a
generic helper (no accessory-specific field names) that derives a real
PASS/FAIL from a nested per-item dict: prefers an explicit `"status"` key
if present, otherwise FAILs if any bool-valued field inside is `False`,
PASSes if every bool-valued field is `True`, and falls back to today's
stringified repr only when there's no bool field to judge at all (an
honest "nothing to derive a verdict from," never a guess). Wired into both
places that had the identical gap:

- `runner/execution_engine.py::_normalise_result` — the path that runs
  whenever `functional_outcome.reconciliation_enabled` is `false` (the
  current, shipped default) — the actual live bug.
- `plugins/base.py::fold_reconciliation`'s own dict-flattening branch — an
  independent second occurrence of the exact same bug that would have
  reproduced the identical false-PASS risk the moment
  `reconciliation_enabled` was ever turned on. Left unfixed, fixing only
  the first call site would have been a latent landmine reintroduced by a
  single future config flip.

Neither change touches `pages/accessories_page.py` or any MSIL
selector/strategy logic — both edits are entirely inside Universal Engine
code (`runner/`, `plugins/base.py`).

**Verified, not just implemented:**
- 4 new unit tests (`tests/unit/test_execution_units.py`,
  `tests/unit/test_accessories_fove_integration.py`) covering: all-true →
  PASS, any-false → FAIL, no-bool-field → inert fallback, and the
  `fold_reconciliation` path's own item-level status (previously only its
  added FOVE-summary row was asserted, never the accessory's own entry).
  All pass.
- Full regression: 949 tests collected (945 + 4 new), full suite exit 0,
  same one pre-existing skip as every prior run this campaign.
- **Live-data verification** (not a live browser re-run — the input data
  is itself genuine, already-captured production output from
  `reports/report_20260720_080106.json`): replayed all 24 real accessories
  from that report through the fixed `_normalise_result` — every one now
  reports a real `"PASS"` token (previously a stringified dict). Then
  flipped one real accessory's `"add"` field to `False` as a synthetic
  mutation (production has never actually failed an accessory this
  campaign, so this is the only way to observe the escalation path) and
  confirmed: the item's own status becomes `"FAIL"`, and the module-level
  `if "FAIL" in check_statuses` upgrade condition now correctly evaluates
  `True` — the exact escalation that was structurally impossible before
  this fix.

---

## 2. HIGH — dead Phase-5 scaffold module never wired in

**Where:** `pages/locators/configurator_locators.py` (all 91 lines) plus its
re-export in `pages/locators/__init__.py:11,13`.

Defines `ConfiguratorLocators` with 9 nested namespace classes, every single
locator tuple `(By.CSS_SELECTOR, "")` — an empty placeholder tagged
`# Phase 5`. A repo-wide grep for `ConfiguratorLocators` finds only its own
definition and the one re-export line; no page object, plugin, or test
imports it. Its own docstring claims "Page Object classes import from here —
no raw strings in page files," which is false of every real page object
today (`pages/color_page.py`, `pages/doors_page.py`, etc. all hardcode their
own selector class constants). This looks like a scaffold from an earlier
planned refactor that was superseded by the class-constant pattern and never
deleted. HIGH rather than LOW because it's a whole, self-contained,
non-trivial module (not a stray constant) that actively misdescribes the
current architecture to anyone who opens it.

**Recommendation:** safe to delete outright — it is not frozen MSIL logic
(nothing reads it), not a regression risk, and removing it does not touch
`pages/*.py` selector strings themselves.

---

## 3. MEDIUM — stale pre-refactor audit report contradicts the current mandate

**Where:** `reports/ARCHITECTURE_AUDIT_REPORT.md`.

This file is a "Pre-Refactor" architecture audit (its own header) whose
§5-6 proposes moving `discovery/pattern_library.py` and every MSIL-shaped
`pages/*.py` file into a new `adapters/msil_nexa/` package. Checked against
the current repo: `discovery/pattern_library.py` still lives in `discovery/`,
and `adapters/` has no `msil_nexa/` subpackage (only a flat
`adapters/msil_nexa_adapter.py`) — none of that report's Phase 2-3 relocation
ever happened. This is not an oversight: it's superseded by CLAUDE.md's later,
explicit, non-negotiable decision that "the current MSIL/NEXA implementation
is stable, fully functional, and must remain completely untouched... Do NOT
modify, redesign, or refactor any existing MSIL logic" — the project's real
direction became "freeze MSIL, build additive Universal layers beside it"
(confirmed by every plugin file read for this audit: colors.py/toggles.py/
views.py/etc. are all thin, non-invasive overlays, never relocations).

**Risk:** a future reader who finds this report in `reports/` (a directory
otherwise full of generated run artifacts) could reasonably conclude the
pattern-library/pages relocation is still a live, pending plan — directly
contradicting the frozen-MSIL boundary. Some of its findings are still
individually accurate today (e.g. its dead-code list, cross-checked in
Finding 6/11 below), but its central recommendation is not.

**Recommendation:** either delete it or prefix it with a short superseded
notice pointing at `docs/ARCHITECTURE_AUDIT.md` and CLAUDE.md's freeze
mandate. Documentation-only; no behavior implication either way.

---

## 4. MEDIUM — Interior's failure branch reports a non-canonical status

**Where:** `pages/interior_page.py:104` returns
`{"interior_open": False, "front_seat": None, "rear_seat": None}` when the
interior tab never opens. `_normalise_result`'s bool-only special case
(`:911`) doesn't recognize `None`, so `front_seat`/`rear_seat` become the
literal string `"None"` in the report instead of `SKIP` or `FAIL`.

**Verified NOT a false-pass risk:** in this exact branch, `interior_open` is
itself a real `bool` (`False`), which the bool-branch correctly maps to
`"FAIL"` — so the module-level FAIL-upgrade check still fires correctly via
that sibling field. The `"None"` statuses are a cosmetic reporting artifact
(a check row that reads "front_seat: None" instead of being omitted or
marked SKIP), not a missed defect. Downgraded from what a first read might
suggest specifically because Accessories (Finding 1) has no equivalent
"escape hatch" — this is the reason the two are scored differently despite
being the same root class of bug in `_normalise_result`.

**Recommendation (optional, low urgency):** have `_normalise_result` map
`None` to `"SKIP"` alongside the existing bool handling.

---

## 5. MEDIUM — "wait for class-state flip" implemented three independent ways

**Where:**
1. `utils/waits.py::SmartWait.for_attribute`/`for_class` — the generic,
   reusable primitive.
2. `pages/_toggle_mixin.py::_toggle_state_condition` (frozen MSIL) — its own
   bespoke `WebDriverWait` condition.
3. `plugins/validators/toggles.py::_wait_class_state` (`:387-400`) — a third,
   independent `time.monotonic()` deadline loop with its own
   `_FLIP_TIMEOUT_S`/`_FLIP_POLL_S` constants.

None of the three composes either of the others. #2 is inside frozen MSIL
(`pages/_toggle_mixin.py`) and is out of scope to change. #3 is Universal
Engine code (`plugins/validators/toggles.py`, added this campaign) and could
compose #1 instead of re-implementing the same poll — a real, actionable
consolidation opportunity that touches zero frozen code.

---

## 6. MEDIUM — confirmed dead utility/validator classes

Re-verified live against the current repo (not taken on the old report's
word):

- `utils/retry.py` — `retry()`, `retry_call()`, `RetryError`. Re-exported by
  `utils/__init__.py:9` but never actually invoked as a decorator or caught
  anywhere in production code, plugins, pages, or tests.
- `validators/element_validator.py::ElementValidator` and
  `validators/js_validator.py::JSValidator` — re-exported by
  `validators/__init__.py:2,4` but never instantiated anywhere. Only
  `DOMValidator` and `One3DAPIValidator` (the other two names in that same
  `__init__.py`) are actually used.

Zero functional risk (nothing calls them, so nothing breaks either way);
flagged purely as codebase clutter per the audit's dead-code mandate.

---

## 7. LOW — legacy "MCAP v2" branding residue

17 files still carry a "MCAP v2" / "Modular Configurator Automation
Platform" docstring header, left over from before the UCIP rebrand:
`config/settings.py`, `plugins/__init__.py`, `runner/execution_engine.py`,
`utils/logger.py`, `runner/browser_manager.py`, `launcher.py`,
`runner/parallel_runner.py`, `README.md`, `runner/test_runner.py`,
`requirements.txt`, `tests/__init__.py`, `utils/__init__.py`,
`runner/__init__.py`, `pages/locators/__init__.py`, `discovery/__init__.py`,
plus the already-dead `pages/locators/configurator_locators.py` (Finding 2)
and the already-stale `reports/ARCHITECTURE_AUDIT_REPORT.md` (Finding 3).
Purely cosmetic — zero functional impact — but pervasive enough, and
directly enough in tension with CLAUDE.md's "no stale configuration"
framing, to be worth a single cleanup pass.

---

## 8. LOW — stale, contradicted comment in the Screenshot System

**Where:** `utils/__init__.py:5-6` — "NOTE: screenshot.py is intentionally
excluded from v2.0. No screenshot functionality is implemented in this
version." Directly contradicted by current reality:
`pages/base_page.py:19,30` imports and actively uses
`utils.screenshot.ScreenshotCapture`, and it is exercised throughout this
session's own accessories/toggle screenshot-evidence work. `utils/screenshot.py`
itself is a clean, thread-safe, well-scoped module with no issues of its own
— only the header comment in the sibling `__init__.py` is wrong.

---

## 9. LOW — FOVE capture-gate scaffold duplicated across 6 plugins

`plugins/validators/{colors,environment,interior,toggles,variants,views}.py`
each independently re-implement the identical "check
`functional_outcome.enabled` → build `StateCapture` → capture labeled states
→ run an oracle → `confidence.score`/`reconcile_findings`" sequence. The
plugins' own comments openly acknowledge this ("mirrors colors.py's own
capture-gate exactly") — a conscious, documented tradeoff each time it was
added, not accidental copy-paste, and `plugins/base.py` already centralizes
the *downstream* half (`reconcile_findings`/`fold_reconciliation`). A shared
capture-gate helper on `ValidationPlugin` could remove the remaining
duplication; low urgency since every instance is currently correct and
independently tested.

---

## 10. LOW — `compare.py`'s lowercase module tag is a convention outlier

Every other plugin/page logs with an uppercase `module=` tag (`"COLOR"`,
`"VIEW"`, `"INTERIOR"`, `"ACCESSORIES"`, `"FOVE"`, …).
`plugins/validators/compare.py` is the sole exception, using lowercase
`module="compare"` throughout (`:95,103,111,123,136,154`). Cosmetic only —
log filtering/grouping by module tag would need to know about this one
exception.

---

## 11. LOW — dead constants (discovery + frozen-MSIL layers)

- `pages/variant_page.py` — `_COMPARE_CHILD_XPATH` and `_CHIP`/`_CHIP_ACTIVE`:
  defined, never read; `add_to_compare()`/`reset_filters()` use separate
  inline JS/literals instead. **Frozen MSIL file — report only, not
  actionable without violating the freeze.**
- `discovery/pattern_library.py:186` — `ONE3D_ALIASES`: a duplicate literal
  of `validators/one3d_api_validator.py`'s own (actively-used)
  `_API_ALIASES`; detection has since moved to the vendor-neutral
  `discovery/runtime_api/detector.py`, which doesn't reference
  `pattern_library` at all. `pattern_library.py` is on the manufacturer
  ratchet's frozen violation list — also report-only.

---

## 12. LOW (informational) — 3 of 8 flags lack a forward-looking enable criterion

Every flag in `config.json`'s `discovery`/`functional_outcome`/`runtime_api`/
`accessories` sections is off-by-default and self-documents *what it does*
and *that it preserves today's exact behavior byte-for-byte when off* — no
stale/accidental flags found. 5 of 8 additionally state an explicit
"enable when X" criterion (`reconciliation_enabled`, `require_corroboration`,
`structural_capability_confirmation.enabled`, `broadened_toggle_detection.enabled`,
and — trivially — `functional_outcome.enabled` itself, already on). Three
(`accessories.camera_alignment_enabled`, `generic_capability_confirmation.enabled`,
`slider_interaction_confirmation.enabled`) explain the mechanism and the
off-by-default rationale but not a specific trigger for turning them on.
`camera_alignment_enabled` is the most notable of the three: its comment
documents live instrumentation from 2026-07-19/20 (this campaign) that
*confirmed the feature works correctly end-to-end* — see
`project_accessories_camera_alignment.md` — with no stated remaining
blocker, which reads more like a validated capability awaiting an explicit
enable decision than a flag deliberately held back pending further
engineering work. Reported for the record, not as a defect — turning any of
these on is a product decision, not a bug fix.

---

## Areas audited with no production issue found

- **Universal Discovery core** (`discovery/dom_scanner.py`,
  `region_segmenter.py`, `framework_detector.py`, `feature_vocabulary.py`,
  `generic_variant_scanner.py`, `generic_feature_scanner.py`,
  `behavioral_probe.py`, `capability_engine.py`, `blueprint.py`,
  `component_classifier.py`) — no TODO/FIXME/debug code; the only
  manufacturer-shaped strings are the already-frozen, ratchet-tracked ones.
- **Variant Validation** (`plugins/validators/variants.py`) — clean,
  delegates entirely to whichever picker the adapter/generic layer chose.
- **Color Validation** (`plugins/validators/colors.py`) — clean; the
  three-signal state-loss guard (engine getter → DOM attribute → display
  text) is intact and consistent with its own docstring.
- **View Validation** (`plugins/validators/views.py`) — clean; the
  page's own `validate_all_views()` is deliberately unused by the plugin
  (re-orchestrated from outside for FOVE capture) but remains directly
  tested (`tests/unit/test_views_fove_integration.py`) as the frozen
  reference behavior — not accidental dead code.
- **Door / Lights / Windows / ORVM / Wheels / Hotspots Validation** —
  architecturally, these are not separate modules; all six are the same
  generically-dispatched `TogglePlugin` (`plugins/validators/toggles.py`),
  which is exactly the intended Universal-Discovery design (one data-driven
  dispatch table, not per-manufacturer-feature code). No issues found in the
  plugin itself, including its guided-tour stepping and multi-channel
  fallback paths.
- **Rear Seat Validation** — likewise not a separate module; it is the
  `seat_switch` transition inside `InteriorPlugin`/`InteriorPage` (see
  Finding 4 for the one cosmetic issue found there).
- **Compare Validation** (`plugins/validators/compare.py`,
  `pages/compare_page.py`) — already resolved this campaign (see
  `project_compare_video_architecture.md`): per-variant execution, video
  checks inside the same pass, circular-next companion selection, 19/19 and
  57/57 live-validated checks. Only the cosmetic module-tag outlier
  (Finding 10) surfaced on re-audit.
- **Compare Video Validation** — not a separate capability; confirmed (again)
  there is no standalone "Compare Video" anywhere in the codebase.
- **Runtime API** (`plugins/validators/runtime_api.py`,
  `plugins/validators/one3d_api.py`, `discovery/runtime_api/*`) — the
  vendor-neutral/legacy split is intentional and correctly gated (legacy
  `one3d_api` only reachable via a restored pre-Phase-3 Learning Mode cache,
  re-validated against the live blueprint before running).
- **Logging** (`utils/logger.py`) — clean; the old "GrandVitara" default
  logger name (flagged in the pre-refactor report) has already been fixed to
  `"UCIP"`.
- **Reporting modules themselves** (`reports/self_evaluation.py`,
  `reports/unknown_components.py`, `reports/html_reporter.py`,
  `reports/json_reporter.py`) — no dead code, no debug leftovers, careful
  degrade-gracefully handling throughout. They correctly compute coverage
  and quality metrics from whatever `checks`/`status` data they're handed —
  their output is only as trustworthy as that upstream data, which is where
  Finding 1 actually lives (not in these modules).
- **Settings / Config plumbing** (`config/settings.py`) — thread-safe
  singleton, no stale logic (only the cosmetic "MCAP v2" header, Finding 7).
- **SmartWait's actual wait primitives** (`utils/waits.py`) — no findings;
  used consistently and correctly by every caller checked this audit.
- **Tests** — 945 tests collected across 74 files; full suite passes
  (exit 0) with the one known, long-standing pre-existing skip, reconfirmed
  fresh this session. `tests/regression/test_manufacturer_ratchet.py`'s
  11-file frozen violation list is an exact match against a live re-run of
  its own forbidden-pattern scan — no new violations, no stale entries.
- **No TODO/FIXME/HACK/XXX markers, no `pdb.set_trace()`/`breakpoint()`, no
  `if True:`/`if False:` debug branches, no commented-out code blocks**
  anywhere in the repository.

---

## Addendum — Finding 13, discovered during Phase 3 (not Phase 1)

**13 | Runtime API test generator FAILed on all 3 variants (getModel timeout, high-arity toggles, batch-op toggle) | Runtime API | CRITICAL — FIXED**

The first fresh, full (non-`--debug`, no variant truncation) 3-variant
production run this campaign surfaced a 100%-reproducible failure:
`runtime_api` FAILed on Alpha, Zeta, and Delta alike, every time for
exactly the same 3 methods (out of ~46 checked). Every other module (22 of
23, ×3 variants = 66 module-executions) passed cleanly — this was an
isolated, single-module issue, not a systemic regression.

Three distinct root causes, classified per CLAUDE.md's taxonomy as a
**Runtime API limitation** (the generic test generator's own invocation
strategy, never a site defect):

1. `getModel` — a known slow/hanging getter (already excluded from
   `discovery/verification.py`'s FOVE capture path via a 2026-07-19
   session-level health check) that the *separate* runtime-API test
   generator never consulted — genuine ChromeDriver script-timeout.
2. `toggleAnimation`/`toggleMove`/`toggleRotation` — low-level,
   parameterized 3D primitives (7-10 declared parameters), called
   generically with the wrong arity and reported as a false "no observable
   effect" FAIL.
3. `toggleAnimationList` — a batch operation (iterates an array argument
   internally) that throws when called with no/synthetic argument.

**Fixed, in `discovery/runtime_api/test_generator.py` only** (no frozen
MSIL code touched): reuse the existing getter-health-check signal;
introspect real declared arity (`Function.length`) before calling a
toggle-shaped method, SKIP above a live-evidence-derived threshold; and
distinguish "the call itself threw" from "the call ran but produced no
observable evidence" — only the former reclassifies to SKIP, the latter
correctly stays FAIL for a genuinely broken toggle.

**A regression was caught and corrected within this same fix**: the first
arity threshold (1) was too strict and turned 6 genuinely-working toggles
(doors/lights/orvm/sunroof/wheel/window — all declare 2 parameters: state
+ an optional completion callback) into false SKIPs. Caught via live
re-verification before being considered done; raised to 2 based on the
real site's own clean 2-vs-7-10 gap, all 6 confirmed restored to PASS.

**Verified**: 7 new unit tests (24 total in
`tests/unit/test_runtime_api_generator.py`), full regression 955 tests
exit 0, three successive live re-runs against the real production site —
the last showing **0 FAIL checks remaining**, with every real toggle
independently reconfirmed PASS via genuine `state_getter`/`api_state`
evidence. Full detail: `project_runtime_api_generator_false_fails_fix.md`
memory.

## What this means for the Phase 3 "Production Ready?" question

Finding 1 (Accessories false-PASS-immune status) was the one result of this
audit that bore directly on an honest YES/NO production-freeze verdict —
everything else is cosmetic, informational, or genuinely inert dead code.
It has been fixed and verified (see Finding 1's STATUS block above) before
proceeding to Phase 3, so Phase 3's live production verification now runs
against a reporting path that can actually surface a real accessory
failure as FAIL, rather than one already known capable of masking it.

Remaining findings (2, 5, 6 as actionable cleanups; 3, 4, 7-12 as
documentation/cosmetic/informational notes) are not blockers for the
freeze decision — none of them can produce a false PASS or a false FAIL,
only clutter, drift risk, or reporting cosmetics. They are carried forward
into the Final Release Report as named, evidenced known limitations rather
than resolved in this pass, consistent with the user's explicit scope
("do not implement new features" — Finding 1 was the one exception,
approved explicitly because it was a correctness defect already in
production, not a feature).
