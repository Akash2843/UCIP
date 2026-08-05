# UCIP Phase 7 — Documentation & Production Freeze — Proposal

**Status: Architecture approved 2026-07-25, including all 3 decisions in
§11. Awaiting final go-ahead to begin implementation.** Filename
deliberately avoids `PHASE_7_REPORT.md`-style naming already used by the
older, unrelated 2026-07-02/03 audit track (see §0.2).

Unlike Phases 3-6, this is not a build phase — it is an audit-and-freeze
phase. The proposal below is grounded in an actual recon pass over the
repository (not assumption), covering the 14 areas you named, organized so
"Production Readiness Review" is the culminating verdict this phase
produces and "Long-Term Maintenance Recommendations" is its forward-looking
output — not two more independent audits alongside the other twelve.

## 0. Motivating findings from this session's recon

Three facts materially change what this phase needs to do — none are
hypothetical, all confirmed against the actual repository:

**0.1 — There is no version control.** No `.git` directory exists anywhere
in the project. Zero commit history, zero tags, zero blame trail. Every
phase closure to date (Phases 1-6) has been tracked entirely through
hand-written docs and this assistant's memory, not through a VCS. This
directly affects three of your named areas: **versioning strategy**
(nothing to tag), **packaging/release checklist** (no release artifact
history), and **final regression plan** (no commit to diff against — the
only "before/after" comparisons possible are the ones already captured in
docs, e.g. "1130 tests before, 1187 after"). This is the single most
consequential open decision in this proposal — see §11.1.

**0.2 — Documentation has a real, already-self-diagnosed authority
conflict.** 27 files exist in `docs/`. Multiple of them independently
describe themselves as "the current, authoritative snapshot"
(`PROJECT_STATUS_FINAL.md`, `PRODUCTION_DOCUMENTATION.md`, several WebGL
docs all claim this). Two entirely separate "Phase 5"/"Phase 6" numbering
tracks exist and collide: the 2026-07-02/03 v3 audit track
(`PHASE_5_REPORT.md` = Durable Selectors + Learning Mode Repair,
`PHASE_6_REPORT.md` = Runtime & Hygiene — both still describe **live,
un-removed code**, unlike the Mobile Device Layer which really was fully
removed) and the 2026-07-24/25 AI-Assisted/RCA track (this session's own
`HISTORICAL_INTELLIGENCE_ARCHITECTURE.md` = Phase 5,
`FINAL_REPORTING_INTEGRATION_PROPOSAL.md` = Phase 6). This is not a
hypothetical documentation-hygiene concern — it is a concrete, present
navigational hazard for anyone (human or a future agent session) trying
to find "the truth" about this project's current state.

**0.3 — No packaging, no pinned Python-version enforcement, one
already-documented config-access inconsistency.** No `setup.py`/
`pyproject.toml`/`LICENSE`; `requirements.txt` pins most dependencies but
leaves `customtkinter` and the pytest toolchain as open floors (`>=`);
Python 3.13+ is stated only in a `requirements.txt` comment, nowhere
enforced. `config/settings.py` exposes ~35 typed properties, but two
whole config sections (`flight_recorder.*`, `discovery.*`) are read at 12+
call sites via raw dotted-string `Settings().get("flight_recorder.enabled",
...)` instead of a dedicated property — an inconsistency in the
config-access pattern the project otherwise establishes, and a concrete
item for the configuration audit, not a hypothetical one.

Everything else checked (dependency list, dead-code markers, security
surface, entry points) came back clean or unremarkable — reported
honestly as such in the relevant section below rather than manufactured
into findings that aren't there.

## 1. Objectives

- Produce one authoritative, current Production Readiness verdict for
  UCIP as a whole — built from evidence gathered across the 12 dimensional
  audits below, not asserted from memory.
- Resolve the documentation-authority conflict in §0.2: one designated
  current-status document, every other doc clearly labeled by what era/
  status it actually represents (historical record vs. still-relevant
  reference) — without deleting any of them; they are valuable evidence,
  not clutter.
- Decide and close the versioning/packaging/VCS gap in §0.1/§0.3
  deliberately, not by default inertia.
- Produce a Long-Term Maintenance recommendation set — the one deliverable
  that looks forward past this freeze point, not backward at it.

## 2. Scope

**In scope:** all 14 areas you named, each defined precisely for this
project in §3 below (methodology + deliverable, not yet the audit itself).

**Out of scope:**
- Any change to engine logic (AI-Assisted, FOVE, RCA, Historical
  Intelligence, Reporting) — this phase audits and documents, it does not
  redesign anything Phases 3-6 already closed.
- Any change to the frozen MSIL/NEXA implementation (per `CLAUDE.md`'s
  standing rule — this phase extends the SAME discipline to the Universal
  Engine layers, it does not touch what's already frozen).
- New feature development of any kind.
- The broader GUI redesign named in `CLAUDE.md` (separate, already-flagged
  initiative).

## 3. The 12 dimensional audits (Production Readiness's evidence base)

Grouped for readability; execution order proposed in §9.

### Code & Architecture

**Architecture consistency audit.** Does the code actually match what the
docs claim? Concretely: verify the pipeline `Execution → Validation →
FOVE → AI-Assisted → RCA → Historical Intelligence → Reporting` is wired
exactly that way in `gui/app.py`/`launcher.py` (Phase 6 already gives this
strong evidence via `_compute_report_sections()`'s explicit ordering) —
**this audit's own first finding, reported in §12, is that this exact
order had been mis-stated as "AI-Assisted → FOVE" since `docs/RCA_
ARCHITECTURE_PROPOSAL.md`'s Phase 4 write-up, silently copied forward and
repeated verbally across every later phase approval, including this
proposal's own first draft, before being caught here**;
verify `CLAUDE.md`'s stated rules (MSIL frozen, Universal-only
improvements, never assume DOM/selectors) are still honored by a spot
sample of recent changes; verify no phase silently reintroduced a
manufacturer-specific assumption into a universal layer. Deliverable: a
short pass/fail statement per stated architectural rule, with evidence
citations, not a rewrite.

**Public API review.** The real "public API" here is not a `pip`-installed
package surface (there isn't one) — it's `plugins/registry.py` and
`adapters/registry.py`, the two extension points a future manufacturer
adapter or validator plugin would use. Both are currently documented only
via their own module docstrings, with no dedicated reference doc.
Deliverable: confirm the registration contract is stable and correctly
described, and decide whether it deserves a short dedicated `docs/
PLUGIN_AND_ADAPTER_API.md` (recommended — a real gap, not a stretch) or
stays docstring-only.

**Code quality review + dead code detection** (combined — same pass).
Recon found zero `TODO`/`FIXME`/`XXX` markers and no large commented-out
blocks already — a genuinely clean baseline, not something this audit
needs to manufacture findings for. Deliverable: run a proper tool pass
(e.g. `vulture` for dead code, `flake8`/`ruff` for style — both already
referenced as commented-out dev dependencies in `requirements.txt`) rather
than relying on the manual grep this proposal's own recon used, and report
honestly if it comes back clean.

### Operational Readiness

**Configuration audit.** Concrete, already-identified target: the
`flight_recorder.*`/`discovery.*` raw-dotted-string access pattern (§0.3) —
decide whether to add dedicated `Settings` properties for consistency (my
recommendation) or explicitly document why those two sections are
intentionally accessed differently. Also: confirm no config key lacks a
corresponding reader and no `Settings` property lacks a backing config key
(the `max_workers` property's own docstring already documents one past
instance of this being caught and fixed — precedent for the check, not a
new pattern).

**Dependency audit.** `requirements.txt` already pins most dependencies;
decide whether to pin the remaining floors (`customtkinter`, `pytest`,
`pytest-cov`) for reproducibility, and do a manual check for known
vulnerabilities in the pinned versions (no automated `pip-audit`/`safety`
run has been done). Confirm the "Python 3.13+" requirement is real
(recon found no active use of syntax that would strictly require it,
worth a quick double-check) and decide whether to enforce it
programmatically (a version check in `main.py`/`launcher.py`) or leave it
as documentation.

**Security review.** Recon found a clean surface: no `eval`/`exec`/
`pickle`, no `shell=True`, no credential/secret handling anywhere, no
outbound network calls beyond Selenium's own browser automation and
`urlparse`-only URL handling. Deliverable: confirm this with a proper
pass (not just grep) and report the clean result honestly — this project
does not process user credentials or PII, so this section is expected to
be short and confirmatory, not a large workstream.

**Performance review.** No formal benchmark suite or documented SLA exists
today beyond Flight Recorder's own 2000ms capture-budget note. Decide
whether Phase 7 should establish a lightweight baseline (e.g. wall-clock
time for a representative validation run, tracked going forward) or
explicitly defer performance benchmarking as a future, separately-scoped
initiative — recon suggests this project has never treated performance as
a first-class concern, so inventing an SLA now would be scope creep unless
you want one.

### Documentation & Knowledge

**Documentation audit.** The big one, per §0.2. Deliverable: (a) designate
one current-status document (update `PROJECT_STATUS_FINAL.md` to reflect
Phases 3-6, since it's the most complete existing candidate, or write one
new canonical doc if you'd rather not keep amending a doc titled "Final");
(b) add a one-line status header to every other doc in `docs/` —
"historical record, superseded by X" or "still-relevant reference" — so
the collision in §0.2 stops being a hazard, without deleting any of the
26 other files; (c) explicitly reconcile the two colliding Phase 5/6
numbering tracks by name (they already have distinct filenames — the fix
is a cross-reference note in each, not a rename).

### Release Engineering

**Versioning strategy.** Depends entirely on §11.1's decision. If git is
initialized: adopt semantic versioning starting at a clean `1.0.0` tag at
this freeze point (MSIL already production-frozen, Phases 3-6 now make
the Universal Engine layers production-stable too — a natural v1.0
boundary), plus a single `__version__`/`VERSION` source of truth read by
both `main.py` and `launcher.py`'s `--version` output (not currently a
flag — small addition). If git is not initialized: versioning is
necessarily doc-based only (a version string in `PROJECT_STATUS_FINAL.md`),
which is weaker but not nothing.

**Packaging and release checklist.** Depends on §11.2's decision on
packaging depth. At minimum (recommended regardless of the decision):
replace the ad-hoc `sys.path.insert(0, os.path.dirname(__file__))` pattern
in `main.py`/`launcher.py` with a proper `pyproject.toml` so the project
has a real, standard project root marker — this does not require
publishing anywhere or changing how it's run. Full "pip installable
library" packaging is a larger, separate decision (§11.2).

**Final regression plan.** Run the full suite one more time immediately
before any freeze declaration (currently 1187 tests, 0 failed, 0 errors, 1
pre-existing skip — expected to be unchanged by this phase, since it makes
no engine-logic changes), snapshot the result into whichever document §3's
Documentation Audit designates as canonical, and define what "frozen"
means going forward for the Universal Engine layers specifically (i.e.
does closing Phase 7 mean the SAME phased-approval discipline that's
governed Phases 3-6 now applies indefinitely to any future change, the way
`CLAUDE.md` already mandates for MSIL — my recommendation: yes, extend the
same discipline, don't relax it just because a freeze was declared).

## 4. Production Readiness Review (the synthesis, not a 13th audit)

The actual deliverable: after §3's 11 audits complete, compile their
findings into one go/no-go verdict document — using this project's own
"prefer Unclassified over fabricated conclusions" discipline, meaning any
audit area with a genuine open question gets reported as exactly that,
never smoothed into a false "all clear." Given recon already suggests most
areas will come back clean or with a small, well-defined punch list (not a
large one), I expect this to be a short, honest document, not a large one
manufactured to look thorough.

## 5. Long-Term Maintenance Recommendations (the forward-looking output)

Produced last, informed by everything above. Expected to cover, at
minimum: how future phases should be scoped and approved (continuing this
project's existing discipline, not inventing a new one); what "adding a
new manufacturer adapter" should look like given the Public API review's
findings; how Historical Intelligence's accumulating `reports/` directory
should be managed long-term (retention/pruning policy — currently no
limit exists, and 145+ reports already accumulated during Phase 5's own
research); and whether the two-track documentation numbering collision
should inform how future phases are labeled (a suggestion: stop reusing
"Phase N" as a bare number across unrelated initiatives — qualify it,
the way this session already did with distinct filenames).

## 6. Non-goals

- No engine logic changes (AI-Assisted/FOVE/RCA/Historical Intelligence/
  Reporting stay exactly as Phases 3-6 shipped them).
- No MSIL/NEXA changes.
- No GUI redesign.
- No new features.
- No deletion of any existing `docs/` file — consolidation means labeling
  authority/status, not removing history.

## 7. Explicit non-findings (reported honestly, not manufactured)

Per this project's own discipline: dead-code detection, security review,
and dependency-vulnerability spot-checks all came back clean in this
session's recon. This proposal does not invent findings to make Phase 7
look weightier than it is — the actual workstreams with real, concrete
content are §0.1 (VCS), §0.2 (documentation authority), the config-access
inconsistency in §0.3, and the packaging/versioning decisions in §11. The
rest of §3 is expected to close quickly, confirmatory rather than
corrective.

## 8. UI changes

None expected. This phase is documentation/process/infrastructure, not
code behavior.

## 9. Proposed execution order (once approved)

1. Architecture consistency audit (confirms the ground truth other audits build on)
2. Code quality review + dead code detection (tool-based, not manual grep)
3. Public API review (plugins/adapters registries)
4. Configuration audit (the flight_recorder/discovery inconsistency)
5. Dependency audit (pin remaining floors, manual vulnerability check)
6. Security review (expected short, confirmatory)
7. Performance review (decision: baseline now, or defer)
8. Documentation audit (the largest workstream — §0.2's consolidation)
9. Versioning strategy (depends on §11.1)
10. Packaging and release checklist (depends on §11.1/§11.2)
11. Final regression plan (last — snapshots the truly final state)
12. Production Readiness Review (synthesis of 1-11)
13. Long-Term Maintenance Recommendations (closing deliverable)

## 10. Verification discipline for this phase

Since this phase changes documentation/infrastructure rather than engine
behavior, "adversarial review" here means: an independent pass verifying
every claim in the Production Readiness Review is actually backed by
evidence gathered during 1-11, not asserted — and a full regression run
before and after (expected identical, since no engine code changes) to
prove the freeze didn't silently change behavior while reorganizing docs/
config/packaging around it.

## 11. Decisions (resolved 2026-07-25)

**11.1 — Initialize git: YES.** A real `.git` repository will be created
at the project root. First commit will capture the current tree as-is
(the entire pre-Phase-7 state, including all Phase 1-6 work) so history
starts from an honest, complete baseline rather than a partial snapshot.
No force-push, no history rewriting, no destructive git operations of any
kind — this is purely additive (an empty repo has nothing to lose).
Versioning (§3) proceeds with a real `1.0.0` tag once the freeze closes.

**11.2 — Packaging depth: MINIMAL.** A `pyproject.toml` will be added as a
standard project-root marker, replacing the `sys.path.insert(0, ...)`
pattern in `main.py`/`launcher.py`. No PyPI publishing, no console-script
distribution, no change to how the app is actually run (still `python
main.py` / `python launcher.py` from the project directory).

**11.3 — Documentation consolidation: RELABEL IN PLACE.** Every file
currently in `docs/` stays exactly where it is. Each gets a one-line
status header added at the top (current vs. historical-superseded-by-X);
`PROJECT_STATUS_FINAL.md` is updated to be the one designated current-status
document. No files moved, renamed, or deleted.

## 12. Architecture Consistency Audit — findings

**Real finding: the stated pipeline order had FOVE and AI-Assisted
backwards, and this has been repeated across multiple docs and
conversation turns since Phase 4.** Verified directly against
`gui/app.py`'s `_compute_report_sections()` (the one place all five
sections are actually computed, per Phase 6): `functional_outcome` is
computed and then passed INTO `AIAssessor().assess({"functional_outcome":
functional_outcome, ...})` — not the other way around. This is not
incidental: `engines/ai_assisted/anomaly_detection.py`'s
`detect_confirmed_regressions()` directly reads FOVE's
`regression_intelligence` output (`run.regression_findings`), so
AI-Assisted's own detection logic is load-bearing on FOVE having already
run. The code has been correct on this point since Phase 3. The prose
description "AI-Assisted → FOVE" first appears in `docs/RCA_
ARCHITECTURE_PROPOSAL.md`'s "Relationship with Historical Intelligence"
section (Phase 4), was then copied verbatim into `docs/
HISTORICAL_INTELLIGENCE_ARCHITECTURE.md` (Phase 5), and was repeated as a
plain conversational restatement across the Phase 5 and Phase 6 approval
exchanges — including, before this audit caught it, this very Phase 7
proposal's own first draft. All three doc instances are now corrected
(this file, `RCA_ARCHITECTURE_PROPOSAL.md`, `HISTORICAL_INTELLIGENCE_
ARCHITECTURE.md`) to state the true order: **Execution → Validation →
FOVE → AI-Assisted → RCA → Historical Intelligence → Final Reporting.**
`docs/FINAL_REPORTING_INTEGRATION_PROPOSAL.md` was checked and never
actually asserted a strict order between these two (only grouped them in
prose), so it needed no correction.

**Checked and confirmed consistent (no finding):**
- MSIL/NEXA frozen-boundary compliance: Phases 3-6 touched only
  `engines/ai_assisted/`, `engines/rca/`, `engines/historical_
  intelligence/`, `reports/*.py`, `gui/app.py`, `launcher.py`,
  `config/*` — none of `pages/*.py`, `validators/one3d_api_validator.py`,
  `adapters/*`, `runner/execution_engine.py`, or any of the 14 pre-
  existing plugins were modified. `reports/json_reporter.py` WAS modified
  in Phase 6 — this is correct, not a violation: `CLAUDE.md`'s own
  "Where improvement effort is allowed" list explicitly names Reporting as
  an allowed-to-improve Universal Engine layer; an earlier session's own
  "zero touches to ... reports/json_reporter.py" statement
  (`PROJECT_STATUS_FINAL.md`) described that session's actual scope, not a
  permanent constraint on a non-frozen file. `tests/regression/
  test_manufacturer_ratchet.py` (the frozen-violation list that "only
  shrinks") still passes, unchanged.
- No manufacturer-specific assumption was found reintroduced into any
  Universal Engine layer built in Phases 3-6 — each package's own module
  docstrings (`engines/historical_intelligence/loader.py`'s "nothing here
  hardcodes a vehicle, manufacturer, or fixed capability list" is
  representative) and a spot-check of their actual code confirm generic
  `kind`/`capability_kind` string handling throughout, never a hardcoded
  vehicle/brand name or fixed catalog.

## 13. Code Quality Review + Dead Code Detection — findings

Ran actual tools rather than manual grep, per §3's own methodology
(`flake8` for style/unused-import checks, `vulture` for dead code — both
installed for this pass; `requirements.txt` already anticipated `flake8`
as a dev dependency, commented out).

**`flake8 --select=F` (pyflakes: unused imports, undefined names, bad
f-strings) found 29 items total** — 28 unused imports, 1 f-string with no
placeholders. Cross-referenced every finding against the MSIL/NEXA frozen
boundary (`pages/*`, `validators/*`, `adapters/*`, `runner/*` — treated
conservatively as fully frozen per `CLAUDE.md`'s non-negotiable rule,
including `utils/*` since it's used by frozen code paths, even though
`utils/` isn't itself named in the frozen list):

- **12 items fixed** (unambiguously Universal Engine/GUI/Reporting —
  `config/settings.py`, `discovery/component_classifier.py`,
  `discovery/dom_scanner.py`, `discovery/one3d_prober.py`,
  `engines/ai_assisted/anomaly_detection.py`,
  `gui/pages/historical_intelligence_page.py`,
  `gui/pages/insights_page.py`, `gui/panels/console_panel.py`,
  `launcher.py`, `reports/developer_mode.py`, `reports/html_reporter.py`,
  `reports/self_evaluation.py`). All 12 are unused-import removals plus
  one f-string-without-placeholder fix in `launcher.py` — zero behavior
  change, confirmed by a full regression run before and after (1187/0/0/1,
  unchanged).
- **17 items deliberately left untouched** — inside the frozen boundary
  (`pages/*.py` ×4, `plugins/validators/views.py` — one of the 14
  MSIL-era plugins, `runner/*.py` ×3 including `runner/execution_engine.py`
  itself, `utils/*.py` ×3, `validators/*.py` ×3). Reported here for
  transparency, not silently skipped — these are genuinely dead imports,
  but touching frozen files for a trivial lint fix is exactly the kind of
  "harmless-seeming" edit `CLAUDE.md`'s boundary exists to prevent, so
  they stay as debt, not fixed.

**`vulture --min-confidence 80` (dead code) found 2 items:**
- `gui/pages/dashboard_page.py`'s `update_summary()` accepted an
  `html_report` parameter that was never referenced in the function body
  (its one call site in `gui/app.py` passed `self._last_html_report` for
  no effect). Fixed — parameter removed from both the method and its call
  site, not "completed" into a new feature (no Open-Report button was
  added; that would be scope creep beyond a dead-code cleanup). Confirmed
  via regression run.
- `pages/compare_page.py:871`, an unused local variable `num` — inside the
  frozen boundary, left untouched, reported for transparency.

**Net result (production code):** 13 real fixes applied (11 unused
imports + 1 f-string-without-placeholder + 1 dead parameter), zero
behavior change (full regression identical before/after), 18
known-and-deliberately-untouched items documented for whoever eventually
revisits the MSIL freeze itself (out of this phase's scope).

**Scope correction, found by adversarial review (post-implementation):**
this section's first pass ran both tools with `tests`/`tools` excluded
and never disclosed the exclusion — the doc's own Final Regression Plan
(§22) and Production Readiness synthesis (§23) then repeated the gap,
presenting code quality as fully accounted for when a third of the
repo's Python files had never actually been scanned. A real, fair
finding, not a nitpick — closed properly rather than patched with
wording:

- **`flake8 --select=F` on `tests/` + `tools/`**: 20 findings (18 unused
  imports, 2 unused local variables), 0 in `tools/`. `tests/` is
  unambiguously outside the MSIL/NEXA frozen boundary (confirmed by the
  same adversarial review), so all 20 were fixed the same way as the
  production-code findings — unused imports removed, the 2 unused local
  variables removed (one was a leftover fixture object, one a stray
  `world = ...` construction neither used later in its test). Full
  regression confirmed clean before and after.
- **`vulture --min-confidence 80` on `tests/` + `tools/`**: 38 findings,
  0 in `tools/`. Investigated rather than blindly applied: every single
  one is one of two legitimate, correctly-shaped patterns — (a) a
  fake/mock class method whose parameter exists only to match a REAL
  interface's call signature (e.g. `tests/conftest.py`'s `FakeDriver.
  find_element(self, by, sel)` mirrors Selenium's real `find_element(by,
  value)`; removing `by` would break every call site that calls the fake
  the same way the real driver is called), or (b) a pytest fixture
  consumed only for its side effect (`fast_verification` — an autouse
  fixture pattern, `def _fast(fast_verification): yield`, never
  referencing the value). Verified by reading the actual body of
  multiple examples of each pattern, not assumed from the finding text
  alone. **Zero of the 38 are genuine dead code; zero were "fixed"** —
  removing any of them would have broken working test doubles/fixtures,
  which is a worse outcome than the false-positive noise itself. This
  mirrors the same discipline §17's bandit review already applied to
  `try/except/pass`: a tool flagging a pattern is not the same as the
  pattern being wrong.

Updated net result: **33 real fixes applied total** (13 production +
20 test-file), full regression clean throughout, 18 production-code
items and 0 test-file items left deliberately unfixed (frozen boundary
vs. legitimate-pattern respectively) — now a genuinely complete sweep
of every Python file in the repository, not a partial one presented as
complete.

## 14. Public API Review — findings

`plugins/base.py` and `adapters/base.py` were already thoroughly
documented at the method level (extensive docstrings covering contract,
rationale, and edge cases for every method). The real, confirmed gap:
no single document walked through "how do I actually add a new plugin/
adapter" end to end — a contributor would have needed to read and
synthesize 4 files themselves. Added `docs/PLUGIN_AND_ADAPTER_API.md`:
a short, consolidated walkthrough that points to (never duplicates) the
existing docstrings and to real reference implementations already in the
codebase (`plugins/validators/*.py`, `adapters/msil_nexa_adapter.py`).
No code changes — this was a pure documentation gap.

## 15. Configuration Audit — findings

**Fixed: the flight_recorder/discovery raw-dotted-string inconsistency**
(§0.3's motivating finding). Added 6 new typed `Settings` properties
(`flight_recorder_enabled`, `flight_recorder_confidence_threshold`,
`discovery_broadened_toggle_detection_enabled`, `discovery_structural_
capability_confirmation_enabled`, `discovery_slider_interaction_
confirmation_enabled`, `discovery_generic_capability_confirmation_
enabled`). Migrated all 9 call sites outside the frozen boundary
(`discovery/component_classifier.py` ×4, `gui/panels/right_panel.py`,
`gui/pages/settings_page.py` ×2, `reports/unknown_components.py` ×2) to
use them. Left 3 call sites inside/adjacent to the frozen boundary
(`runner/browser_manager.py` ×2, `utils/logger.py`) reading the raw key
directly, matching the same conservative reasoning §13 already applied.

**Adversarial note on this section's own execution:** while writing the
migration, an early draft of the new properties' doc-comment in
`config/settings.py` literally contained the string "MSIL/NEXA" —
`config/` is one of `tests/regression/test_manufacturer_ratchet.py`'s
scanned universal-layer directories, so this immediately (and correctly)
failed `test_no_new_manufacturer_strings_in_universal_layers`. Caught by
the very test this phase's own architecture-consistency audit had just
finished verifying still passes, and fixed before commit (reworded to
"frozen manufacturer-adapter boundary") — a real, live demonstration that
the ratchet test works exactly as designed, not just a theoretical
safeguard.

**Orphaned-key cross-check** (every `config.json` leaf key vs. every
consumer in the codebase; every `Settings` property vs. its backing key):
- `performance_logging.network_timing` — defined, zero consumers
  anywhere, no documented future intent. Removed from `config.json`.
- `flight_recorder.trigger.capture_all_in_developer_mode` — defined, zero
  consumers today, but explicitly documented in `docs/
  FLIGHT_RECORDER_DESIGN.md` as a planned-but-not-yet-implemented
  feature. Kept — this is a reserved placeholder, not stale debt; removing
  it would contradict the design doc's own reference to it.
- No `Settings` property was found reading a key that doesn't exist in
  `config.json` — the property-to-key mapping is fully consistent
  otherwise.
- One minor, non-urgent discrepancy noted for awareness, not fixed this
  pass: `accessories_camera_alignment_enabled`'s Python-side fallback
  default is `False`, while `config.json` actually sets it `true` — the
  key exists and is read correctly today, so behavior is unaffected; this
  would only matter if the key were ever deleted from `config.json`,
  at which point behavior would silently flip from enabled to disabled.

Full regression after all configuration-audit changes: 1187 tests, 0
failed, 0 errors, 1 pre-existing skip (unchanged).

## 16. Dependency Audit — findings

**Real finding: two declared dependencies are entirely unused.** `Jinja2`
and `MarkupSafe` were listed under a "HTML Report Templating" comment in
`requirements.txt`, but `reports/html_reporter.py` builds HTML via plain
f-strings — grepped the whole codebase for `jinja2`/`markupsafe`
(case-insensitive): zero imports, zero references, anywhere. Removed both
from `requirements.txt`. Smaller install footprint, smaller attack
surface, for a dependency that was never actually loaded.

**Pinned the three remaining open floors** to their currently-installed,
working versions: `customtkinter>=5.2.2` → `==6.0.0`,
`pytest>=8.3.3` → `==9.1.1`, `pytest-cov>=7.0.0` → `==7.1.0`. Every
dependency in `requirements.txt` is now exactly pinned — reproducible
installs, no more "whatever floor happens to resolve today."

**Vulnerability scan: clean.** Installed and ran `pip-audit -r
requirements.txt` (a real tool pass, not a manual/guessed check) —
**"No known vulnerabilities found"** across every pinned dependency.

**Dev tooling used for this phase's own audits** (`flake8`, `vulture`,
`pip-audit`) added to `requirements.txt`'s existing commented-out
dev-only section for reproducibility, matching the file's own established
convention (`flake8`/`black` were already there, commented out).

Full regression after all dependency changes: 1187 tests, 0 failed, 0
errors, 1 pre-existing skip (unchanged — pinning already-installed
versions and removing an unused, never-imported dependency cannot affect
runtime behavior).

## 17. Security Review — findings

Ran a real tool (`bandit`, the standard Python security linter) rather
than relying solely on the grep-based recon from §0. **66 findings, all
Low severity, zero Medium, zero High.** Broken down by rule:

- **56 of 66** (`B110 try_except_pass` ×45, `B112 try_except_continue`
  ×11) are this codebase's own consistent, deliberate "never raises"
  defensive pattern, used throughout every engine (RCA/AI-Assisted/FOVE/
  Historical Intelligence/Reporting all explicitly document this
  discipline in their own module docstrings). Not a finding — Bandit
  flags the pattern generically without the context that it's
  intentional here.
- **4 of 66** (`B105 hardcoded_password_string`) are false positives from
  `validators/base_validator.py`'s `Status` enum (`PASS = "PASS"`,
  `FAIL = "FAIL"`) — a test-verdict enum, not a credential. Bandit's
  heuristic (a variable named in a way that resembles "password") has no
  actual password/secret involved.
- **6 of 66** (`B404`/`B606`/`B607`/`B603`, all in `gui/app.py`'s
  `_open_path()`) flag the `subprocess.Popen(["open"/"xdg-open", str(path)])`
  calls used to open a report/log file with the OS's default handler.
  Reviewed: `path` is always an internally-generated or GUI-selected local
  filesystem path (a report this app itself wrote, a configured reports/
  logs directory, a file picked from an already-populated list) — never
  raw external input. Correctly Low severity; no code change warranted.

**Confirms and extends §0's original recon**, which already found: no
`eval`/`exec`/`pickle` anywhere, no `shell=True` anywhere, no credential/
API-key/secret handling anywhere in code or `config.json`, no outbound
network calls beyond Selenium's own browser automation and `urlparse`-only
URL parsing. This project does not process user credentials or PII —
**zero code changes made in this section; the security surface was
already clean, confirmed now by a real tool pass, not just grep.**

## 18. Performance Review — decision and findings

**Decision: defer establishing a formal benchmark suite/SLA.** Confirmed
via recon: this project has never treated performance as a first-class
concern — no existing benchmark suite, no documented SLA beyond Flight
Recorder's own 2000ms capture-budget note. Inventing a formal performance
target now, with no prior baseline to justify a specific number, would be
scope creep beyond what a documentation/freeze phase calls for, and risks
setting an arbitrary threshold nobody asked for.

**What was captured instead, as a lightweight, honest data point (not a
benchmark suite):** the full regression suite's own wall-clock time,
recorded consistently across every Phase 7 workstream's re-run in this
session: **~113 seconds for 1187 tests**, stable across roughly a dozen
consecutive full runs during this phase (each audit step re-ran the full
suite to confirm no regression). This is not a performance SLA — it's a
recorded fact useful as a future point of comparison if test-suite runtime
ever becomes a concern worth investigating.

**Recommendation for whoever revisits this:** if/when performance
becomes a real concern (a specific slow validation run, a specific slow
test), profile that specific case rather than building a general
benchmark harness speculatively — consistent with this project's own
"don't design for hypothetical future requirements" discipline.

## 19. Documentation Audit — findings

Per the approved decision (§11.3: relabel in place, not reorganize).
Applied a one-line `**Status:**` header to all 27 previously-unlabeled
`docs/*.md` files (4 — this document, `docs/FINAL_REPORTING_INTEGRATION_
PROPOSAL.md`, `docs/HISTORICAL_INTELLIGENCE_ARCHITECTURE.md`, `docs/
PLUGIN_AND_ADAPTER_API.md` — already carried an explicit, accurate status
and were left as-is). Each header states current-vs-historical status and
points to `docs/PROJECT_STATUS_FINAL.md` for current status where
relevant. No files moved, renamed, or deleted — zero risk to the several
existing relative-path cross-references between docs.

**Explicitly resolved the known collision from §0.2**: `docs/
PHASE_5_REPORT.md` and `docs/PHASE_6_REPORT.md` (the 2026-07-02/03 v3
audit track) now each carry an explicit note distinguishing them from
`docs/HISTORICAL_INTELLIGENCE_ARCHITECTURE.md` (Phase 5) and `docs/
FINAL_REPORTING_INTEGRATION_PROPOSAL.md` (Phase 6) — the unrelated,
later 2026-07-24/25 track. Both trace back to each other by filename in
their new headers, so a reader landing on either can find the other.

**Designated `docs/PROJECT_STATUS_FINAL.md` the one canonical
current-status document**, per §11.3. Updated its own content (not just a
label) to record: Phases 3-6 completing since its original 2026-07-21/22
writing, Phase 7's own infrastructure changes (git init, packaging,
versioning), and its own roadmap table extended with a Phase 7 entry
(§9 in that document).

**One judgment call worth surfacing:** several status labels (particularly
the WebGL investigation docs — `WEBGL_COMPATIBILITY_REPORT.md`, `WEBGL_
TIMEOUT_ANALYSIS.md`, `WEBGL_INTEGRATION_PLAN.md`, `WEBGL_PHASE3_
RECOMMENDATION.md`) were labeled "historical, background for the shipped
layer" based on their names, dates, and the recon summary from §0 rather
than a full line-by-line reading of each file's content — an honest
limitation given 27 files in one pass. If any of these turns out to still
contain load-bearing, non-superseded detail, the fix is a one-line label
edit, not a structural change; flagged here rather than silently assumed
correct.

Full regression after the documentation audit: 1187 tests, 0 failed, 0
errors, 1 pre-existing skip (unchanged — documentation-only change).

## 20. Versioning Strategy — implementation

Added `config/version.py` as the single source of truth:
`__version__ = "1.0.0"`. Semantic versioning starting at a clean `1.0.0`
tag for this freeze point — MSIL/NEXA already frozen since before this
session, and Phases 3-6 now make the Universal Engine layers Production
Stable too, a natural v1.0 boundary.

Wired into every place a version string is useful: `main.py --version`
and `launcher.py --version` (a real `argparse` `action="version"` flag,
not just documentation) both print `UCIP 1.0.0`; the GUI's window title
now shows the real version (`gui/app.py`'s `self.title(...)`, previously
a hardcoded string with no version at all); `pyproject.toml` resolves its
own `version` field dynamically from this same file
(`[tool.setuptools.dynamic] version = {attr = "config.version.__version__"}`)
so there is exactly one place to bump it.

**A real self-inflicted bug caught during this exact section:** the first
draft of `config/version.py`'s own docstring wrote "MSIL/NEXA frozen" —
`config/` is a scanned universal-layer directory, so this immediately (and
correctly) failed the manufacturer ratchet test a second time this phase
(see §15's first occurrence of the same mistake). Fixed before commit,
full regression confirmed clean afterward. Two occurrences of the exact
same self-inflicted mistake in one phase is itself a signal — noted in
§24 (Long-Term Maintenance Recommendations) as a process improvement
worth adopting going forward.

## 21. Packaging — implementation

Added `pyproject.toml`: a valid, minimal project descriptor (`[build-
system]` using `setuptools`, `[project]` metadata, dynamic `version`
sourced from `config/version.py`, dynamic `dependencies` sourced from
`requirements.txt` so there's no duplicated dependency list to drift).
No `[project.scripts]` entry points, no PyPI publishing metadata — matches
the approved "minimal" decision (§11.2) exactly.

**Deliberate deviation from the proposal's literal wording, caught during
implementation, not silently done:** §3's original text said this would
"replace" `main.py`/`launcher.py`'s `sys.path.insert(0, ...)` bootstrap.
On implementation, this turned out to be wrong: `pyproject.toml` existing
on disk does not put the project root on `sys.path` unless the package is
actually `pip install`-ed (editable or otherwise) — and the approved
"minimal" packaging decision explicitly keeps this project run-from-source
(`python main.py` / `python launcher.py`), not installed. Removing the
bootstrap would have broken the app for exactly the way it's actually
used. `pyproject.toml` was added as a *complementary* project-root marker
(IDE recognition, standard tooling discovery, an optional `pip install
-e .` path for anyone who wants one) — the bootstrap itself is
intentionally untouched.

Validated: TOML syntax parses correctly (`tomllib.load`); the dynamic
`version` attribute path resolves correctly when imported the same way
`setuptools` resolves it. Did not perform an actual `pip install` (editable
or otherwise) — that would modify the local Python environment beyond
what "a project-root marker" requires and wasn't part of the approved
scope.

Full regression after both sections: 1187 tests, 0 failed, 0 errors, 1
pre-existing skip (unchanged).

## 22. Final Regression Plan — execution and results

With no prior git history to diff against (§0.1), "final regression" here
means: one last full-suite run plus a combined tool sweep, after every
other Phase 7 workstream closed, snapshotted into this document as the
frozen baseline.

**Full suite:** `python -m pytest -q` — **1187 tests, 0 failed, 0 errors,
1 pre-existing skip, 113.19s.** Identical to every intermediate run
throughout this phase (each of §12-§21 re-ran the full suite after its own
changes) — genuinely zero regressions introduced across the entire phase,
not just at the end.

**Combined tool sweep, corrected scope** (§13's post-adversarial-review
correction — this is the genuinely complete version, covering every
Python file in the repository, not the initially-narrower one): `flake8
--select=F` across the entire repo — 0 findings outside the 18
deliberately-untouched, documented-frozen items. `vulture
--min-confidence 80` across the entire repo — 0 genuine findings outside
the frozen boundary; the 38 `tests/`/`tools/` findings are confirmed
legitimate false positives (mock-interface parameters, pytest fixture
injection), not fixed, not silently ignored either. `tests/regression/
test_manufacturer_ratchet.py` — 2/2 passed (the exact test that caught
this phase's own two self-inflicted "MSIL/NEXA in a scanned directory"
mistakes, now clean).

**What "frozen" means going forward:** per this phase's own
recommendation (and consistent with `CLAUDE.md`'s existing MSIL/NEXA
rule, which this doesn't relax or supersede) — the same phased,
audit-driven discipline that has governed every phase since Phase 3
continues to apply indefinitely. Declaring this freeze point does not
mean future changes get looser review; it means this specific, verified
state is the durable baseline everything after it is measured against —
now with an actual git history to measure it against, for the first time.

## 23. Production Readiness Review — synthesis

Per §4's own design, this is a synthesis of §12-21, not an independent
13th audit. Reporting each area's real, evidence-backed status honestly —
some areas found real, fixed issues; several came back clean, and are
reported as such rather than padded with invented findings.

| Area | Verdict | Evidence |
|---|---|---|
| Architecture consistency | **Fixed a real, propagating doc error** | §12 — FOVE/AI-Assisted pipeline order corrected in 3 docs |
| Code quality / dead code | **33 real fixes** (13 production + 20 test-file, after scope correction), rest documented-untouched/confirmed-false-positive | §13 |
| Public API | **Gap closed** | §14 — `docs/PLUGIN_AND_ADAPTER_API.md` added |
| Configuration | **Fixed a real inconsistency + 1 orphaned key removed** | §15 |
| Dependencies | **2 unused removed, all floors pinned, 0 vulnerabilities** | §16 |
| Security | **Clean** (66 Low findings, all false-positive/reviewed-safe) | §17 |
| Performance | **Deferred deliberately**, reference timing recorded | §18 |
| Documentation | **31 files relabeled, 1 canonical doc designated** | §19 |
| Versioning | **Implemented** — `1.0.0`, single source of truth | §20 |
| Packaging | **Implemented** — minimal `pyproject.toml` | §21 |
| Final regression | **Clean** — 1187/0/0/1, unchanged throughout | §22 |

**Overall verdict: production-ready for this freeze point.** No blocking
issues found in any of the 11 dimensional audits. The two most
consequential structural gaps this phase closed were not on the original
14-item list as *stated* but were the load-bearing prerequisites several
items depended on: zero version control (§0.1, now resolved) and a
genuine, propagating architecture-documentation error (§12, now
corrected in every doc that had it).

**A third gap — this section's own claim of completeness — was itself
caught and corrected**, not just the underlying code quality scope: an
independent adversarial review (post-implementation, see §25) found that
§13's original code-quality/dead-code pass silently excluded `tests/`
and `tools/` from its tool scan without disclosing the exclusion, and
this synthesis table's first draft repeated that gap by presenting code
quality as fully accounted for. Closed properly in §13's own correction
(20 more real fixes applied, 38 more findings investigated and confirmed
as legitimate false positives, not dead code) rather than by softening
this table's wording. Recorded here deliberately, not smoothed over —
the review process finding a real gap in the review process itself is
exactly the "prefer Unclassified/evidence over a fabricated verdict"
discipline working as intended, one level up.

**Explicitly not claimed:** this review does not claim the codebase is
bug-free, feature-complete, or that MSIL/NEXA itself was re-audited (it
remains frozen and out of scope, per `CLAUDE.md`). It claims exactly what
§12-22's evidence supports — nothing more, per this project's own
"prefer Unclassified over fabricated conclusions" discipline.

## 24. Long-Term Maintenance Recommendations

1. **Continue the phased-approval discipline unchanged.** This freeze
   does not loosen review standards going forward — every future change
   still goes through Analyze → Design → Implement → Regression → Document
   → Approve, the same discipline that has held for Phases 3-7.
2. **When adding a new manufacturer adapter or validation plugin**, start
   from `docs/PLUGIN_AND_ADAPTER_API.md` — it exists specifically so this
   doesn't require re-deriving the contract from 4 source files each time.
3. **`reports_dir`/`logs/`/`cache/`/`ai_assessments/`/etc. have no
   retention or pruning policy.** 145+ report files and 859 log files had
   already accumulated before this phase even started (§0's recon). None
   of this is tracked in git (§'s .gitignore), so it grows unboundedly on
   disk. Recommend a simple age-based or count-based pruning pass — not
   built in this phase (would be a new feature, out of scope for an audit
   phase), but flagged here as a concrete, bounded next task.
4. **Don't write "MSIL"/"NEXA" in comments inside scanned universal-layer
   directories** (`discovery/`, `runner/`, `plugins/`, `validators/`,
   `utils/`, `config/`, `reports/`) — even in prose explaining the frozen
   boundary itself. This phase's own work tripped `tests/regression/
   test_manufacturer_ratchet.py` twice (§15, §20) for exactly this reason.
   The test did its job both times; the lesson is to write "the frozen
   manufacturer-adapter boundary" or similar in those directories, and
   save literal manufacturer names for `docs/`, `adapters/`, or `pages/`.
5. **Two colliding "Phase N" documentation numbering tracks now exist**
   (§0.2). Recommend future phases use a qualified label (e.g. this
   session already did: "Historical Intelligence," "Final Reporting
   Integration," not bare "Phase 5"/"Phase 6") rather than reusing bare
   phase numbers across unrelated initiatives.
6. **Version control now exists — use it going forward** the way it was
   used throughout this phase: one commit per logical unit of work, a
   clear message explaining what and why, never force-pushed or rewritten
   history. The `1.0.0` tag marks this freeze point; future releases
   should follow standard semver (patch for fixes, minor for additive
   phases, major for anything that breaks the frozen MSIL/NEXA contract —
   which should never happen).
7. **`accessories_camera_alignment_enabled`'s Python-side default (`False`)
   disagrees with `config.json`'s actual value (`true`)** (§15, minor,
   not fixed this pass since the key is present and read correctly today).
   Worth reconciling next time that file is touched, so a future key
   deletion doesn't silently flip behavior.
8. **Performance was deliberately deferred (§18), not solved.** If a real
   performance concern ever arises, profile that specific case rather than
   building a speculative general benchmark suite retroactively.
9. **When running a tool-based audit (linter, dead-code detector, security
   scanner) across "the codebase," state the exact scope explicitly in the
   write-up** — which directories were included, which were excluded, and
   why — rather than letting an implicit `--exclude` flag go undocumented.
   §13's own first pass silently excluded `tests/`/`tools/` from its
   flake8/vulture run; an adversarial review caught it (§25), but the
   fix would have been unnecessary if the original scope had simply been
   stated up front. Applies to any future audit pass, not just this one.

## 25. Adversarial Verification (post-implementation)

An independent subagent reviewed this phase's actual committed work —
not the proposal doc's own narration of itself — by reading `docs/
PHASE_7_DOCUMENTATION_AND_PRODUCTION_FREEZE_PROPOSAL.md` in full, cross-
checking specific claims against `git log --stat` and the real current
file contents, and re-running the tools this phase used (`pytest`,
`flake8`, `vulture`, `bandit`) independently rather than trusting prior
output.

**One real, verified finding**, already folded into this document rather
than left as a separate errata list: §13's code-quality/dead-code scan
silently excluded `tests/`/`tools/` without disclosing it, and §22/§23
repeated the gap by presenting code quality as fully accounted for.
Closed: 20 additional real fixes applied in `tests/` (`tools/` was
already clean), 38 additional `vulture` findings investigated and
confirmed as legitimate false positives (mock-interface parameters,
pytest fixture injection) rather than blindly "fixed" in a way that would
have broken working test doubles. §13, §22, and §23 above reflect the
corrected, complete scope.

**Everything else checked out**, independently re-derived rather than
taken on faith: the MSIL/NEXA frozen boundary was genuinely never touched
by any Phase 7 commit (`git log --all --stat` across `pages/`,
`validators/`, `runner/`, `adapters/`, `plugins/validators/`); the two
self-reported "MSIL/NEXA leaked into a scanned directory" incidents never
actually landed in git history (caught and fixed before commit, as
claimed); all 6 new `Settings` properties and their 9 migrated call sites
match the doc exactly; the orphaned-config-key removal is real and
nothing else references the removed key; `pyproject.toml` is valid TOML
with no distribution-oriented metadata; both `--version` flags actually
work; the `sys.path.insert` bootstrap is genuinely untouched in both
entry points; nothing generated (reports, logs, `__pycache__`, the FOVE
baseline `.jsonl` files, local Claude Code settings) ended up tracked in
git; and a spot-check of 5 relabeled `docs/*.md` files found clean
header insertion with no content corruption.

Full regression after applying this section's fix: 1187 tests, 0 failed,
0 errors, 1 pre-existing skip (unchanged from every prior checkpoint in
this phase).
