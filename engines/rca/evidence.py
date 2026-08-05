"""
engines/rca/evidence.py -- Effect Enumeration (Stage 0) and the shared
per-run EvidenceIndex (docs/RCA_ARCHITECTURE_PROPOSAL.md SS2, SS3, SS4).

Reuses engines.ai_assisted.evidence.extract_run_evidence() for Tier 1
(per-module checks) and the FOVE regression list rather than re-parsing
the report dict a second time -- the same report shape, the same coercion
rules, one shared parser. RCA adds its own light parsing only for what
that module doesn't already cover: the ai_assessment section (Tier 2) and
self_evaluation (Tier 4).

EvidenceIndex is built exactly once per run (never once per effect) --
this is a structural requirement, not an optimization: without it, cost
would grow with (effects x variants) instead of (effects). Every
EffectContext is a cheap view into the shared index, never a fresh copy.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from engines.ai_assisted.evidence import RunEvidence, VariantEvidence, extract_run_evidence


@dataclass(frozen=True)
class Effect:
    """One "effect" needing explanation -- a non-PASS/SKIP check, a FOVE
    regression entry, or an AI-Assisted finding (docs/
    RCA_ARCHITECTURE_PROPOSAL.md SS4 Stage 0)."""

    kind: str  # "check" | "fove_regression" | "ai_finding"
    variant: str
    module_kind: str
    check_name: str = ""
    source_index: int = -1

    @property
    def ref(self) -> str:
        if self.kind == "check":
            return f"variant={self.variant} module={self.module_kind} check={self.check_name}"
        if self.kind == "fove_regression":
            return f"functional_outcome.regression_intelligence.regressions[{self.source_index}]"
        if self.kind == "ai_finding":
            return f"ai_assessment.findings[{self.source_index}]"
        return f"variant={self.variant} module={self.module_kind}"


@dataclass
class EvidenceIndex:
    """Built once per run. `checks_by_name` is precomputed so
    correlate_runtime_api_instability() (and any future correlator needing
    a run-wide, name-keyed view) never has to rescan every module/variant
    per effect."""

    run: RunEvidence
    ai_findings: List[Dict[str, Any]] = field(default_factory=list)
    self_evaluation: Dict[str, Any] = field(default_factory=dict)
    checks_by_name: Dict[str, List[Tuple[str, str, str]]] = field(default_factory=dict)

    @classmethod
    def build(cls, report: Dict[str, Any]) -> "EvidenceIndex":
        if not isinstance(report, dict):
            return cls(run=RunEvidence())

        run = extract_run_evidence(report)

        ai_section = report.get("ai_assessment")
        raw_ai_findings = ai_section.get("findings") if isinstance(ai_section, dict) else None
        ai_findings = [f for f in raw_ai_findings if isinstance(f, dict)] if isinstance(raw_ai_findings, list) else []

        self_eval = report.get("self_evaluation")
        self_eval = self_eval if isinstance(self_eval, dict) else {}

        checks_by_name: Dict[str, List[Tuple[str, str, str]]] = {}
        for v in run.real_variants():
            for kind, mod in v.modules.items():
                for check in mod.checks:
                    if not isinstance(check, dict):
                        continue
                    name = str(check.get("name") or "").split("(")[0]
                    if not name:
                        continue
                    status = str(check.get("status") or "")
                    checks_by_name.setdefault(name, []).append((v.variant, kind, status))

        return cls(run=run, ai_findings=ai_findings, self_evaluation=self_eval, checks_by_name=checks_by_name)

    def variant(self, name: str) -> Optional[VariantEvidence]:
        return next((v for v in self.run.variants if v.variant == name), None)


def enumerate_effects(index: EvidenceIndex) -> List[Effect]:
    """Stage 0: a bounded, explicit rule for what counts as an effect --
    never every check (that would include PASS/SKIP), never only one
    narrow source. Runs once per run, producing the fixed worklist later
    stages iterate over."""
    effects: List[Effect] = []

    for v in index.run.real_variants():
        for kind, mod in v.modules.items():
            if mod.checks:
                for check in mod.checks:
                    if not isinstance(check, dict):
                        continue
                    status = str(check.get("status") or "")
                    if status in ("PASS", "SKIP", ""):
                        continue
                    effects.append(Effect(
                        kind="check", variant=v.variant, module_kind=kind,
                        check_name=str(check.get("name") or ""),
                    ))
            elif mod.status not in ("PASS", "SKIP", ""):
                effects.append(Effect(kind="check", variant=v.variant, module_kind=kind))

    for i, reg in enumerate(index.run.regression_findings):
        effects.append(Effect(
            kind="fove_regression", variant=reg.variant, module_kind=reg.capability_kind,
            source_index=i,
        ))

    for i, finding in enumerate(index.ai_findings):
        effects.append(Effect(
            kind="ai_finding", variant=str(finding.get("variant") or ""),
            module_kind=str(finding.get("module_kind") or ""), source_index=i,
        ))

    return effects


@dataclass
class EffectContext:
    """A cheap, per-effect view into the shared EvidenceIndex -- never a
    fresh copy of the run's evidence."""

    effect: Effect
    index: EvidenceIndex

    @property
    def variant_evidence(self) -> Optional[VariantEvidence]:
        return self.index.variant(self.effect.variant)

    def fove_regressions_for(self) -> List[Tuple[int, Any]]:
        """(index, RegressionFinding) pairs matching this effect's variant
        + capability, so correlators can cite `regressions[i]` precisely."""
        return [
            (i, r) for i, r in enumerate(self.index.run.regression_findings)
            if r.variant == self.effect.variant and r.capability_kind == self.effect.module_kind
        ]

    def ai_findings_for(self) -> List[Tuple[int, Dict[str, Any]]]:
        """(index, finding-dict) pairs matching this effect's variant."""
        return [
            (i, f) for i, f in enumerate(self.index.ai_findings)
            if f.get("variant") == self.effect.variant
        ]
