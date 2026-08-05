"""
engines/functional_outcome/confidence.py — shared scoring contract for
every functional-defect detector (Regression Intelligence today;
FOVE's oracles, Functional Anomaly Engine, Content Presence Engine, Root
Cause Analysis in later steps).

Mirrors discovery/verification.py's VerificationEngine as a PARADIGM —
independent weighted evidence, no single weak signal confirms alone,
three honest verdicts instead of a forced binary call — without reusing
its constants. "Did something change" (verification.py's question) and
"did it change correctly" (this module's question) are different
questions on a different scale; this module calibrates its own
threshold rather than importing CONFIRM_WEIGHT.

Never raises: a malformed evidence list degrades to NOT_EVALUABLE with
the failure recorded in `reasoning`, never an exception into the caller.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

# ── Verdicts ─────────────────────────────────────────────────────────────────
DEFECT_CONFIRMED = "defect_confirmed"
FUNCTIONALLY_CONSISTENT = "functionally_consistent"
NOT_EVALUABLE = "not_evaluable"

# Independently-tunable defaults — a detector may override per call.
DEFAULT_CONFIRM_WEIGHT = 0.6       # min summed defect-supporting weight to confirm
DEFAULT_MIN_OBSERVATION_WEIGHT = 0.6  # min total observed weight to dare say "consistent"


@dataclass
class Evidence:
    """One independent signal contributed by a detector.

    `supports_defect`: True if this signal points toward a functional
    defect, False if it points toward correct/consistent behaviour.
    `weight`: independent evidence strength (0.0-1.0) — the detector's
    own calibrated confidence in this specific signal, not a probability.
    """

    source: str
    weight: float
    supports_defect: bool
    detail: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "weight": round(self.weight, 3),
            "supports_defect": self.supports_defect,
            "detail": self.detail,
        }


@dataclass
class ConfidenceResult:
    verdict: str
    confidence: float
    evidence: List[Evidence] = field(default_factory=list)
    reasoning: str = ""

    @property
    def is_defect(self) -> bool:
        return self.verdict == DEFECT_CONFIRMED

    def sources_used(self) -> List[str]:
        return [e.source for e in self.evidence]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "verdict": self.verdict,
            "confidence": round(self.confidence, 3),
            "evidence": [e.to_dict() for e in self.evidence],
            "sources": self.sources_used(),
            "reasoning": self.reasoning,
        }


def _not_evaluable(reason: str) -> ConfidenceResult:
    return ConfidenceResult(verdict=NOT_EVALUABLE, confidence=0.0, reasoning=reason)


def score(
    evidence: Optional[List[Evidence]],
    confirm_weight: float = DEFAULT_CONFIRM_WEIGHT,
    min_observation_weight: float = DEFAULT_MIN_OBSERVATION_WEIGHT,
) -> ConfidenceResult:
    """Combine independent evidence into one of three honest verdicts.

    DEFECT_CONFIRMED requires the summed defect-supporting weight to reach
    `confirm_weight` — no single weak signal can reach that alone, exactly
    verification.py's "no single weak channel confirms" discipline applied
    to defect evidence instead of change evidence. It ALSO requires the
    consistent-supporting weight to stay below that same bar — root-cause
    analysis (2026-07-18, Finding 3) proved this function previously had no
    way for overwhelming positive evidence to outweigh a single borderline
    channel: two independent, non-interacting sums were computed, and only
    the defect-supporting one gated confirmation, so a real, working action
    with just one legitimately-irrelevant quiet channel could confirm as a
    "defect" regardless of how strongly everything else showed it worked.
    When BOTH sides have independently substantial evidence, that's a
    genuine conflict, not proof of anything — the honest answer is
    NOT_EVALUABLE, not a forced pick of whichever sum happened to be larger.

    FUNCTIONALLY_CONSISTENT requires the engine to have actually had
    enough observation power (summed weight across ALL evidence, not just
    defect-supporting) to dare say "nothing wrong" — never inferred from
    silence alone.

    Otherwise NOT_EVALUABLE — never a fabricated verdict from thin
    evidence. This is the expected, common result for many detectors on
    many sites, not an error state.
    """
    try:
        items = list(evidence or [])
        clean: List[Evidence] = []
        for e in items:
            if not isinstance(e, Evidence):
                continue
            w = float(e.weight)
            if w != w or w < 0:  # NaN or negative — never let bad input corrupt the sum
                continue
            clean.append(e)

        if not clean:
            return _not_evaluable("no evidence supplied")

        defect_weight = min(sum(e.weight for e in clean if e.supports_defect), 1.0)
        consistent_weight = sum(e.weight for e in clean if not e.supports_defect)
        observed_weight = defect_weight + consistent_weight
        defect_sources = [e.source for e in clean if e.supports_defect]

        if defect_weight >= confirm_weight and consistent_weight < confirm_weight:
            return ConfidenceResult(
                verdict=DEFECT_CONFIRMED,
                confidence=defect_weight,
                evidence=clean,
                reasoning=(
                    f"independent defect evidence from {defect_sources} "
                    f"(weight {defect_weight:.2f} >= {confirm_weight:.2f})"
                ),
            )
        if defect_weight == 0 and observed_weight >= min_observation_weight:
            return ConfidenceResult(
                verdict=FUNCTIONALLY_CONSISTENT,
                confidence=min(observed_weight, 1.0),
                evidence=clean,
                reasoning=(
                    f"no defect-supporting evidence across {len(clean)} signal(s) "
                    f"(observation weight {observed_weight:.2f} >= {min_observation_weight:.2f})"
                ),
            )
        if defect_weight >= confirm_weight:
            # Both sides independently cleared the bar — genuine conflicting
            # evidence, not proof of anything. Never picked by whichever sum
            # happens to be larger (see Finding 3 in the docstring above).
            reason = (
                f"conflicting evidence: defect weight {defect_weight:.2f} >= {confirm_weight:.2f} "
                f"but consistent weight {consistent_weight:.2f} is also >= {confirm_weight:.2f} "
                "— not confirmed without dominant evidence"
            )
        elif defect_weight > 0:
            reason = (
                f"weak defect evidence only: {defect_sources} "
                f"(weight {defect_weight:.2f} < {confirm_weight:.2f})"
            )
        else:
            reason = (
                f"insufficient observation power "
                f"(weight {observed_weight:.2f} < {min_observation_weight:.2f})"
            )
        return ConfidenceResult(
            verdict=NOT_EVALUABLE, confidence=defect_weight,
            evidence=clean, reasoning=reason,
        )
    except Exception as exc:
        return _not_evaluable(f"scoring raised: {exc}")


def compose_chain_confidence(
    results: List[ConfidenceResult],
    correlation_strength: float = 1.0,
) -> ConfidenceResult:
    """Combine several already-scored findings into one chain-level
    result (Root Cause Analysis's job: e.g. 'overlay left open' + 'panel
    reported empty 3s later'). Never rescoring the individual findings —
    only composing what confidence.score() already computed for each,
    discounted by how tightly correlated the caller judges the chain to
    be (0.0-1.0; 1.0 = certain the findings are the same causal event)."""
    try:
        confirmed = [r for r in (results or []) if r.verdict == DEFECT_CONFIRMED]
        if not confirmed:
            return _not_evaluable("no confirmed findings in this chain")
        factor = max(0.0, min(1.0, correlation_strength))
        chained = min(sum(r.confidence for r in confirmed) * factor / len(confirmed), 1.0) \
            if len(confirmed) > 1 else confirmed[0].confidence * factor
        merged_evidence = [e for r in confirmed for e in r.evidence]
        return ConfidenceResult(
            verdict=DEFECT_CONFIRMED if chained >= DEFAULT_CONFIRM_WEIGHT * factor else NOT_EVALUABLE,
            confidence=chained,
            evidence=merged_evidence,
            reasoning=(
                f"chain of {len(confirmed)} confirmed finding(s), "
                f"correlation_strength={factor:.2f}"
            ),
        )
    except Exception as exc:
        return _not_evaluable(f"chain composition raised: {exc}")
