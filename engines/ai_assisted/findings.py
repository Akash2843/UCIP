"""
engines/ai_assisted/findings.py — what a detector produces.

Deliberately a different vocabulary from FOVE's PASS/FAIL/WARNING/SKIP
(confidence.py's DEFECT_CONFIRMED/FUNCTIONALLY_CONSISTENT/NOT_EVALUABLE,
verification.py's CONFIRMED/REJECTED/INCONCLUSIVE): `severity` here is
info/notice/warning/critical, an explicitly different word set so a
reader — human or code — can never mistake an AI finding for an actual
check verdict. This layer never sets, upgrades, or downgrades any real
status; a Finding is a "worth a human's attention" flag, not a pass/fail.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List

# Ordered weakest to strongest — mirrors plugins/base.py's own
# _VERDICT_SEVERITY convention (a small int table, worst-wins ordering),
# applied here to a deliberately distinct vocabulary.
SEVERITY_ORDER: Dict[str, int] = {"info": 0, "notice": 1, "warning": 2, "critical": 3}


@dataclass
class Finding:
    """One anomaly/observation, produced by exactly one detector.

    `confidence` (0.0-1.0) is the detector's own calibrated strength in
    this specific finding — reused directly from an underlying FOVE
    confidence_result where one already exists (never re-judged), or
    derived from the detector's own explicit, documented arithmetic
    (e.g. agreement ratio across variants) where it doesn't. Never a
    placeholder constant.

    `reasoning` is always a complete sentence explaining WHY this fired —
    this package's core discipline, inherited from every oracle before
    it: no bare score without an explanation a human can check.
    """

    detector: str
    severity: str
    confidence: float
    summary: str
    reasoning: str
    variant: str = ""
    module_kind: str = ""
    evidence_refs: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "detector": self.detector,
            "severity": self.severity,
            "confidence": round(self.confidence, 3),
            "summary": self.summary,
            "reasoning": self.reasoning,
            "variant": self.variant,
            "module_kind": self.module_kind,
            "evidence_refs": self.evidence_refs,
        }


@dataclass
class AIAssessment:
    """The full output of one AIAssessor.assess() call."""

    findings: List[Finding] = field(default_factory=list)
    detectors_run: List[str] = field(default_factory=list)
    detectors_failed: List[str] = field(default_factory=list)
    generated_at: str = field(default_factory=lambda: datetime.now().isoformat())

    def severity_counts(self) -> Dict[str, int]:
        counts = {k: 0 for k in SEVERITY_ORDER}
        for f in self.findings:
            counts[f.severity] = counts.get(f.severity, 0) + 1
        return counts

    def to_dict(self) -> Dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "detectors_run": self.detectors_run,
            "detectors_failed": self.detectors_failed,
            "finding_count": len(self.findings),
            "severity_counts": self.severity_counts(),
            "findings": [f.to_dict() for f in self.findings],
        }
