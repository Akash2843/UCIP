# UCIP Historical Intelligence — Architecture & Implementation Record (Phase 5)

**Status:** Current reference — architecture record for Historical Intelligence (Phase 5), still the live implementation. See `docs/PROJECT_STATUS_FINAL.md` for overall current status.

Note on filename: `docs/PHASE_5_REPORT.md` and `docs/PHASE_6_REPORT.md`
already exist in this repo but describe an unrelated, earlier numbering
track (2026-07-03, "Durable Selectors + Learning Mode Repair" / "Runtime &
Hygiene," per `docs/ARCHITECTURE_AUDIT.md`). This document covers the
Historical Intelligence phase from the AI-Assisted (Phase 3) / RCA (Phase
4) track dated 2026-07-24/25 — a distinct name was chosen deliberately to
avoid colliding with those two older documents.

## 1. What Historical Intelligence answers

Per the agreed layering (Execution → Validation → FOVE → AI-Assisted →
RCA → **Historical Intelligence** → Reporting — order corrected 2026-07-25;
see `docs/RCA_ARCHITECTURE_PROPOSAL.md`'s "Relationship with Historical
Intelligence" section for why FOVE must run first): every other layer reasons
about **one run**. AI-Assisted synthesizes cross-source anomalies within a
run; FOVE confirms a regression against one prior recording; RCA explains
*why* an effect happened within one run's evidence. Historical
Intelligence is the one layer that reasons **across runs already on
disk**: is this new, recurring, or resolved? How often does it happen? Is
this configurator getting more or less stable over time? What changed
since the last run?

It is explicitly documented (per `docs/PROJECT_STATUS_FINAL.md` and
`docs/RCA_ARCHITECTURE_PROPOSAL.md`'s own forward-looking section) as an
**independent** subsystem — not folded into AI-Assisted, FOVE, RCA, or
Reporting, and RCA may only *optionally* consume it later as a new
evidence tier (see §7).

## 2. The one genuinely open architectural decision: identity

There is no explicit build/version or manufacturer/site field anywhere in
the report schema — `meta` carries only `url`, `run_start`, `run_end`,
`duration_s`, `generated_at`. Sampling the ~145 real `report_*.json` files
already in `reports/` confirmed this is not a gap introduced by this
phase: older reports additionally carried `meta.vehicle`/`meta.brand`, but
current `reports/json_reporter.py` no longer writes those, and no
consistent alternative identity field exists across the corpus.

**Decision (explicitly approved before implementation):** group runs by
normalized `meta.url` — scheme + host lowercased, path preserved
(case-sensitive per URL spec), query string/fragment/trailing slash
stripped. "Build comparison" is therefore "the N most recent runs for
that URL," not an explicit version diff — there is no version concept
anywhere in the platform to diff against. Widening this would require a
separate, explicitly-approved change to `reports/json_reporter.py`'s
`meta` block; it was deliberately left out of this phase's scope.

## 3. Package layout

`engines/historical_intelligence/` (mirrors `engines/rca/`'s proven
4-file shape):

- **`loader.py`** (Stage 0/1) — tolerant scanning of every
  `report_*.json` in `reports_dir`, `RunRecord` construction, URL
  normalization/grouping. Reuses
  `engines.ai_assisted.evidence.extract_run_evidence()` for per-check
  status rather than re-parsing the report a second time — the same
  reuse RCA itself already relies on. A malformed/unreadable file is
  excluded and recorded with a reason in a `skipped_files` list, never
  silently dropped.
- **`trends.py`** (Stage 2) — pure functions over one identity's
  chronological `RunRecord` list: `stability_trend`, `new_recurring_
  resolved`, `frequency_table`, `comparison`. Never mutates input.
- **`findings.py`** (Stage 3) — `HistoricalIntelligenceReport` output
  dataclass + `to_dict()`.
- **`assessor.py`** — `HistoricalIntelligenceAssessor`, the single public
  facade (mirrors `RCAAssessor`/`AIAssessor`'s "one class, one `assess()`
  method" shape). Never raises.

## 4. Issue signature — the bridge across schema eras

To compare "the same issue" across runs, every non-PASS/SKIP check
produces a signature string: `"variant={v} module={m} check={c}"`. This
is **not** an independent invention — it is deliberately identical to
`engines.rca.evidence.Effect.ref`'s own format for check-kind effects, so
a check's identity is comparable across runs whether or not RCA happened
to run on either side (RCA predates this phase by one day; none of the
145 reports already on disk have an `root_cause_analysis` section at
all). When an RCA finding's `effect_ref` matches a signature exactly, its
`category` enriches that signature — index-keyed RCA findings
(`fove_regression`/`ai_finding` kinds, whose refs look like
`functional_outcome...regressions[0]`) are deliberately **not** tracked as
separate trackable issues, since there is no honest way to match an
array-index-keyed reference across runs without fabricating an identity
it doesn't have.

**A real bug in this exact mechanism was caught and fixed by adversarial
review before this phase closed** — see §8.

## 5. Output schema

```
{
  "generated_at": "...",
  "identity_url": "https://.../normalized/path",
  "runs_analyzed": N,
  "insufficient_history": bool,       # true when runs_analyzed < 2
  "skipped_files": [{"path": ..., "reason": ...}, ...],
  "stability_trend": [{"timestamp", "total_variants", "passed", "failed",
                        "skipped", "warned", "pass_rate_pct"}, ...],
  "new_issues":       [{"signature", "category", "first_seen"}, ...],
  "recurring_issues": [{"signature", "category", "occurrences",
                         "first_seen", "last_seen"}, ...],
  "resolved_issues":  [{"signature", "category", "last_seen_failing",
                         "resolved_in"}, ...],
  "frequency_table":  [{"signature", "category", "occurrences",
                         "runs_analyzed"}, ...],
  "comparison": {"previous_run", "latest_run", "added", "removed",
                 "previous_pass_rate_pct", "latest_pass_rate_pct",
                 "pass_rate_delta_pct"} | null
}
```

`insufficient_history` gates `new_issues`/`recurring_issues`/
`resolved_issues`/`comparison` (all require ≥2 runs to compare against —
with only one data point, a trend claim would be fabricated, not
computed). `stability_trend` and `frequency_table` are both meaningful
even with a single run (a one-point trend, or "1/1 runs," are still real,
non-fabricated facts) and are populated regardless.

## 6. Trigger model — standalone/on-demand, not folded into every run

Unlike AI-Assisted/RCA, this is **not** folded into
`reports/json_reporter.py`'s payload. It is triggered on demand from a
new dedicated GUI page (`gui/pages/historical_intelligence_page.py`,
7th sidebar item "History Intel," between History and Settings) — never
automatically during report generation. Rationale: this is retrospective
analysis over N already-written artifacts, not a per-run enrichment
step; embedding it would mean recomputing full-history trends on every
single run for no benefit, and the current run's own report file
doesn't exist on disk yet at payload-build time.

No new database — on-demand parse of the existing flat `reports_dir`,
consistent with `gui/pages/reports_page.py`/`gui/pages/history_page.py`'s
existing no-index pattern. Gated by `historical_intelligence_enabled`
(`config/settings.py`, default `True`, mirrors `root_cause_analysis_
enabled`'s doc-comment convention exactly); when disabled, the page shows
a disabled notice instead of the identity picker/results — the sidebar
nav entry itself is never conditionally removed, the same "always-
present, content adapts" convention every other page in this shell
follows (no change was made to `gui/sidebar.py`'s item-filtering — there
isn't any).

## 7. Relationship with RCA (forward-looking, not built this phase)

`docs/RCA_ARCHITECTURE_PROPOSAL.md`'s own "Relationship with Historical
Intelligence" section (written during Phase 4, before this phase existed)
already anticipated this layer's `frequency_table`/`recurring_issues`
becoming a new "Tier 5" evidence source a *future* RCA correlator could
cite — e.g., promoting a single-run `runtime_api` getter failure from
`plausible` to `strong` confidence if Historical Intelligence shows that
same getter has also failed in recent prior runs. That correlator is
**not built in this phase** — RCA's four-stage pipeline and closed
taxonomy are unchanged; this phase only makes the recurrence data exist
and be queryable. Building the consuming correlator is explicitly future,
separately-scoped work, consistent with "a category with zero correlators
is not a category, it's a wish."

## 8. Implementation note (2026-07-25) — what shipped, and two bugs adversarial review caught

`engines/historical_intelligence/` (4 files) plus
`gui/pages/historical_intelligence_page.py` implement this design
essentially as proposed. An independent adversarial review pass (before
this phase closed) found two real issues, both fixed:

1. **A silent category-enrichment failure**: `loader.py`'s signature for
   a module-level FAIL/WARN with no itemized `checks` list originally
   produced `"variant=V module=M"`, but `engines.rca.evidence.Effect.ref`
   produces `"variant=V module=M check="` (a literal trailing empty
   `check=`, since `Effect.kind` is `"check"` even here and `check_name`
   defaults to `""`). The two strings never matched, so RCA category
   enrichment silently and permanently failed for every module-level-only
   effect. Confirmed against the real corpus: this exact shape (a module
   FAIL/WARN with an empty checks list) occurs 22 times across the 145
   reports already on disk (`VARIANT_COMPARE`, `interior`, `accessories`,
   etc.). Latent today only because none of those 145 reports yet carry
   an `root_cause_analysis` section (RCA predates this phase by one day);
   would have silently broken as soon as RCA-enabled history accumulates.
   Fixed by matching `Effect.ref`'s exact format.
2. **An inconsistency, not a wrong output**: `trends.frequency_table()` is
   documented in its own module as "meaningful even for a single-run
   history," mirroring `stability_trend`'s treatment, but
   `assessor.py` only called it in the `runs_analyzed >= 2` branch —
   an unreachable code path contradicting the stated design intent for
   n=1. Fixed to compute it in both branches, matching `stability_trend`.

Both fixes are regression-proofed with dedicated tests (`test_load_
reports_module_level_failure_signature_matches_rca_effect_ref_format`,
`test_load_reports_enriches_module_level_failure_with_rca_category`,
`test_assess_single_run_still_populates_frequency_table`).

**Verification performed:**
- 41 new tests (33 unit across loader/trends/assessor, 2 integration
  feeding real `reports/json_reporter.py`-shaped output end-to-end,
  plus the 3 regression-proofing tests above), all passing.
- Full regression suite: 1171 tests, 0 failed, 0 errors, 1 pre-existing
  skip (up from the 1130-test baseline at RCA's close — net +41, zero
  regressions).
- Live GUI verification: launched the real app, navigated to the new
  page, and confirmed it against the actual ~145-report corpus (found 15
  real historical runs for the configured URL, rendered a correct
  15-point stability trend, a correct latest-vs-previous comparison, and
  a populated frequency table). This pass also caught and fixed a
  cosmetic layout bug (long `variant=...module=...check=...` signatures
  colliding with adjacent detail text in a fixed-width two-column row) —
  replaced with a stacked two-line row layout for signature-bearing
  sections only.
