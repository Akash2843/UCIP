"""
engines/rca/correlators.py -- the correlation logic itself (docs/
RCA_ARCHITECTURE_PROPOSAL.md SS4 Stage 2). Every correlator below is a
pure function: EffectContext in, Optional[Correlation] out. Never touches
a driver, never re-executes a check, never re-judges an already-
calibrated verdict (reuses FOVE's own confidence_result.confidence rather
than re-deriving one). Each is independently fault-isolated by
assessor.RCAAssessor -- one correlator raising never blocks the others.

Four correlators ship in this initial implementation (see this package's
__init__.py for why the other 3 named categories have none yet). Effects
that don't match any of these four are correctly reported as
unclassified, never forced into a weak, invented category.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, List, Optional

from engines.functional_outcome.confidence import DEFECT_CONFIRMED, NOT_EVALUABLE
from engines.rca.evidence import EffectContext
from engines.rca.findings import (
    CATEGORY_COVERAGE_GAP,
    CATEGORY_RENDERING_STATE_DESYNC,
    CATEGORY_RUNTIME_API_INSTABILITY,
    CATEGORY_SITE_BEHAVIORAL_REGRESSION,
)

_WEBGL_CONTEXT_CHECKS = ("context_not_lost", "webgl_context")
_RUNTIME_API_KINDS = ("runtime_api", "one3d_api")


@dataclass
class Correlation:
    """One correlator's opinion for one effect -- always carries >=1
    evidence_ref (enforced by construction: every correlator below returns
    None rather than an empty-refs Correlation)."""

    category: str
    evidence_refs: List[str] = field(default_factory=list)
    reasoning: str = ""


def correlate_site_behavioral_regression(ctx: EffectContext) -> Optional[Correlation]:
    """FOVE already confirmed a regression for this exact capability+
    variant -- reuses FOVE's own calibrated confidence, never re-judges it
    (docs/RCA_ARCHITECTURE_PROPOSAL.md SS6)."""
    matches = [(i, r) for i, r in ctx.fove_regressions_for() if r.verdict == DEFECT_CONFIRMED]
    if not matches:
        return None
    i, reg = matches[0]
    return Correlation(
        category=CATEGORY_SITE_BEHAVIORAL_REGRESSION,
        evidence_refs=[f"functional_outcome.regression_intelligence.regressions[{i}]"],
        reasoning=(
            f"FOVE confirmed a regression for {reg.capability_kind!r} on variant "
            f"{reg.variant!r} against its own prior recording (confidence="
            f"{reg.confidence:.2f})."
        ),
    )


def correlate_rendering_state_desync(ctx: EffectContext) -> Optional[Correlation]:
    """DOM/JS-reported state and the live 3D scene disagree -- the
    "WebGL-blindness" family. Scoped to effects on webgl_runtime/
    dom_baseline (or the AI-Assisted finding itself) so this never fires
    for an unrelated FAIL elsewhere in the same variant."""
    if ctx.effect.kind == "ai_finding":
        candidate_findings = [(ctx.effect.source_index, ctx.index.ai_findings[ctx.effect.source_index])]
    elif ctx.effect.module_kind in ("webgl_runtime", "dom_baseline"):
        candidate_findings = ctx.ai_findings_for()
    else:
        return None

    refs: List[str] = []
    reasons: List[str] = []
    for i, f in candidate_findings:
        if f.get("detector") != "detect_dom_webgl_contradiction":
            continue
        refs.append(f"ai_assessment.findings[{i}]")
        reasons.append(f.get("summary") or "DOM/WebGL contradiction detected.")

    if ctx.effect.module_kind in ("webgl_runtime", "dom_baseline"):
        ve = ctx.variant_evidence
        webgl = ve.module("webgl_runtime") if ve is not None else None
        if webgl is not None:
            for check_name in _WEBGL_CONTEXT_CHECKS:
                if webgl.check_status(check_name) == "FAIL":
                    refs.append(f"variant={ctx.effect.variant} module=webgl_runtime check={check_name}")
                    reasons.append(f"webgl_runtime's {check_name!r} check reported FAIL.")

    if not refs:
        return None
    return Correlation(
        category=CATEGORY_RENDERING_STATE_DESYNC,
        evidence_refs=refs,
        reasoning=" ".join(reasons),
    )


def correlate_runtime_api_instability(ctx: EffectContext) -> Optional[Correlation]:
    """The same named getter/method fails across >=2 otherwise-unrelated
    module/variant pairs this run -- exactly the reasoning that already
    hand-diagnosed the real getModel timeout incident before RCA existed
    (docs/RCA_ARCHITECTURE_PROPOSAL.md SS10 Example 2).

    Scoped to runtime_api/one3d_api module kinds only -- adversarial review
    found that without this scope, two unrelated site-derived toggle labels
    that happen to share a parenthesis-truncated prefix (e.g. "Roof Rails
    (Black) OFF" and "Roof Rails (Silver) OFF", both real automotive
    accessory label shapes) would collide into a fabricated "runtime API
    instability" finding for two checks that were never a getter/method
    call at all."""
    if ctx.effect.kind != "check" or not ctx.effect.check_name:
        return None
    if ctx.effect.module_kind not in _RUNTIME_API_KINDS:
        return None
    name = ctx.effect.check_name.split("(")[0]
    if not name:
        return None
    occurrences = ctx.index.checks_by_name.get(name, [])
    failing_contexts = sorted({
        (variant, module) for variant, module, status in occurrences
        if status == "FAIL" and module in _RUNTIME_API_KINDS
    })
    if len(failing_contexts) < 2:
        return None
    return Correlation(
        category=CATEGORY_RUNTIME_API_INSTABILITY,
        evidence_refs=[f"variant={v} module={m} check={name}" for v, m in failing_contexts],
        reasoning=(
            f"{name!r} failed across {len(failing_contexts)} otherwise-unrelated "
            f"module/variant pairs this run: "
            + ", ".join(f"{m}@{v}" for v, m in failing_contexts) + "."
        ),
    )


def correlate_coverage_gap(ctx: EffectContext) -> Optional[Correlation]:
    """Not really a functional failure -- a symptom of missing discovery/
    verification depth, per FOVE's own NOT_EVALUABLE verdict or
    AI-Assisted's silent-evidence-gap detector."""
    refs: List[str] = []
    reasons: List[str] = []

    for i, r in ctx.fove_regressions_for():
        if r.verdict == NOT_EVALUABLE:
            refs.append(f"functional_outcome.regression_intelligence.regressions[{i}]")
            reasons.append("FOVE could not evaluate this capability (insufficient evidence).")

    for i, f in ctx.ai_findings_for():
        if f.get("detector") == "detect_silent_evidence_gap" and f.get("module_kind") == ctx.effect.module_kind:
            refs.append(f"ai_assessment.findings[{i}]")
            reasons.append(f.get("summary") or "Evidence source unavailable across all attempted variants.")

    if not refs:
        return None
    return Correlation(category=CATEGORY_COVERAGE_GAP, evidence_refs=refs, reasoning=" ".join(reasons))


CORRELATORS: List[Callable[[EffectContext], Optional[Correlation]]] = [
    correlate_site_behavioral_regression,
    correlate_rendering_state_desync,
    correlate_runtime_api_instability,
    correlate_coverage_gap,
]
