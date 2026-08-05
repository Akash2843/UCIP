"""
engines/ai_assisted/assessor.py — AIAssessor, the single public facade for
this package (mirrors discovery/webgl/inspector.py::WebGLInspector's own
"one class every other caller uses" convention).
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List

from engines.ai_assisted import anomaly_detection as _detectors
from engines.ai_assisted.evidence import RunEvidence, extract_run_evidence
from engines.ai_assisted.findings import SEVERITY_ORDER, AIAssessment, Finding

# Registration is a plain, explicit list — not a decorator/registry
# machinery like plugins/registry.py's PluginRegistry, since this
# package deliberately does not participate in that plugin system at all
# (it never runs in the browser/per-variant loop plugins run in). Adding a
# new detector is adding a function above and one line here.
_DETECTORS: List[Callable[[RunEvidence], List[Finding]]] = [
    _detectors.detect_confirmed_regressions,
    _detectors.detect_dom_webgl_contradiction,
    _detectors.detect_variant_status_outlier,
    _detectors.detect_silent_evidence_gap,
]


class AIAssessor:
    """Runs every registered detector against one report's evidence and
    aggregates the result. Never raises: a single detector's exception is
    caught and recorded in `detectors_failed`, never allowed to blank out
    every other detector's findings — the same fault-isolation discipline
    discovery/webgl/inspector.py's WebGLInspector._safe() already applies
    one layer down, applied here across detectors instead of across
    per-concern reads."""

    def assess(self, report: Dict[str, Any]) -> AIAssessment:
        run = extract_run_evidence(report)
        findings: List[Finding] = []
        ran: List[str] = []
        failed: List[str] = []

        for detector in _DETECTORS:
            name = getattr(detector, "__name__", str(detector))
            try:
                findings.extend(detector(run))
                ran.append(name)
            except Exception:
                failed.append(name)

        findings.sort(key=lambda f: SEVERITY_ORDER.get(f.severity, 0), reverse=True)
        return AIAssessment(findings=findings, detectors_run=ran, detectors_failed=failed)
