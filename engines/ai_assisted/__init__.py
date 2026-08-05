"""
engines/ai_assisted — AI Assisted Validation.

An optional, read-only reasoning layer on top of the existing framework.
It does not drive a browser, does not call ValidationPlugin.run() or any
page/adapter method, and does not decide any check's PASS/FAIL/WARNING/
SKIP status — every one of those verdicts is already final by the time
this package ever sees them. What it does: read an already-produced run's
evidence (a JSON report — or the equivalent in-memory dict — produced by
reports/json_reporter.py) and reason ACROSS the four evidence sources
already gathered for it (DOM Validation, Runtime API, WebGL Runtime, FOVE)
to surface anomalies a single evidence source, taken alone, would not
catch — the same "no single failed signal invalidates a successful
interaction, but independent evidence corroborates" philosophy
discovery/verification.py and engines/functional_outcome/ already apply
one level down, applied here one level up, across sources instead of
across channels.

Package layout:
    evidence.py           — RunEvidence/VariantEvidence/ModuleEvidence/
                             RegressionFinding: a typed, read-only view over
                             an existing report dict. extract_run_evidence()
                             is the only function that touches the report's
                             raw shape; every detector below works only
                             against these dataclasses.
    findings.py            — Finding/AIAssessment: what a detector produces.
                             Deliberately a different vocabulary from FOVE's
                             PASS/FAIL/WARNING/SKIP (severity: info/notice/
                             warning/critical) so an AI finding can never be
                             mistaken for an actual check verdict.
    anomaly_detection.py     — the detectors themselves: pure functions,
                             RunEvidence in, List[Finding] out, each
                             independent and individually fault-isolated.
    assessor.py                — AIAssessor: runs every detector, aggregates
                             and severity-sorts the results, never raises.

Nothing here imports runner/, plugins/, discovery/, or adapters/ — this
package's only input is the report dict every one of those layers already
finished producing. See tools/ai_assisted_validate.py for the standalone
entry point and docs/AI_ASSISTED_VALIDATION_DESIGN.md for the full design
record (why each detector exists, what it deliberately does not claim).
"""
