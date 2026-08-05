"""
engines/rca/findings.py -- RCA's closed taxonomy and output vocabulary
(docs/RCA_ARCHITECTURE_PROPOSAL.md SS5, SS6, SS7).

New categories are added ONLY alongside a real correlator that can
populate them -- never add a string here speculatively (see this
package's __init__.py for which 3 of the 8 named categories currently
have zero correlators and why).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List

CATEGORY_ENGINE_DEFECT = "engine_defect"
CATEGORY_SITE_BEHAVIORAL_REGRESSION = "site_behavioral_regression"
CATEGORY_RENDERING_STATE_DESYNC = "rendering_state_desync"
CATEGORY_RUNTIME_API_INSTABILITY = "runtime_api_instability"
CATEGORY_STATE_LEAKAGE = "state_leakage"
CATEGORY_COVERAGE_GAP = "coverage_gap"
CATEGORY_ENVIRONMENTAL_FLAKE = "environmental_flake"
CATEGORY_UNCLASSIFIED = "unclassified"

ALL_CATEGORIES = (
    CATEGORY_ENGINE_DEFECT,
    CATEGORY_SITE_BEHAVIORAL_REGRESSION,
    CATEGORY_RENDERING_STATE_DESYNC,
    CATEGORY_RUNTIME_API_INSTABILITY,
    CATEGORY_STATE_LEAKAGE,
    CATEGORY_COVERAGE_GAP,
    CATEGORY_ENVIRONMENTAL_FLAKE,
    CATEGORY_UNCLASSIFIED,
)

# "strong" / "plausible" are the only tiers a RootCauseFinding may carry.
# "weak" is an internal correlation-strength marker only (docs/
# RCA_ARCHITECTURE_PROPOSAL.md SS6) -- it never appears as a finding's own
# confidence_tier, so it is deliberately not exported alongside the other two.
CONFIDENCE_STRONG = "strong"
CONFIDENCE_PLAUSIBLE = "plausible"


@dataclass
class RootCauseFinding:
    """One category assigned to one effect, always backed by >=1 concrete
    evidence citation -- an empty evidence_refs list is a contract
    violation, enforced here structurally, not left as a convention
    someone can forget (docs/RCA_ARCHITECTURE_PROPOSAL.md SS7)."""

    effect_ref: str
    category: str
    confidence_tier: str
    contributing_correlators: List[str] = field(default_factory=list)
    evidence_refs: List[str] = field(default_factory=list)
    reasoning: List[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.evidence_refs:
            raise ValueError(
                "RootCauseFinding requires at least one evidence_ref -- a "
                "finding with none is not a valid output."
            )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "effect_ref": self.effect_ref,
            "category": self.category,
            "confidence_tier": self.confidence_tier,
            "contributing_correlators": self.contributing_correlators,
            "evidence_refs": self.evidence_refs,
            "reasoning": self.reasoning,
        }


@dataclass
class RootCauseAssessment:
    """The full output of one RCAAssessor.assess() call."""

    findings: List[RootCauseFinding] = field(default_factory=list)
    unclassified_effects: List[str] = field(default_factory=list)
    correlators_run: List[str] = field(default_factory=list)
    correlators_failed: List[str] = field(default_factory=list)
    generated_at: str = field(default_factory=lambda: datetime.now().isoformat())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "correlators_run": self.correlators_run,
            "correlators_failed": self.correlators_failed,
            "finding_count": len(self.findings),
            "unclassified_count": len(self.unclassified_effects),
            "unclassified_effects": self.unclassified_effects,
            "findings": [f.to_dict() for f in self.findings],
        }
