# UCIP Root Cause Analysis (RCA) — Architecture Proposal

**Status:** Current reference — architecture proposal for Root Cause Analysis (Phase 4), approved and implemented 2026-07-24, still the live implementation. See `docs/PROJECT_STATUS_FINAL.md` for overall current status.

**Status: APPROVED AND IMPLEMENTED (2026-07-24).** This document is still
named "proposal" for historical continuity (it was written and reviewed
before any code existed, and the revision note below records that
process), but Phase 4 is now closed — see
`[[project_rca_implementation]]` project memory and
`docs/PROJECT_STATUS_FINAL.md` for the as-built record: `engines/rca/`
(5 files), wired into `reports/json_reporter.py` and the GUI Insights
page, gated by `root_cause_analysis.enabled` (default `true`). Two real
bugs were found and fixed by adversarial review during implementation
(see the implementation note at the end of this document) — the
architecture itself (taxonomy, evidence tiers, pipeline stages,
confidence model) shipped unchanged from what this proposal describes.

**Date:** 2026-07-24. **Prepared as:** the dedicated architecture/design
phase requested before any RCA implementation, per CLAUDE.md's "Analyze →
Design → Implement → Regression Test → Measure → Document → wait for user
approval" discipline, applied here entirely before the Implement step.

**Revision note (2026-07-24, final architecture review before Phase 4):**
the overall shape (closed-taxonomy correlator classifier, tiered evidence,
corroboration-based confidence) held up under adversarial challenge and is
unchanged. Six concrete gaps were found and fixed in this revision, not
just confirmed away: (1) "Effect Enumeration" was never specified as a
pipeline stage — added as Stage 0 in §4; (2) per-effect Evidence Assembly
risked redundant, unbounded recomputation — fixed to a shared per-run
`EvidenceIndex`, noted in §2; (3) the confidence model's "≥2 independent
tiers" language could be satisfied by one correlator citing two tiers
internally, which isn't real corroboration — tightened in §6 to require
≥2 separate correlators; (4) `state_leakage`'s "immediately preceding"
signal depends on an implicit, currently-true-but-fragile assumption
about dict ordering — made explicit in §4; (5) the lack of any
correlator-vs-correlator refutation mechanism was undocumented — named
explicitly as an accepted v1 limitation in §11; (6) the Historical
Intelligence relationship, discussed only in conversation before this
revision, is now a concrete Tier 5 + worked example, not just prose.

---

## 1. What "Root Cause" means in UCIP

UCIP already has four layers that each answer a narrower question:

| Layer | Question it answers |
|---|---|
| Per-module plugins (dom_baseline, webgl_runtime, toggles, ...) | Did this specific check PASS/FAIL/WARN/SKIP? |
| FOVE (`engines/functional_outcome/`) | Did this capability's outcome change vs. its own history? |
| AI-Assisted Validation (`engines/ai_assisted/`) | Does anything look anomalous when evidence sources are cross-referenced? |
| **RCA (proposed)** | **For one specific already-flagged FAIL/regression/anomaly: what evidence pattern most plausibly explains *why* it happened?** |

RCA is deliberately **not**:
- A causal-inference engine (no counterfactuals, no "if X hadn't happened,
  Y wouldn't have").
- A free-text or LLM-generated explanation. Every one of UCIP's existing
  reasoning layers is explicit that its output is "never a fabricated
  verdict, always an honest reason" (`engines/ai_assisted/
  anomaly_detection.py`'s own docstring) — RCA inherits that discipline
  unchanged, not loosens it because "root cause" sounds more ambitious.
- A system that can discover a *new* category of explanation on its own.
  That capability — noticing a recurring pattern nobody has coded a
  correlator for yet — is explicitly the future Learning Substrate's job
  (see "Relationship with the future Learning Substrate" below), not this
  proposal's.

**Working definition:** Root Cause Analysis in UCIP is a **closed-taxonomy
classifier**. Given one "effect" (a FAIL, a FOVE-confirmed regression, or
an AI-Assisted finding), it looks for specific, named evidence
*correlations* already present in the same run's already-gathered evidence
— never by re-probing the live site — and either assigns the effect to one
or more categories from a fixed, human-authored list, each backed by
concrete evidence citations, or honestly reports **Unclassified** when no
correlation is found. It is a correlation-to-category mapper, not a
reasoning engine that invents mechanisms.

---

## 2. Evidence sources that participate

Everything RCA reads already exists; RCA introduces zero new discovery,
zero new site interaction. Organized by how directly available each
source is at the moment an effect needs explaining:

**Tier 1 — Direct check evidence** (already in `VariantResult.modules`):
every plugin's own check results — `dom_baseline`, `webgl_runtime`,
`runtime_api`/`one3d_api`, and the toggle-family kinds (`doors`, `windows`,
`colors`, `environment`, `accessories`, ...).

**Tier 2 — Cross-cutting synthesis** (already computed per-run):
- FOVE's `regression_intelligence` section (`engines/functional_outcome/
  report.py`) — cross-run comparisons, each with its own calibrated
  `confidence_result`.
- AI-Assisted's `ai_assessment` section (`engines/ai_assisted/assessor.py`)
  — the four existing detectors' findings, as of Phase 3 now folded into
  every report automatically.
- Console Harvester's classified JS/WebGL/asset-load errors
  (`utils/console_harvester.py`), per-driver isolated, already time-ordered.

**Tier 3 — Deep diagnostic, opt-in** (captured only on trigger, per
`config.json`'s `flight_recorder` block): DOM/screenshot/console/network/
mutation/element_state/performance/context snapshots, triggered on
fail/low_confidence/inconclusive/unknown_component/discovery_anomaly/
plugin_exception/runtime_api_mismatch/adapter_fallback/blueprint_mismatch.

**Tier 4 — Structural/environmental context**: Self-Evaluation's Discovery
Coverage Analyzer (`reports/self_evaluation.py` — was this capability even
expected to be reliably supported here?), the Capability Matrix/Execution
Plan (was this plugin gated/degraded going in?), and Vehicle Runtime State
Guard's reset log (`discovery/vehicle_state_guard.py` — was the vehicle
left in a non-default state by something upstream?).

RCA's correlators (§4) read across all four tiers for the one effect being
explained. No tier is re-computed or re-triggered by RCA itself — it is a
read-only synthesis layer sitting *above* AI-Assisted, exactly as
AI-Assisted sits above the raw per-module checks.

**Tier 5 — Historical Intelligence (future, not built in this phase):**
once the Historical Intelligence layer (roadmap Phase 5) exists, its
per-check recurrence/frequency/trend data becomes a fifth, optional
evidence tier. This is the concrete mechanism behind "RCA may optionally
consume Historical Intelligence later" — no new pipeline stage, just one
more tier a correlator can cite. See "Relationship with Historical
Intelligence" below for a worked example of why this matters (a
single-run signal too weak to classify today becomes classifiable once
cross-run recurrence corroborates it).

**Scalability note — evidence must be assembled once per run, not once
per effect.** A run with many variants/modules can have dozens of FAILs/
findings needing explanation; if each effect's Evidence Assembly step
independently re-gathered "every other module's result for that variant"
from scratch, that work would be duplicated once per effect in the same
variant. The correct shape: build one per-run `EvidenceIndex` (module
results, FOVE regressions, AI-Assisted findings, Flight Recorder
snapshots, Vehicle State Guard log — each already computed once by its
own layer) a single time, and make each effect's `EffectContext` a cheap
lookup/view into that shared index, never a fresh copy. This is an
implementation requirement, not just an optimization — without it, cost
grows with (effects × variants) instead of (effects), a real difference
once a site has more than a handful of FAILs.

---

## 3. Evidence flow

```
                     ┌─────────────────────────────────────────┐
                     │  Effect Enumeration (§4 Stage 0)           │
                     │  every non-PASS/non-SKIP check, every      │
                     │  FOVE regression entry, every AI-Assisted  │
                     │  finding — a bounded, explicit rule, not   │
                     │  "whatever looks interesting"              │
                     └───────────────────┬───────────────────────┘
                                          │  (repeated once per effect)
                     ┌────────────────────▼────────────────────┐
                     │  Evidence Assembly                        │
                     │  gather Tier 1-4 evidence scoped to the   │
                     │  same variant + module + time window      │
                     └────────────────────┬────────────────────┘
                                          │
                     ┌────────────────────▼────────────────────┐
                     │  Correlation                               │
                     │  N independent, pure correlator functions  │
                     │  each test ONE named evidence signature    │
                     └────────────────────┬────────────────────┘
                                          │
                     ┌────────────────────▼────────────────────┐
                     │  Classification                            │
                     │  fired correlators vote for taxonomy       │
                     │  categories; confidence tier computed from │
                     │  corroboration count (§6), never invented  │
                     └────────────────────┬────────────────────┘
                                          │
                     ┌────────────────────▼────────────────────┐
                     │  Probable Root Cause (or Unclassified)     │
                     │  category + evidence_refs + confidence     │
                     │  tier + reasoning, ALL firing categories   │
                     │  reported, never collapsed to one          │
                     └────────────────────────────────────────────┘
```

This is structurally the same shape as `engines/ai_assisted/assessor.py`'s
own `_DETECTORS` list → `AIAssessor.assess()` pipeline — RCA is proposed
as a sibling package (`engines/rca/`), reusing the proven pattern rather
than inventing a new architecture shape.

---

## 4. The decision pipeline, in detail

0. **Effect Enumeration** — the original proposal left this unstated;
   without an explicit, bounded rule, RCA's scope could silently balloon
   (every check, including PASS/SKIP) or silently shrink (only FOVE-
   confirmed regressions). The rule: an "effect" is any check result whose
   status is not `PASS`/`SKIP`, any entry in FOVE's `regression_intelligence.
   regressions` list regardless of verdict, and any `ai_assessment.findings`
   entry. This runs once per run, producing the fixed worklist Stages 1-3
   iterate over.

1. **Evidence Assembly** — a typed `EffectContext` is built for one effect
   from the shared per-run `EvidenceIndex` (§2's scalability note) — never
   re-gathered from scratch per effect: which variant, which module/
   capability, which specific check (if any), and a pointer to every other
   module's result for that same variant, the FOVE regression finding for
   that capability+variant if one exists, any AI-Assisted findings naming
   that variant/module, the Flight Recorder snapshot id if one was
   captured for this event, and the Vehicle State Guard's log entries
   immediately preceding this module in the same variant. **This last
   signal depends on `VariantResult.modules`' dict preserving true
   execution order** (true today — Python dicts preserve insertion order
   and `add_module()` is called in execution sequence) rather than an
   explicit timestamp/sequence field. This is a real, if currently benign,
   coupling: a future change that reorders `modules` for display or
   switches its container type would silently break the `state_leakage`
   correlator with no error, only a quietly-wrong classification. Worth an
   explicit assertion/comment at implementation time, not just reliance on
   incidental dict behavior.

2. **Correlation** — each correlator is a pure function
   `(EffectContext) -> Optional[Correlation]`, mirroring
   `anomaly_detection.py`'s detector shape exactly (never touches a
   driver, never re-executes a check, isolated fault-tolerance identical
   to `AIAssessor.assess()`'s per-detector try/except). A `Correlation`
   names which taxonomy category it supports and cites the exact evidence
   it matched. Multiple correlators may fire for the same effect.

3. **Classification** — correlations are grouped by category. A category
   is only promoted to a `RootCauseFinding` if it clears the confidence
   bar in §6 (never a bare single weak signal masquerading as a
   conclusion). Categories that don't clear the bar are dropped, not
   force-reported.

4. **Output** — if ≥1 category clears the bar, all of them are reported
   (never just the top one) exactly as the FOVE Global Reconciliation
   investigation genuinely found **three separate root causes** for one
   symptom (§10, Example 4) — collapsing that to a single answer would
   have been a real information loss, not a simplification. If zero
   categories clear the bar, the effect is explicitly listed under
   `unclassified_effects` — never silently dropped, never assigned a
   default/fallback category.

---

## 5. Classification taxonomy (closed, extensible only alongside a real correlator)

| Category | Meaning | Example correlator signal |
|---|---|---|
| `engine_defect` | The effect is explainable by a bug in UCIP's own status-computation/reporting code, not the site | A known-shape internal inconsistency (e.g. a nested-dict status that should have flattened to FAIL but didn't — see §10 Ex. 3) |
| `site_behavioral_regression` | The site's own behavior changed vs. its history | FOVE `confidence_result.verdict == DEFECT_CONFIRMED` for this exact capability+variant |
| `rendering_state_desync` | DOM/JS-reported state and the live 3D scene disagree ("WebGL-blindness" family) | AI-Assisted's `detect_dom_webgl_contradiction` finding for this variant, or a direct `webgl_runtime` context-lost/zero-draw-call check |
| `runtime_api_instability` | A specific named getter/method is flaky, slow, or hanging, correlated across otherwise-unrelated failures | The same method name appears in ≥2 otherwise-unrelated FAILs/timeouts this run |
| `state_leakage` | A prior module/variant left the vehicle or UI in a non-default state this check implicitly assumed clean | Vehicle State Guard logged a reset immediately before this module in the same variant |
| `coverage_gap` | Not really a functional failure — a symptom of missing discovery/verification depth | Low Discovery/Verification coverage for this kind (Self-Evaluation), or FOVE `NOT_EVALUABLE`, or AI-Assisted `detect_silent_evidence_gap` |
| `environmental_flake` | Timing-sensitive, single-occurrence, no corroborating signal from any other tier | Weakest category by design — never promoted above "plausible" tier (§6) |
| `unclassified` | No correlator fired | The honest, always-valid non-answer |

New categories are added **only** alongside a new correlator that can
actually populate them — a category with zero correlators is not a
category, it's a wish. This directly answers "how does UCIP avoid
inventing unsupported conclusions" at the taxonomy level, not just the
per-finding level.

---

## 6. Confidence model — the direct lesson from Phase 3, applied here first

Phase 3 rejected a naive run-level confidence average because the
underlying per-finding values weren't on a comparable scale (two of four
AI-Assisted detectors used severity-pinned constants, not computed
estimates). RCA is designed from the start to avoid that exact mistake:

- **No single float.** Confidence is a **3-tier system**: `strong`,
  `plausible`, `weak`. `weak` is never surfaced as a standalone finding —
  it only counts toward promoting a category if another, independent tier
  corroborates it.
- **`strong`** requires **≥2 separate correlators, anchored in ≥2
  different evidence tiers**, independently firing for the same category
  on the same effect — e.g., one correlator reading a FOVE
  `DEFECT_CONFIRMED` (Tier 2) *and a different correlator* reading a
  Flight Recorder snapshot's concrete DOM diff (Tier 3), both pointing at
  `site_behavioral_regression`. **Explicitly not** satisfied by one
  correlator alone that happens to read evidence spanning two tiers
  internally (e.g. a single correlator combining a Tier 1 check with Tier
  4 coverage data) — that is one opinion citing two facts, not two
  independent opinions, and counting it as "strong" would silently
  reintroduce the same inflation risk Phase 3 was rejected for (a single
  source dressed up to look like corroboration). The distinction matters
  precisely because it's the kind of subtle miscount a naive
  implementation ("did the evidence touch 2 tiers?") would get wrong.
- **`plausible`** is exactly one correlator/tier.
- Where a correlator's input already carries its own calibrated
  confidence (e.g. FOVE's `confidence_result.confidence`), RCA **reuses it
  directly** — it never re-derives a new number from an already-calibrated
  one, mirroring `detect_confirmed_regressions`' own "never re-judge, just
  synthesize" principle one layer further up.
- `environmental_flake` is capped at `plausible` by construction — a
  category defined by the *absence* of corroboration cannot honestly reach
  `strong`.

---

## 7. Output schema

Deliberately mirrors `engines/ai_assisted/findings.py`'s already-accepted
`Finding`/`AIAssessment` shape:

```python
@dataclass
class RootCauseFinding:
    effect_ref: str          # e.g. "variant=ZETA module=webgl_runtime check=context_not_lost"
    category: str            # one of the closed taxonomy strings, §5
    confidence_tier: str      # "strong" | "plausible" — "weak" never appears standalone
    contributing_correlators: List[str]
    evidence_refs: List[str]  # exact pointers: "functional_outcome.regression_intelligence.regressions[2]",
                              # "ai_assessment.findings[0]", "flight_recorder.snapshot_id=...", etc.
    reasoning: List[str]      # one templated sentence per contributing correlator — never a
                              # generated narrative

@dataclass
class RootCauseAssessment:
    findings: List[RootCauseFinding]
    unclassified_effects: List[str]     # explicit, never silently dropped
    correlators_run: List[str]
    correlators_failed: List[str]        # same fault-isolation contract as AIAssessment
    generated_at: str
```

A `RootCauseFinding` with an empty `evidence_refs` list is a contract
violation, not a valid output — this should be enforced structurally
(e.g. a constructor check), not left as a convention someone can forget.

---

## 8. Report integration

Same convention Phase 3 established, reused rather than reinvented: a new
`root_cause_analysis` top-level key in the JSON report, built in
`reports/json_reporter.py._build_payload()` **after** `ai_assessment` (RCA
correlates against AI-Assisted's own findings, so ordering matters exactly
as `functional_outcome` had to precede `ai_assessment` in Phase 3), gated
by a new config flag, exception-isolated, omitted entirely when disabled
or empty. GUI surfacing follows the same `insights_page.py`
`CollapsibleSection` pattern as the FOVE and AI Assisted Findings sections.

**The same ordering dependency applies, one level up, in `gui/app.py`'s
independent GUI-side call** (Phase 3's precedent: the GUI builds its own
minimal evidence dict rather than reading back the just-written JSON file).
RCA's independent call there needs `{"variants": ..., "functional_outcome":
fove_section, "ai_assessment": ai_assessment}` — meaning its new block in
`_generate_reports()` must be placed *after* the existing AI-Assisted
block, in the same function, so `ai_assessment` already exists in scope by
then. This wasn't stated explicitly in the original proposal; it's the
same pattern Phase 3 already established for `fove_section`, just one
layer further down the chain.

---

## 9. Extensibility

- **Correlators** are a plain, explicit list (`_CORRELATORS`), exactly
  `assessor.py`'s `_DETECTORS` registration style — add one function, one
  line, no decorator/registry machinery.
- **Categories** are added only alongside a real correlator (§5).
- Deeper evidence capture (e.g. WebGL mesh/transform-level state, not
  currently captured routinely — see §10 Example 1) would unlock *new*
  correlators without changing RCA's own pipeline shape, only adding to
  Tier 1/3 evidence assembly.

---

## 10. Worked examples — real failures from this project

**Example 1 — Invicto door open after variant switch** (witnessed live,
[[project_invicto_door_open_after_variant_switch]]): the DOM button
correctly reported "closed," but the 3D door mesh stayed visually open.
Today's `dom_webgl_contradiction` detector only checks WebGL *context*
health (lost/present, draw-call count) — it cannot see individual mesh
state, so it would not fire here. RCA, as proposed, **also could not
classify this today** — it would honestly report `unclassified`, because
no correlator exists yet for mesh-level DOM/3D-state desync. This is the
proposal's clearest illustration of §11's first limitation: RCA can only
classify what evidence already reaches it. A future correlator for this
*specific* pattern would require new Tier 1 evidence (mesh
visibility/transform state at toggle time) that doesn't exist yet — RCA's
architecture supports adding that correlator later without redesign, but
this proposal does not claim to solve this case today.

**Example 2 — `api_state` timeout: `getModel`** (RESOLVED,
[[project_api_state_timeout_getmodel]]): one specific named getter
(`getModel`) hung, causing timeout-based FAILs across many otherwise-
unrelated `api_state` checks. This is exactly the `runtime_api_instability`
category's target signature: **the same getter name correlating across
≥2 otherwise-unrelated failures, all with high latency**, is a strong,
mechanically-detectable pattern — this is the strongest "this should
absolutely work" example in the whole proposal, because it was already
hand-diagnosed by exactly this reasoning before RCA existed.

**Example 3 — Accessories False-Pass Normalise Fix**
([[project_accessories_false_pass_normalise_fix]]): a nested-dict status
was stringified instead of flattened, so the Accessories module could
*never* report FAIL regardless of real underlying failures. This is the
paradigm case for `engine_defect` — a category that must be kept
genuinely distinct from `site_behavioral_regression`, because the correct
next action ("fix our own status-computation code" vs. "the site
regressed") is completely different. This also illustrates a real
boundary: RCA is not proposed to *detect* this class of engine bug on its
own (that requires knowing the correct shape a specific engine function
should produce) — it would only apply `engine_defect` where a correlator
already encodes a known-bad signature. Undiscovered engine bugs of a new
shape would still surface as `unclassified` until a correlator is written
for them, which is the honest, correct behavior, not a shortcoming to
paper over.

**Example 4 — FOVE Global Reconciliation Validation**
([[project_fove_reconciliation_global_validation]]): **three separate
root causes** were found for what started as one investigation — a URL
mismatch, the `getModel` timeout (Example 2's category, recurring), and
WebGL-blindness (Example 1's category, recurring, still unresolved for
global enablement). This is the concrete case for §4's "report all firing
categories, never collapse to one" rule — a system that forced a single
answer here would have been actively wrong, not just incomplete.

---

## 11. Limitations

- Cannot classify any effect with zero correlating evidence — by design,
  not a gap to close later necessarily (Example 1).
- Purely correlational pattern-matching against known signatures — no
  genuine causal inference, no counterfactual reasoning.
- Cannot discover a new root-cause category on its own; a human must
  author each correlator (the Learning Substrate, see "Relationship with
  the future Learning Substrate" below, is where "notice a recurring
  unclassified pattern" would eventually live).
- Deep evidence (e.g. mesh-level 3D state) that doesn't yet exist as
  routine capture cannot be correlated on — RCA's honesty here (reporting
  `unclassified`) is a feature, not something to work around with a
  guess.
- Multiple simultaneous categories for one effect are reported together by
  design (Example 4) — callers must not assume exactly one root cause per
  effect.
- **Correlators can only vote *for* a category, never *against* one.**
  There is no mechanism for a correlator to say "this looks like
  `site_behavioral_regression`, but I have evidence that undermines it"
  (e.g., the same "regression" also reproduces on an unrelated control
  page, suggesting `engine_defect` instead). This means two genuinely
  competing explanations for one effect are both reported side by side
  (consistent with §4's "never collapse to one" rule) rather than one
  being weighed down by the other's disconfirming evidence. Accepted as a
  deliberate v1 simplification — a refutation mechanism is a real,
  legitimate future extension, but adding it now would mean designing and
  testing a second, opposite-polarity correlator type before the first,
  simpler one has even shipped. Not silently omitted: flagged here so it
  isn't mistaken for an oversight later.

---

## 12. Relationship with AI-Assisted Validation

AI-Assisted answers **what** looks anomalous, cross-referencing evidence
sources. RCA answers **why, probably**, for one *specific* already-flagged
effect (a FAIL, a FOVE regression, or an AI-Assisted finding itself). RCA
sits one layer above AI-Assisted in the same evidence pyramid AI-Assisted
sits above raw per-module checks — an AI-Assisted finding is itself valid
RCA evidence (Tier 2), never re-judged, only consumed. Neither layer ever
modifies the other's output.

## Relationship with FOVE

FOVE confirms **that** a regression exists against history, with its own
calibrated confidence. RCA never re-judges that verdict — it only asks
"does this regression correlate with a *mechanism* pattern" (e.g. does it
co-occur with a WebGL context-lost signal, suggesting `rendering_state_
desync` rather than a genuine business-logic change). Where FOVE already
produced a confidence number, RCA reuses it verbatim (§6) rather than
re-deriving one.

## Relationship with the future Learning Substrate

FOVE's own `__init__.py` roadmap names "Root Cause Analysis Engine" and
"Learning Substrate" as adjacent, not identical, future steps. This
proposal is RCA only: a fixed, hand-authored taxonomy and correlator set,
no self-modification, no learning from outcomes over time. The Learning
Substrate is the later, explicitly out-of-scope layer that would
eventually consume RCA's own structured output (categories +
evidence_refs + confidence tiers, accumulated across many runs plus
eventual human-confirmed ground truth) to: suggest new correlator patterns
a human should consider authoring, empirically recalibrate confidence
tiers instead of using hand-picked thresholds, and identify which
taxonomy categories are actually useful versus never firing. RCA's output
schema (§7) is deliberately shaped to be exactly the substrate that future
layer would need — but building that consumer is not part of this
proposal.

## Relationship with Historical Intelligence (future, roadmap Phase 5)

Per the agreed roadmap (Validation → FOVE → AI-Assisted → RCA → Historical
Intelligence → Reporting — corrected 2026-07-25 during Phase 7's
architecture consistency audit: this section originally stated the order
as "AI-Assisted → FOVE", but AI-Assisted's own `detect_confirmed_
regressions` detector reads FOVE's `regression_intelligence` output
directly (`engines/ai_assisted/anomaly_detection.py`), so FOVE must run
first — the code has always been correct on this point; only this prose
description had the order backwards, and it was then copied into
`docs/HISTORICAL_INTELLIGENCE_ARCHITECTURE.md` and repeated verbally
across later phase approvals before being caught here), Historical
Intelligence answers *when/how often* across many runs; RCA answers *why*
within one run. The
architectural link is exactly Tier 5 in §2: once built, Historical
Intelligence's per-check recurrence data becomes one more evidence tier a
*new* correlator can cite — no change to RCA's four-stage pipeline,
consistent with §9's extensibility claim.

**Concrete worked example of why this matters, not just why it's tidy:**
consider a `runtime_api` getter that fails exactly once in a single run —
today, one occurrence with no other corroborating tier can only reach
`plausible` at best (§6), likely landing in `environmental_flake` or
`unclassified`, since `runtime_api_instability`'s signal as defined in §5
needs "≥2 otherwise-unrelated failures... this run." That's the honest,
correct call *within one run's evidence* — a single data point cannot
support a systematic-instability claim. Once Historical Intelligence
exists and reports "this exact getter has also failed in the last 4
runs," a new correlator could read that Tier 5 signal and legitimately
promote the same effect to `runtime_api_instability` at `strong`
confidence (a genuinely independent tier corroborating the single-run
signal). This is the precise, honest mechanism by which RCA gets *more*
capable later without being redesigned now — the current proposal is not
just compatible with this, it was already structured (closed taxonomy +
tiered evidence + corroboration-based confidence) to make this exact kind
of extension a small addition, not a rework.

---

## 13. Summary: Evidence → Correlation → Classification → Probable Root Cause

1. **Evidence** — already-gathered, multi-tier, per-run data; RCA adds no
   new discovery or site interaction.
2. **Correlation** — independent, pure functions each testing one named
   evidence signature; fault-isolated exactly like `AIAssessor`.
3. **Classification** — fired correlators vote into a closed taxonomy;
   promotion requires a real corroboration bar (§6), not a single weak
   signal.
4. **Probable Root Cause** — every category that clears the bar is
   reported, each with concrete evidence citations and a confidence tier
   that traces to real corroboration, never a fabricated number; zero
   qualifying categories is reported honestly as `unclassified`, never
   papered over with a default guess.

No step in this pipeline can produce a conclusion without a traceable
evidence citation behind it — that constraint is structural (§7), not a
guideline.

---

## 14. Implementation note (2026-07-24) — what shipped, and two bugs adversarial review caught

`engines/rca/` (5 files: `__init__.py`, `findings.py`, `evidence.py`,
`correlators.py`, `assessor.py`) implements this proposal essentially
as-designed — no architectural change was needed. Two real bugs were
found by an independent adversarial pass on the standalone package
(before any integration) and fixed:

1. **A crash**: `EvidenceIndex.build()` used `list(x or [])` on
   `ai_assessment.findings`, which raised an uncaught `TypeError` if that
   value was a truthy non-list scalar (an `int`, `True`, etc.) rather than
   a list — violating this package's own "never raises" contract. Fixed
   with an explicit `isinstance(..., list)` guard, matching the defensive
   style already used for every other field in that function.
2. **A false positive**: `correlate_runtime_api_instability` was not
   scoped to `runtime_api`/`one3d_api` module kinds, so two unrelated
   site-derived toggle labels that happen to share a parenthesis-truncated
   prefix (e.g. "Roof Rails (Black) OFF" and "Roof Rails (Silver) OFF" —
   a realistic real automotive accessory label shape, not a contrived
   edge case) would collide into a fabricated `runtime_api_instability`
   finding for two checks that were never a getter/method call at all.
   Fixed by scoping the correlator to runtime-API module kinds only.

A second adversarial pass after wiring into `reports/json_reporter.py`
and the GUI found one more, GUI-only, low-severity finding: the Insights
page's visibility guard originally hid the Root Cause Analysis section
whenever `unclassified_effects` was the only non-empty field — the single
most common real outcome today, given only 4 of 8 taxonomy categories
have a correlator. Fixed to keep the section visible (and badge it) in
that case too, matching the JSON report's own always-present
`unclassified_effects` field.

Final state: 4 correlators shipped (`site_behavioral_regression`,
`rendering_state_desync`, `runtime_api_instability`, `coverage_gap`); 3
categories (`engine_defect`, `state_leakage`, `environmental_flake`)
remain named-but-correlator-less, exactly as this proposal always
intended (§5's own rule: "a category with zero correlators is not a
category, it's a wish"). Full regression: 1130 tests, 0 failed, 0 errors,
1 pre-existing skip.
