# UCIP Final Reporting Integration — Architecture Proposal (Phase 6)

**Status: CLOSED, Production Stable, 2026-07-25.** Architecture approved
(including all 3 open decisions in §11) → adversarially self-reviewed
before implementation (§12, one structural weakness found and designed
out) → implemented → standalone-verified → integration-tested →
adversarially reviewed again post-implementation (§13, no production
bugs found; one test-coverage gap found and fixed) → full regression
clean. See §13 for the full implementation record.

This proposal follows the same process as `docs/RCA_ARCHITECTURE_PROPOSAL.md`:
architecture first, self-checked against current code (not assumption),
presented for review, implemented only after explicit approval.

## 0. Motivating findings from this session's research

Before proposing scope, the current reporting call paths were traced
end-to-end against the real code (not memory/assumption), per this
project's "prefer evidence over assumption" discipline. Two concrete,
file/line-cited facts emerged that directly motivate this phase:

**Finding A — the standalone HTML report is incomplete.**
`reports/html_reporter.py` renders Self-Evaluation (`_self_evaluation_section`)
and Functional Outcome (`_functional_outcome_section`), but has **no
section at all** for AI-Assisted Findings (Phase 3) or Root Cause Analysis
(Phase 4) — confirmed by reading the full file; no `ai_assessment`/
`root_cause_analysis` reference exists anywhere in it. `reports/
json_reporter.py` and `gui/pages/insights_page.py` both have these
sections. A user who opens the standalone `.html` file (the one artifact
that doesn't require running the GUI) today cannot see AI-Assisted or RCA
output at all, even when it's fully computed and present in the sibling
JSON file.

**Finding B — FOVE's `evaluate()` runs 2-3× per run today, and later calls
likely compare a run against its own duplicate rather than the true prior
run.** Traced call sites, in the order they actually execute inside
`gui/app.py._generate_reports()` (default config: `report_html=true`,
`report_json=true`, both `config/settings.py:228-233`):

1. `HTMLReporter().generate()` (`gui/app.py:408`) → internally calls
   `fove_report.build_section()` (`reports/html_reporter.py:58`) → generates
   its own fresh `run_id` (`engines/functional_outcome/regression.py:41-53`,
   `_default_run_id()`, no `run_id` passed by any caller) → records this
   run's outcomes to `baseline_store` (`regression.py:204`) → looks up "most
   recent prior" excluding only its own just-generated id
   (`regression.py:132-138`). This call runs first, so it correctly finds
   the true previous run.
2. `JSONReporter().generate()` (`gui/app.py:416`) → internally calls the
   *same* `fove_report.build_section()` again (`reports/json_reporter.py:104`)
   → generates a **different** fresh `run_id` → records again → looks up
   history excluding only *this* new id. Call 1's just-written row (from
   moments earlier, same run) is NOT excluded, so `load_history(..., limit=1)`
   (`baseline_store.py:142-`) now returns **call 1's own duplicate** as "the
   most recent prior" instead of the true previous run.
3. `gui/app.py`'s own explicit block (`gui/app.py:429-434`) calls
   `fove_report.build_section()` a **third** time, with the same pattern —
   sees both prior same-run duplicates, picks the most recent one (call 2's),
   again comparing this run against itself.

Call 3's result is the one actually surfaced to the user: it feeds
`_run_page.update_functional_outcome()`, `_insights_page.
update_functional_outcome()` (`gui/app.py:443-444`), the sibling
`functional_outcome_<timestamp>.json` file, and is passed as the
`functional_outcome` input to **both** `AIAssessor.assess()` and
`RCAAssessor.assess()` (`gui/app.py:465-467, 486-489`) — meaning
`correlate_site_behavioral_regression` (`engines/rca/correlators.py:44-60`)
is reasoning over a comparison that, per this trace, is very likely
comparing the run against a same-run duplicate rather than the true prior
run, for every GUI run under default settings.

`launcher.py`'s CLI path (`launcher.py:101-122`) independently calls
`fove_report.build_section()` a further time on top of `JSONReporter`'s/
`HTMLReporter`'s own internal calls — same pattern, different entry point.

**Epistemic status:** this is based on precise, cited code tracing, not a
live reproduction with an isolated before/after comparison — flagged
explicitly per this project's "prefer Unclassified over a fabricated
conclusion" rule. It is presented as strong-confidence evidence motivating
this phase's consolidation, not as an independently-verified, closed
finding. Recommend an explicit decision (see §11) on whether to
investigate/fix it as part of this phase or as separate, standalone work
first.

---

## 1. Objectives

- Make Reporting a genuinely complete, consistent presentation layer, per
  the already-established rule "Reporting: Presentation only" — assemble
  and display already-computed results; add no new analysis logic anywhere
  in this phase.
- Close Finding A: bring the standalone HTML report up to parity with the
  JSON report and GUI Insights page for AI-Assisted Findings and Root
  Cause Analysis.
- Eliminate the redundant, duplicated computation described in Finding B:
  replace 2-3 independent per-run computations of FOVE/AI-Assisted/RCA
  with exactly **one** computation per run, threaded to every consumer
  (JSON file, HTML file, GUI live push, sibling FOVE file). This is a
  structural fix that also resolves Finding B's likely regression-masking
  as a natural side effect, without touching FOVE/AI-Assisted/RCA's own
  logic.

## 2. Scope

**In scope:**
- `reports/html_reporter.py`: add AI-Assisted Findings and Root Cause
  Analysis sections, following the exact "render nothing when inert"
  convention `_functional_outcome_section`/`_unknown_components_section`
  already use.
- `reports/json_reporter.py` / `reports/html_reporter.py` **stop computing
  anything internally, for any section** — not just AI-Assisted/RCA/FOVE.
  `self_evaluate()` and `build_unknown_components()` are *currently also*
  independently computed by both reporters (`json_reporter.py:91,147`;
  `html_reporter.py:56-57,60-61`) — harmless today only because both are
  pure/derived with no side effects (verified: `reports/self_evaluation.py`'s
  own docstring: "costs nothing and can never fail a run"; `reports/
  unknown_components.py`: "Purely a reporting enhancement... never triggers
  new capture"). For architectural consistency — one uniform rule, not "3
  sections get the fix, 2 don't, for reasons a future reader has to
  reverse-engineer" — all five sections (self_evaluation, functional_
  outcome, ai_assessment, root_cause_analysis, unknown_components) move to
  the same explicit-input pattern. **See §12 for why the originally-proposed
  "optional parameter, fall back to internal computation" pattern was
  rejected in favor of this.**
- One orchestration point per entry point (`gui/app.py._generate_reports()`,
  `launcher.py`'s CLI report block) computes all five sections **exactly
  once each**, FOVE with a single shared `run_id`, then passes the same
  five values to `HTMLReporter`, `JSONReporter`, the GUI live push, and the
  sibling `functional_outcome_*.json` writer.
- A lightweight, non-computing pointer from a report to Historical
  Intelligence's availability (see §8) — an explicit decision point, not
  assumed scope.

**Out of scope** (see also §10):
- Any change to `AIAssessor`/`RCAAssessor`/FOVE's own analysis logic,
  taxonomy, correlators, or confidence model.
- Any change to Historical Intelligence's standalone/on-demand trigger
  model, schema, or GUI page — it stays exactly as shipped in Phase 5.
- The broader GUI redesign mentioned in `CLAUDE.md` — separate initiative.
- Any new engine or analysis capability.

## 3. Responsibilities

- `reports/json_reporter.py` / `reports/html_reporter.py`: presentation
  **only**, with zero exceptions and zero fallback path. Neither module
  imports `AIAssessor`, `RCAAssessor`, or `engines.functional_outcome`
  anymore — they receive `self_evaluation`, `functional_outcome`,
  `ai_assessment`, `root_cause_analysis`, `unknown_components` as required
  values (see §12 for exact parameter typing) and render whatever they're
  given. This is a strictly *smaller* dependency footprint than today
  (both files currently import and call these engines directly), not a
  larger one — coupling goes down, not up.
- The "compute once, thread everywhere" orchestration belongs to each
  entry point's own top-level driver (`gui/app.py._generate_reports()`,
  `launcher.py`) — not a new shared module, per your decision in §11.
  **Accepted trade-off, stated explicitly rather than glossed over:** the
  compute-all-five-sections-in-order sequence now exists in exactly two
  places (GUI and CLI) instead of being scattered across four. A future
  change to that sequence must be applied to both. Given there are only
  two entry points today and neither is high-churn, this is judged an
  acceptable, bounded cost of avoiding a new module — not a scaling risk,
  since the number of entry points isn't expected to grow. Mitigation:
  each implementation should carry a short comment cross-referencing the
  other site by name, so a future editor is pointed at the sibling rather
  than discovering the duplication by surprise.
- This is an intentional, narrow **breaking change to the reporter
  classes' own construction contract** (not to the report file schema —
  see §7). Bounded, known blast radius: roughly 8-10 tests in `tests/
  integration/test_reporting.py` that currently test JSONReporter's/
  HTMLReporter's *internal* computation of `ai_assessment`/
  `root_cause_analysis`/`functional_outcome` (e.g. `test_json_report_
  includes_ai_assessment_by_default`, `test_json_report_omits_root_
  cause_analysis_when_disabled`, `test_functional_outcome_section_
  surfaces_a_real_regression`) will be rewritten to construct that
  section's value themselves and pass it in, testing the new "renders
  exactly what it's given" contract instead of the old "computes it for
  you" one. This is a deliberate, disclosed cost, not an oversight.
- Historical Intelligence's own package is untouched. Reporting may at
  most read `loader.list_known_identities()`/`normalize_url()` — cheap,
  non-computing lookups — never `HistoricalIntelligenceAssessor.assess()`.

## 4. Integration boundaries

- Reporting may READ AI-Assisted/FOVE/RCA output. It may never WRITE to
  their state. FOVE's `baseline_store` is the one stateful exception in
  the whole pipeline — Reporting's job is to ensure `evaluate()` (which
  writes as a side effect) runs at most **once** per run, not to avoid
  reading its output.
- Reporting may NOT call `HistoricalIntelligenceAssessor.assess()`
  automatically under any circumstance — that would silently reintroduce
  an automatic-computation trigger into the per-run path, exactly what
  Phase 5 deliberately avoided. Any HI reference stays a static pointer.
- No taxonomy, category, verdict, or confidence value computed upstream
  may be reinterpreted, renamed, or recomputed by Reporting — it renders
  exactly what it's given, the same discipline `json_reporter.py` already
  applies to `ai_assessment`/`root_cause_analysis` today.

## 5. Data flow (revised — see §12)

```
ExecutionEngine results
        |
        v
[ONE orchestration point per entry point]
        |
        +--> self_evaluate()          (ONCE; pure, no side effects)
        +--> build_unknown_components()(ONCE; pure, no side effects)
        +--> FOVE.evaluate()          (ONCE per run; single run_id — the
        |                              one call with a real side effect:
        |                              baseline_store write)
        |         v
        +--> AIAssessor.assess()      (ONCE; consumes the one fove_section,
        |                              gated by ai_assisted_validation_enabled)
        |         v
        +--> RCAAssessor.assess()     (ONCE; consumes fove_section +
                                       ai_assessment, gated by
                                       root_cause_analysis_enabled)
        |
        v
   ReportSections bundle (5 values — see §12)
        |
   -----+------------+------------------+------------------------+
   |                 |                  |                        |
   v                 v                  v                        v
JSONReporter    HTMLReporter      GUI live push          sibling
.generate(       .generate(       (Insights /             functional_outcome_*.json
 sections)       sections)         Warnings /              (unchanged writer, now
                                    Dashboard)               fed the one fove_section)
```

Both reporters render `sections` as given — neither computes any of the
five values itself, and neither imports `AIAssessor`/`RCAAssessor`/
`engines.functional_outcome` anymore.

Historical Intelligence stays entirely outside this per-run flow —
unchanged, on-demand only:

```
reports_dir (accumulated report_*.json files)
        |   (on-demand: GUI "History Intel" page only)
        v
HistoricalIntelligenceAssessor.assess()
```

## 6. UI changes

- HTML report gains two sections (AI Assisted Findings, Root Cause
  Analysis), rendering nothing when inert/disabled — no visible change
  for reports that don't have them.
- No new GUI page, no sidebar change. `gui/pages/insights_page.py`
  requires no visible change — it receives the same already-computed dict
  it receives today, just no longer independently recomputed (an
  internal-only change; AI-Assisted/RCA are pure functions, so output is
  identical either way).
- Optional, explicit decision point (§11, open question 2): a small
  static "Historical trends available for this configurator" hint
  somewhere in Dashboard/Reports, linking to History Intel pre-filtered
  to this run's identity. Zero new computation if added — purely a
  navigation convenience.

## 7. JSON/report schema changes

- **Report file schema (the JSON/HTML artifacts themselves): unchanged.**
  Same top-level keys, same shapes, for both production entry points
  (GUI, CLI). No new goal is served by changing the on-disk shape — this
  phase changes *who computes* each section and *how many times*, not
  *what the report contains*. The one deliberate exception: Finding B's
  fix means `functional_outcome.regression_intelligence` will, in some
  runs, correctly detect a regression it previously missed (because it
  was comparing a run against a same-run duplicate instead of the true
  prior run) — a content *correction*, not a schema break.
- **`JSONReporter.generate()`/`HTMLReporter.generate()`'s own Python
  signature: changes deliberately, not preserved.** Both gain required
  parameters for all five sections (`self_evaluation`, `functional_outcome`,
  `ai_assessment`, `root_cause_analysis`, `unknown_components` — plausibly
  grouped into one small `ReportSections`-shaped value rather than five
  loose keyword arguments, to make "did the caller supply all five"
  visually obvious at every call site rather than a silent per-parameter
  omission; exact shape decided at implementation time). Neither method
  computes a default internally anymore. This is an intentional, narrow
  **breaking change to the reporter classes' construction contract** —
  see §12 for why the original "optional, falls back internally" version
  was rejected, and §3 above for the bounded test-impact blast radius.
- No new top-level report keys are added by this phase (the Historical
  Intelligence pointer discussed in the original draft was explicitly
  declined — see §11, decision 2).

## 8. Interaction with AI-Assisted, FOVE, RCA, Historical Intelligence

- **AI-Assisted / RCA**: unchanged logic; invoked exactly once per run
  instead of 1-2 times. Both are pure/stateless, so this is a safe
  consolidation — no behavior change beyond eliminating wasted computation
  and (per Finding B) likely fixing a masking side effect.
- **FOVE**: unchanged logic; `run_id` must be threaded consistently so
  `evaluate()` runs exactly once per run per entry point (currently 2-3x).
  This is the one item in this phase with a real correctness stake, not
  just an efficiency one.
- **Historical Intelligence**: relationship stays exactly as scoped when
  Phase 5 closed — independent, on-demand, never auto-triggered by
  Reporting. At most a static availability pointer, per your decision.

## 9. Future extensibility

- Once analysis results are computed exactly once and threaded explicitly,
  adding a future consumer (a notification/webhook layer, or RCA's own
  forward-looking "Tier 5" correlator that would read Historical
  Intelligence data per `docs/RCA_ARCHITECTURE_PROPOSAL.md`'s own
  "Relationship with Historical Intelligence" section) becomes "thread the
  existing dict to one more consumer," not "add another independent
  computation."
- This consolidation also makes it straightforward, later, for a future
  RCA correlator to receive an already-computed Historical Intelligence
  summary as an explicit input rather than needing to call
  `HistoricalIntelligenceAssessor` itself — though building that
  correlator remains explicitly out of scope for this phase, same as it
  was for Phase 5.

## 10. Explicit non-goals

- No changes to `AIAssessor`/`RCAAssessor`/FOVE analysis logic, taxonomy,
  correlators, or confidence model.
- No change to Historical Intelligence's trigger model, GUI page, or
  output schema.
- No GUI redesign (separate, already-flagged initiative in `CLAUDE.md`).
- No new engine or analysis capability of any kind — this phase is
  presentation/orchestration consolidation only.
- No change to any MSIL/NEXA-frozen code path.

## 11. Decisions (resolved 2026-07-25)

1. **Orchestration home: inline per entry point.** `gui/app.py.
   _generate_reports()` and `launcher.py`'s CLI report block each get their
   own "compute once, thread everywhere" logic, matching today's pattern.
   No new shared module. §3/§5 above stand as written (they already
   described this option).
2. **No Historical Intelligence pointer.** Reporting stays completely
   silent about HI's existence — no new schema key, no GUI hint. §6/§7's
   "pointer" text is explicitly declined; those sections' non-pointer
   content (HTML AI/RCA sections; the required, bundled section
   parameters described in §7/§12) is the only schema/signature change in
   this phase.
3. **Finding B is in scope.** The FOVE regression-masking issue is fixed
   as a direct consequence of consolidating to one `evaluate()` call per
   run with one shared `run_id` — no separate investigation phase. It
   still gets its own targeted regression test (a dedicated reproduction:
   assert that under the old multi-call pattern the second call's
   "prior" would incorrectly resolve to the first call's own just-written
   row, then assert the fix resolves it to the true prior run) before this
   phase closes, consistent with "evidence over assumption" — a fix
   without a reproducing test would leave Finding B's claim unverified.

## 12. Adversarial self-review (2026-07-25, before any code)

Per your request, this proposal (as it stood after §11's decisions) was
reviewed from first principles, actively trying to break it rather than
defend it, against 12 lenses (separation of responsibilities, scalability,
maintainability, performance, data ownership, report generation flow, GUI
architecture, future extensibility, UX, duplication of logic, integration
boundaries, long-term maintenance) and your 10 specific verification
questions. One genuine, structural weakness was found and fixed; the rest
of the review confirmed the design (in some cases after a real check
against the code, not assumption).

**The one real weakness — now fixed (§2/§3/§5/§7 above reflect the fix):**
the original draft made `fove_section`/`ai_assessment`/`root_cause_
analysis` *optional* parameters on `JSONReporter`/`HTMLReporter` that
"fall back to internal computation when not supplied." That fallback path
is exactly Finding B's bug, reachable again the moment any future caller
forgets to pass one of three parameters — a design that can silently
regress into the bug it exists to close isn't closed, it's deferred with a
trap in it. Fixed by removing the fallback entirely: both reporters lose
the ability to compute anything themselves (no more importing
`AIAssessor`/`RCAAssessor`/`engines.functional_outcome` at all), and all
five sections — not only the original three — move to the same
explicit-input contract. `self_evaluate()` and `build_unknown_components()`
were found, on inspection, to have the exact same "independently computed
by both reporters" duplication as FOVE/AI-Assisted/RCA; they're harmless
today (verified: both are pure/derived, no side effects) but were left as
unexplained exceptions in the original draft. Folding them in makes the
rule uniform: one computation per section per run, always, not "three
sections get the discipline, two don't."

**Direct answers to your 10 verification questions:**

1. **Does Final Reporting compute anything?** No, after the fix above —
   strictly presentation. It was borderline-not-true in the original
   draft (the fallback path meant it *could* compute, silently); now it
   structurally cannot.
2. **Does any logic belong in AI-Assisted/FOVE/RCA/HI instead?** No logic
   was found misplaced in Reporting. The one adjacent responsibility
   question — who generates `run_id` — stays with FOVE's own
   `_default_run_id()` as a fallback for standalone/direct FOVE callers;
   the orchestration layer generates and threads one explicitly for the
   per-run path. Not a leak in either direction.
3. **Is anything becoming tightly coupled?** Reporting's coupling to the
   analysis engines *decreases* (imports removed entirely). The named
   cost is the opposite direction: `gui/app.py._generate_reports()`
   becomes a somewhat larger orchestrator than it already was. Recommend
   (implementation-time, not a blocking architecture concern) splitting
   its body into clearly-named private steps (e.g. compute-sections /
   write-reports / push-to-GUI) so "inline, not a new module" doesn't
   degrade into one long unbroken function.
4. **Is information duplicated across report sections?** Computation
   duplication was the real bug (Finding B) and is fixed. Rendering the
   same five values into both JSON and HTML is intentional, expected
   duplication-of-*format*, not a flaw. Checked whether RCA/AI-Assisted
   findings duplicate FOVE data: no — they cite it by `evidence_ref`
   pointer (e.g. `functional_outcome.regression_intelligence.
   regressions[i]`), never copy it; this existing convention is sound
   and unaffected by this phase. One adjacent, unverified, out-of-scope
   observation: `unknown_components` and `capability_plan.new_components`
   *may* describe overlapping populations (unclassified interactive
   elements vs. known-kind-but-unimplemented components) — not confirmed,
   not part of this phase, worth a look someday.
5. **Can a future engine be added without redesigning Reporting?** Yes,
   more cleanly after the fix than before: one more section value in the
   bundle, one more "render if present" method per reporter, same
   convention as the other five. Before the fix, a future engine would
   have inherited the same "optional param with a fallback trap" pattern.
6. **Is the report structure clean if more engines are added?** Yes, same
   reasoning as (5) — the fix makes the pattern uniform across all five
   current sections, so a sixth follows the same shape.
7. **Does the GUI stay modular, or is responsibility leaking in?**
   `gui/app.py` already owned run orchestration before this phase
   (starting the runner, deciding when to report); computing each
   analysis section once and threading it through is a natural extension
   of that existing responsibility, not new analysis logic leaking in —
   it sequences calls to unchanged engine classes, it doesn't reimplement
   any of them. The named cost is item 3 above (orchestrator size) plus
   the accepted GUI/CLI duplication in §3.
8. **Hidden performance issues from repeated traversal?** None found;
   the fix is a net performance improvement (fewer FOVE/AI/RCA
   computations, fewer redundant `[r.to_dict() for r in results]` builds)
   with no new repeated-traversal cost introduced — bundle values are
   passed by reference, not copied, to each consumer.
9. **Does the proposal preserve backward compatibility?** Corrected from
   the original draft's overclaim: the **report file schema** stays
   stable for both production entry points (mod. Finding B's content
   correction, which is desired). The **reporter classes' own Python
   construction contract does not** — seven-ish existing tests are
   rewritten to the new contract, disclosed and bounded in §3, not
   silently absorbed.
10. **Would this be the choice designing UCIP from scratch today?** Yes,
    with the fix incorporated — pure-presentation reporters, one
    upstream computation per section per run, orchestration living with
    whichever code already owns "when to report" (no new module). The one
    place a from-scratch design might differ is accepting zero
    duplication between GUI/CLI orchestration via a tiny shared helper;
    that was explicitly weighed and declined by you in §11 for a good
    reason (avoid a new module for two stable call sites) — not reversed
    here, only named as the one spot a blank-slate design might choose
    differently.

**Conclusion: architecture is implementation-ready.** The one structural
weakness this pass found has been designed out, not merely noted; every
other lens and question was checked against the actual code and came back
clean. No further revision is proposed before implementation.

## 13. Implementation record (2026-07-25)

**What shipped**, matching §1-§11 as designed, with zero architectural
deviation:

- `reports/sections.py` (new) — the frozen `ReportSections` dataclass:
  `self_evaluation`/`functional_outcome`/`unknown_components` required,
  `ai_assessment`/`root_cause_analysis` default `None` (a legitimate
  "this run has it disabled" value, never a "please compute it" signal).
- `reports/json_reporter.py` / `reports/html_reporter.py` — both lost
  every import of `AIAssessor`/`RCAAssessor`/`engines.functional_outcome`/
  `reports.self_evaluation`/`reports.unknown_components`. `generate()` on
  both now takes a required, **keyword-only** `sections: ReportSections`
  (via a bare `*` in the signature — structurally impossible to satisfy
  positionally by accident). `html_reporter.py` gained
  `_ai_assessment_section()`/`_root_cause_analysis_section()`, closing
  Finding A.
- `gui/app.py` — new module-level `_compute_report_sections()` (no
  `self`, independently unit-testable without a live Tk window, per §12's
  own testability requirement), computing all five sections exactly once
  with the same per-section fault isolation every call site already had.
  `_generate_reports()` split into `_write_report_files()` /
  `_push_sections_to_gui()`, per your encouragement to keep "inline, not
  shared" from degrading into one unbroken function.
- `launcher.py` — its own separate, deliberately duplicated copy of
  `_compute_report_sections()` (§3/§11's accepted trade-off), now also
  computing ai_assessment/root_cause_analysis for the first time (closing
  a completeness gap this phase would otherwise have introduced: before,
  the CLI path got these sections "for free" via JSONReporter's own
  internal computation — removing that internal computation without
  replacing it in launcher.py would have silently dropped them from
  CLI-generated reports).

**Verification performed, in the order required:**

1. Standalone unit tests — `tests/unit/test_gui_report_orchestration.py`
   (12 tests: shape, config-flag gating, per-section fault isolation,
   determinism, and — added after adversarial review, see below — an
   explicit "computed exactly once" proof and a correctly-isolated
   real-blueprint model test).
2. Integration tests — `tests/integration/test_reporting.py` (rewritten:
   every `.generate()` call site updated, ~8 tests rewritten to construct
   sections explicitly instead of relying on internal computation, 4 new
   tests for the HTML AI/RCA sections), plus mechanical `sections=`
   updates to `tests/regression/test_report_schema.py` and `tests/
   integration/test_historical_intelligence_integration.py`.
3. A dedicated Finding B before/after reproduction —
   `tests/integration/test_finding_b_fove_single_computation.py`: one
   test reproduces the pre-Phase-6 bug directly against the real FOVE
   engine (calling `build_section()` twice within one run really does
   mask a real PASS-to-FAIL regression), the other proves the fix (one
   call per run finds it correctly) — satisfying §11 decision 3's
   explicit requirement for a reproducing test, not just a design fix.
4. Adversarial review (independent subagent, no design stake) — traced
   every changed file against the real dataclasses/call sites, ran the
   full suite, and re-ran the two most bug-relevant test files 15x
   checking for flakiness. **Zero production bugs found.** One real
   finding: the determinism test's blueprint-always-`None` construction
   meant it never exercised the one path with "a real correctness stake"
   (FOVE's baseline_store-writing branch), and its docstring didn't say
   so — flagged as a coverage gap, not a shipped defect. Fixed: the
   determinism test's docstring now explains exactly why blueprint=None
   is deliberate (equality is the wrong assertion once a stateful side
   effect is involved), plus two new tests close the gap correctly —
   `test_functional_outcome_computed_exactly_once_per_call` (a call-count
   proof, the guarantee that actually matters) and `test_functional_
   outcome_with_real_blueprint_uses_isolated_baseline_correctly` (models
   the correct, isolated way to exercise that path at all, so a future
   maintainer has a safe pattern to copy instead of reinventing one).
5. Live, end-to-end verification against the real engines (not mocked):
   ran `gui.app._compute_report_sections()` with real `Settings()`,
   `AIAssessor`, `RCAAssessor`, generated a real HTML+JSON report pair,
   and read the HTML output directly — confirmed the AI-Assisted section
   correctly omits itself when there are zero findings/failures, and the
   Root Cause Analysis section correctly renders its "unclassified
   effects" fallback when no correlator matches (exactly the common case
   documented in `engines/rca/__init__.py`, given only 4 of 8 taxonomy
   categories have a correlator).
6. Full regression suite: **1187 tests, 0 failed, 0 errors, 1
   pre-existing skip** (up from the 1171-test baseline at Historical
   Intelligence's close — net +16: 14 from the initial implementation,
   +2 from closing the adversarial review's coverage-gap finding).

**Principles locked in by this phase, verified structurally rather than
by convention:** no intelligence inside Reporting (verified via import
audit — neither reporter imports any analysis engine); no fallback
execution paths (verified — `sections` is required and keyword-only, so
omitting it is a `TypeError`, not a silent recomputation); no duplicate
engine execution (verified via a call-count test, not just code reading);
no hidden side effects (FOVE's one real side effect — the `baseline_
store` write — now happens exactly once per run, proven both by the
call-count test and the Finding B before/after reproduction); every
report section from a single authoritative source (the one `sections`
bundle, threaded to every consumer); every engine remains independently
testable (AIAssessor/RCAAssessor/FOVE's own test suites are entirely
unchanged and still pass); Reporting is deterministic for identical
inputs modulo wall-clock timestamps (verified for the pure/no-side-effect
path; the stateful path's correct, weaker guarantee — "runs exactly
once," not "two separate calls are equal" — is what's actually verified
there, and the test docstrings say so explicitly rather than overclaiming).
