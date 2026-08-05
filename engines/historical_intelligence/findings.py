"""
engines/historical_intelligence/findings.py -- HistoricalIntelligenceReport,
the output vocabulary for this package (Stage 3).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional


@dataclass
class HistoricalIntelligenceReport:
    """The full output of one HistoricalIntelligenceAssessor.assess() call
    for one identity (normalized URL). `insufficient_history` is True
    whenever fewer than 2 runs were found for that identity -- with only
    one data point, new/recurring/resolved/frequency/comparison cannot be
    honestly computed, so they stay empty/None rather than fabricating a
    trend from a single sample. `stability_trend` is the one section that
    stays meaningful even with a single run (a one-point trend is still a
    real fact)."""

    identity_url: str
    runs_analyzed: int = 0
    insufficient_history: bool = True
    skipped_files: List[Dict[str, str]] = field(default_factory=list)
    stability_trend: List[Dict[str, Any]] = field(default_factory=list)
    new_issues: List[Dict[str, Any]] = field(default_factory=list)
    recurring_issues: List[Dict[str, Any]] = field(default_factory=list)
    resolved_issues: List[Dict[str, Any]] = field(default_factory=list)
    frequency_table: List[Dict[str, Any]] = field(default_factory=list)
    comparison: Optional[Dict[str, Any]] = None
    generated_at: str = field(default_factory=lambda: datetime.now().isoformat())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "identity_url": self.identity_url,
            "runs_analyzed": self.runs_analyzed,
            "insufficient_history": self.insufficient_history,
            "skipped_files": self.skipped_files,
            "stability_trend": self.stability_trend,
            "new_issues": self.new_issues,
            "recurring_issues": self.recurring_issues,
            "resolved_issues": self.resolved_issues,
            "frequency_table": self.frequency_table,
            "comparison": self.comparison,
        }
