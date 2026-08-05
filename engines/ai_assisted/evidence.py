"""
engines/ai_assisted/evidence.py — typed, read-only view over an existing
report dict (reports/json_reporter.py's JSONReporter._build_payload()
output — the same shape a file under reports/report_*.json already has on
disk). This is the only module in the package that knows the report's raw
field names; every detector in anomaly_detection.py works exclusively
against the dataclasses below, never the raw dict.

Deliberately generic: `kind` is whatever string the Universal Engine's own
discovery/classification already assigned a module (e.g. "colors",
"webgl_runtime", "runtime_api", "dom_baseline") — nothing here hardcodes a
vehicle, manufacturer, or fixed capability list. The four evidence sources
named for this phase (DOM Validation, Runtime API, WebGL Runtime, FOVE) are
reached by their own generic, already-established kind strings
("dom_baseline", "runtime_api"/"one3d_api", "webgl_runtime") and the
report's own top-level "functional_outcome" section — these are the
Universal Engine's own naming convention, not something invented here.

Never raises: extract_run_evidence() degrades whatever it can't parse to
an empty/inert value rather than raising, exactly like every other
discovery/report module in this codebase.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class ModuleEvidence:
    """One module's result for one variant — reports/json_reporter.py's
    VariantResult.to_dict()["modules"][kind], read verbatim."""

    kind: str
    status: str = ""
    checks: List[Dict[str, Any]] = field(default_factory=list)
    js_errors: List[str] = field(default_factory=list)
    error: Optional[str] = None

    def check_status(self, name_substring: str) -> Optional[str]:
        """The status of the first check whose name contains
        `name_substring` (case-insensitive) — used to reach a specific,
        already-named check (e.g. "context_not_lost") without assuming
        checks appear in any particular order. None if no such check
        exists in this module's results."""
        needle = name_substring.lower()
        for c in self.checks:
            if isinstance(c, dict) and needle in str(c.get("name", "")).lower():
                return c.get("status")
        return None


@dataclass
class VariantEvidence:
    variant: str
    status: str = ""
    synthetic: bool = False
    modules: Dict[str, ModuleEvidence] = field(default_factory=dict)

    def module(self, kind: str) -> Optional[ModuleEvidence]:
        return self.modules.get(kind)


@dataclass
class RegressionFinding:
    """One row from functional_outcome.regression_intelligence.regressions
    — a capability whose current-run outcome was compared against its own
    most recent prior recording. `verdict` is confidence.py's own
    DEFECT_CONFIRMED/FUNCTIONALLY_CONSISTENT/NOT_EVALUABLE vocabulary,
    read straight through, never re-judged here."""

    capability_kind: str
    variant: str
    selected_value: str = ""
    verdict: str = ""
    confidence: float = 0.0
    reasoning: str = ""


@dataclass
class RunEvidence:
    url: str = ""
    variants: List[VariantEvidence] = field(default_factory=list)
    regression_findings: List[RegressionFinding] = field(default_factory=list)
    fove_evaluable: bool = False

    def real_variants(self) -> List[VariantEvidence]:
        """Non-synthetic variants only — a synthetic row (e.g. a
        once-per-run compare step) doesn't represent a real discovered
        variant and would distort any cross-variant comparison."""
        return [v for v in self.variants if not v.synthetic]

    def variants_with_module(self, kind: str) -> List[VariantEvidence]:
        return [v for v in self.real_variants() if kind in v.modules]


def _coerce_module(kind: str, raw: Any) -> ModuleEvidence:
    if not isinstance(raw, dict):
        return ModuleEvidence(kind=kind)
    checks = raw.get("checks")
    js_errors = raw.get("js_errors")
    return ModuleEvidence(
        kind=kind,
        status=str(raw.get("status") or ""),
        checks=list(checks) if isinstance(checks, list) else [],
        js_errors=list(js_errors) if isinstance(js_errors, list) else [],
        error=raw.get("error"),
    )


def _coerce_variant(raw: Any) -> Optional[VariantEvidence]:
    if not isinstance(raw, dict):
        return None
    modules_raw = raw.get("modules")
    modules: Dict[str, ModuleEvidence] = {}
    if isinstance(modules_raw, dict):
        for kind, mod_raw in modules_raw.items():
            modules[str(kind)] = _coerce_module(str(kind), mod_raw)
    return VariantEvidence(
        variant=str(raw.get("variant") or ""),
        status=str(raw.get("status") or ""),
        synthetic=bool(raw.get("synthetic")),
        modules=modules,
    )


def _coerce_regressions(raw: Any) -> List[RegressionFinding]:
    if not isinstance(raw, list):
        return []
    out: List[RegressionFinding] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        conf = item.get("confidence_result")
        conf = conf if isinstance(conf, dict) else {}
        out.append(RegressionFinding(
            capability_kind=str(item.get("capability_kind") or ""),
            variant=str(item.get("variant") or ""),
            selected_value=str(item.get("selected_value") or ""),
            verdict=str(conf.get("verdict") or ""),
            confidence=float(conf.get("confidence") or 0.0),
            reasoning=str(conf.get("reasoning") or ""),
        ))
    return out


def extract_run_evidence(report: Dict[str, Any]) -> RunEvidence:
    """The one entry point into this module. `report` is a full report
    dict — either freshly loaded from reports/report_*.json or the
    equivalent in-memory payload reports/json_reporter.py builds before
    writing it. Never raises; a malformed or partial report degrades to
    whatever sub-parts it can still read, never an exception."""
    try:
        if not isinstance(report, dict):
            return RunEvidence()

        meta = report.get("meta")
        url = str((meta or {}).get("url") or "") if isinstance(meta, dict) else ""

        variants_raw = report.get("variants")
        variants = [v for v in (
            _coerce_variant(r) for r in variants_raw
        ) if v is not None] if isinstance(variants_raw, list) else []

        fove = report.get("functional_outcome")
        fove = fove if isinstance(fove, dict) else {}
        regression_section = fove.get("regression_intelligence")
        regression_section = regression_section if isinstance(regression_section, dict) else {}

        return RunEvidence(
            url=url,
            variants=variants,
            regression_findings=_coerce_regressions(regression_section.get("regressions")),
            fove_evaluable=bool(regression_section.get("evaluable")),
        )
    except Exception:
        return RunEvidence()
