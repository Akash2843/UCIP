"""
engines/historical_intelligence — Historical Intelligence (Phase 5).

An independent, standalone subsystem — NOT part of AI-Assisted Validation
(Phase 3, single-run), FOVE (pairwise regression confirmation), RCA (Phase
4, single-run root cause reasoning), or Reporting (presentation only).
Historical Intelligence is the one layer that reasons ACROSS runs: given
every report_*.json already written to reports_dir, it answers "is this
new, recurring, or fixed?", "how often does this happen?", "is this
configurator getting more or less stable over time?", and "what changed
since the last run?".

It never inspects live Selenium evidence and never re-derives AI-Assisted/
RCA findings — it reads root_cause_analysis.findings as input when a report
has it, and falls back to raw per-check status (via engines.ai_assisted.
evidence.extract_run_evidence(), the same shared parser RCA itself reuses)
for the many reports on disk that predate Phase 3/4 entirely. Read-only:
it never sets, upgrades, or downgrades any module's PASS/FAIL/WARNING/SKIP
status, and never re-judges an already-calibrated verdict.

Package layout:
    loader.py    -- tolerant report-file scanning, RunRecord construction,
                    URL normalization/identity grouping (Stage 0/1)
    trends.py    -- pure functions over one identity's chronological
                    RunRecord history: stability trend, new/recurring/
                    resolved issues, frequency table, run comparison
                    (Stage 2)
    findings.py  -- HistoricalIntelligenceReport output dataclass (Stage 3)
    assessor.py  -- HistoricalIntelligenceAssessor, the single public facade

Identity key (the one genuinely open decision this phase resolved):
there is no explicit build/version or manufacturer/site field anywhere in
the report schema today — meta only carries url/run_start/run_end/
duration_s/generated_at. Runs are grouped by normalized meta.url (scheme+
host+path, query/fragment stripped, trailing slash removed). "Build
comparison" is therefore "the N most recent runs for that URL", not an
explicit version diff — there is no version concept anywhere in the
platform to diff against. This is a real scope limit, not an oversight;
widening it would require a separate, explicitly-approved change to
reports/json_reporter.py's meta block.

Trigger model: standalone/on-demand, triggered from the GUI's Historical
Intelligence page — never embedded into every run's own JSON payload the
way ai_assessment/root_cause_analysis are. Rationale: this is retrospective
analysis over N already-written artifacts, not a per-run enrichment step;
embedding it would mean recomputing full-history trends on every single
run for no benefit, and the current run's own report file doesn't exist on
disk yet at payload-build time. No new database — on-demand parse of the
existing flat reports_dir, consistent with gui/pages/reports_page.py and
gui/pages/history_page.py's existing no-index pattern.
"""
