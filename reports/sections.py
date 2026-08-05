"""
reports/sections.py — ReportSections (Phase 6, Final Reporting Integration).

A pure data container, not a computation. `JSONReporter`/`HTMLReporter`
accept one of these as a required argument and render it as given — they
never compute a section themselves (no `AIAssessor`/`RCAAssessor`/
`engines.functional_outcome`/`reports.self_evaluation`/`reports.
unknown_components` import in either reporter anymore). Whoever generates
a report (`gui/app.py`, `launcher.py`) computes each field exactly once
and constructs this.

`ai_assessment`/`root_cause_analysis`/`baseline_comparison` default to
`None` because they are legitimately, permanently absent for a given run
(their config flag is off) — `None` here means "omit this section,"
never "not supplied yet, please compute it." There is no fallback path
anywhere that turns a missing/`None` field into a live computation; a
caller that truly forgot a required field gets a `TypeError` at
construction time, not a silent recomputation — a programmer error
surfaces immediately, per this project's "no fallback execution paths"
rule (docs/FINAL_REPORTING_INTEGRATION_PROPOSAL.md §12).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class ReportSections:
    # Always computed, unconditional (no config flag gates any of these
    # three) -- required, no default, so a caller that forgot one gets a
    # TypeError at construction time rather than a silently-missing section.
    self_evaluation: Dict[str, Any]
    functional_outcome: Dict[str, Any]
    unknown_components: List[Dict[str, Any]]
    # Conditionally computed (config-flag-gated) -- None is a legitimate,
    # permanent "this run has it disabled" value, never "not supplied yet."
    ai_assessment: Optional[Dict[str, Any]] = None
    root_cause_analysis: Optional[Dict[str, Any]] = None
    baseline_comparison: Optional[Dict[str, Any]] = None
