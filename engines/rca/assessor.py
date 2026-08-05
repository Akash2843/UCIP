"""
engines/rca/assessor.py -- RCAAssessor, the single public facade for this
package (mirrors engines/ai_assisted/assessor.py's AIAssessor exactly).
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List

from engines.rca.correlators import CORRELATORS
from engines.rca.evidence import EffectContext, EvidenceIndex, enumerate_effects
from engines.rca.findings import (
    CONFIDENCE_PLAUSIBLE,
    CONFIDENCE_STRONG,
    RootCauseAssessment,
    RootCauseFinding,
)


class RCAAssessor:
    """Runs every registered correlator against every enumerated effect
    and aggregates the result. Never raises: a single correlator's
    exception is caught and recorded in `correlators_failed`, never
    allowed to blank out every other correlator's findings for that
    effect -- the same fault-isolation discipline AIAssessor already
    applies one layer down.

    Confidence tier (docs/RCA_ARCHITECTURE_PROPOSAL.md SS6): "strong"
    requires >=2 DISTINCT correlators contributing to the same category
    for the same effect, never just one correlator citing multiple
    evidence refs internally (that is one opinion citing two facts, not
    two independent opinions). With exactly one correlator shipped per
    category today, "strong" cannot yet fire for any finding -- this is
    intentional, not a bug. Whoever adds a SECOND correlator for an
    EXISTING category in a future phase must first confirm the two are
    genuinely anchored in different evidence tiers before this becomes
    reachable -- counting two same-tier correlators as independent would
    silently reintroduce the exact confidence-inflation risk Phase 3 was
    rejected for.
    """

    def assess(self, report: Dict[str, Any]) -> RootCauseAssessment:
        index = EvidenceIndex.build(report)
        effects = enumerate_effects(index)

        ran: List[str] = []
        failed: List[str] = []
        findings: List[RootCauseFinding] = []
        unclassified: List[str] = []

        for effect in effects:
            ctx = EffectContext(effect=effect, index=index)
            by_category: Dict[str, list] = defaultdict(list)

            for correlator in CORRELATORS:
                name = getattr(correlator, "__name__", str(correlator))
                if name not in ran:
                    ran.append(name)
                try:
                    result = correlator(ctx)
                except Exception:
                    if name not in failed:
                        failed.append(name)
                    continue
                if result is not None:
                    by_category[result.category].append((name, result))

            effect_had_finding = False
            for category, contributions in by_category.items():
                distinct_correlators = sorted({name for name, _ in contributions})
                tier = CONFIDENCE_STRONG if len(distinct_correlators) >= 2 else CONFIDENCE_PLAUSIBLE
                evidence_refs = sorted({ref for _, corr in contributions for ref in corr.evidence_refs})
                reasoning = [corr.reasoning for _, corr in contributions]
                findings.append(RootCauseFinding(
                    effect_ref=effect.ref,
                    category=category,
                    confidence_tier=tier,
                    contributing_correlators=distinct_correlators,
                    evidence_refs=evidence_refs,
                    reasoning=reasoning,
                ))
                effect_had_finding = True

            if not effect_had_finding:
                unclassified.append(effect.ref)

        return RootCauseAssessment(
            findings=findings,
            unclassified_effects=unclassified,
            correlators_run=ran,
            correlators_failed=failed,
        )
