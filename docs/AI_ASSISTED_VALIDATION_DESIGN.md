# AI Assisted Validation — Design Record

**Status:** Current reference — design record for AI-Assisted Validation (Phase 3), still the live implementation. See `docs/PROJECT_STATUS_FINAL.md` for overall current status.

**Baseline Freeze (2026-07-21):** confirmed production-stable via the full
regression suite (1056 collected, 1055 passed, 0 failed, 1 pre-existing
skip). See `docs/PROJECT_STATUS_FINAL.md` for the current, authoritative
project-wide status.

**Status:** Implemented, 2026-07-21. Approved as the roadmap phase after
Regression (WebGL Runtime + WebGL Validation Layer + FOVE Integration all
confirmed production-stable). Optional, additive, read-only — this document
is both the design record and the as-built reference (no separate research
phase preceded this one, unlike the WebGL Runtime Layer's own five docs).

## 1. What "AI" means here, and why

The brief explicitly separated two things: "AI should perform reasoning and
anomaly detection, **not execute validations**." That single sentence
determined the whole architecture. This is not a new plugin, not a new
browser interaction, not a new discovery phase — it is a reasoning layer
that runs entirely after a validation run has already finished producing
its report, over data that already exists.

It is also not an LLM integration. Nothing in this codebase's existing
conventions (weighted evidence, confidence scoring, explainable oracles —
`discovery/verification.py`, `engines/functional_outcome/`) suggested one,
and introducing an external network/API-key dependency for a "reasoning"
layer would have been a large, unrequested architectural commitment with
its own cost/latency/availability/security surface. Instead, "AI" here
means the same thing `engines/functional_outcome/`'s oracles already are:
automated reasoning over independently-weighted evidence, producing an
explained, confidence-scored, honestly-uncertain-when-appropriate verdict
— applied one level up, across evidence *sources* instead of across
per-channel signals. Every finding this layer produces carries a
`reasoning` string a human can check against the underlying evidence
directly; there is no black box anywhere in this design.

## 2. Package layout

```
engines/ai_assisted/
    __init__.py            — scope/boundary docstring
    evidence.py             — RunEvidence/VariantEvidence/ModuleEvidence/
                              RegressionFinding + extract_run_evidence()
    findings.py               — Finding/AIAssessment (severity vocabulary:
                              info/notice/warning/critical — deliberately
                              distinct from FOVE's PASS/FAIL/WARNING/SKIP)
    anomaly_detection.py       — the four detectors (pure functions)
    assessor.py                 — AIAssessor, the public facade

tools/ai_assisted_validate.py — standalone entry point (mirrors
    tools/webgl_validate.py's zero-footprint conventions)

tests/unit/test_ai_assisted_validation.py — 27 tests, no driver/browser
```

Nothing in `engines/ai_assisted/` imports `runner/`, `plugins/`,
`discovery/`, or `adapters/`. Its only dependency outside itself is
`engines.functional_outcome.confidence.DEFECT_CONFIRMED` (reusing the
canonical verdict constant rather than hardcoding the string
`"defect_confirmed"`). This is a stronger form of "optional layer on top
of the existing framework" than a plugin would have been: it is
structurally incapable of affecting anything upstream, because nothing
upstream depends on it and it depends on nothing upstream except a report
dict already sitting on disk.

## 3. How AI consumes existing evidence

The only input is a report dict — the exact shape
`reports/json_reporter.py`'s `JSONReporter._build_payload()` already
produces and already writes to `reports/report_*.json`. `evidence.
extract_run_evidence()` is the one function that knows this raw shape;
every detector works only against its typed output.

The four named evidence sources map onto the report's own, already-generic
fields — nothing here invents a new taxonomy:

| Evidence source | Where it lives in the report |
|---|---|
| DOM Validation | `variants[].modules["dom_baseline"]` |
| Runtime API | `variants[].modules["runtime_api"]` (or legacy `"one3d_api"`) |
| WebGL Runtime | `variants[].modules["webgl_runtime"]` |
| FOVE | `functional_outcome.regression_intelligence.regressions[]`, plus any `"... FUNCTIONAL OUTCOME"` check `plugins/base.py`'s `fold_reconciliation()` already folded into a module's own `checks` |

`kind` strings (`"colors"`, `"webgl_runtime"`, …) are read as opaque
values — never matched against a fixed vehicle/manufacturer vocabulary.
A site with no WebGL canvas simply never has a `"webgl_runtime"` key in
any variant's modules, and every detector already treats "never present"
as normal, not anomalous (see `detect_silent_evidence_gap`'s docstring).

## 4. How AI decisions are produced

Four independent, pure-function detectors (`anomaly_detection.py`), each
`RunEvidence -> List[Finding]`, run and fault-isolated by `AIAssessor.
assess()` — one detector raising is caught, recorded in
`detectors_failed`, and never blocks the others (mirrors `discovery/
webgl/inspector.py`'s own `WebGLInspector._safe()` per-concern isolation,
applied here per-detector).

1. **`detect_confirmed_regressions`** — surfaces `functional_outcome.
   regression_intelligence` rows whose verdict is already
   `DEFECT_CONFIRMED`. Confidence is reused directly from
   `confidence.score()`'s own computed value — never re-judged. This is
   synthesis, not new inference: pulling an already-strong FOVE signal to
   the top of the assessment rather than leaving it buried in a nested
   array.
2. **`detect_dom_webgl_contradiction`** — the flagship cross-source check:
   `dom_baseline` reporting PASS says the page loaded with no JS errors;
   it says nothing about whether the 3D scene is actually rendering.
   Cross-referencing it against `webgl_runtime`'s own `context_not_lost`/
   `webgl_context`/`draw_calls_observed` checks catches a page that looks
   structurally fine while its WebGL canvas is dead or drawing nothing —
   something neither evidence source, read alone, would ever produce.
   Graduated severity: a lost/gone context is `critical` (specific,
   positive evidence); a single zero-draw-call reading is `notice` only,
   inheriting `webgl_runtime`'s own documented caution that one sampled
   frame reading zero draw calls is weak, not confirming, evidence.
3. **`detect_variant_status_outlier`** — statistical outlier detection:
   for a capability discovered on enough variants (>=3) to form a real
   majority (>50%), a lone disagreeing variant is flagged, confidence =
   the majority's own agreement ratio. Directly generalizes `self_
   consistency.py`'s "an isolated collision is different evidence than
   everyone colliding" reasoning from per-channel evidence to whole-module
   status across variants. Ignores synthetic rows (compare steps aren't
   real variants) and requires a genuine majority, not a 50/50 split.
4. **`detect_silent_evidence_gap`** — coverage/observability anomaly: an
   evidence source that was discovered/attempted but produced only SKIP
   across every variant it appeared in. Never fires when a source was
   never present at all (a 2D configurator legitimately has no
   `webgl_runtime` — that's normal, not a gap).

`AIAssessor.assess()` aggregates every surviving finding, sorts by
severity (critical first), and returns an `AIAssessment` — `to_dict()`
gives `detectors_run`, `detectors_failed`, `severity_counts`, and the full
`findings` list, each with its own `reasoning`.

## 5. Why these four, and not more

Each detector targets something the *existing* single-source checks
structurally cannot see on their own: FOVE's own historical comparison is
buried in a nested array (detector 1 surfaces it); DOM validation has no
visibility into WebGL state and vice versa (detector 2); a single
variant's result has no visibility into how every *other* variant behaved
for the same capability (detector 3); a module quietly SKIPping every time
produces no signal that it happened *systematically* rather than once
(detector 4). No detector invents a new pass/fail judgment about a vehicle
feature — every one reasons about the *shape and relationships* of
already-produced evidence.

## 6. What this phase deliberately did not do

- Did not modify any `ValidationPlugin`, `plugins/base.py`, or
  `plugins/registry.py` — the plugin architecture is completely untouched.
- Did not modify `runner/execution_engine.py`, `reports/json_reporter.py`,
  or any discovery/pipeline file — this layer is invoked only by the
  standalone `tools/ai_assisted_validate.py`, exactly like `tools/
  webgl_validate.py` before it, until a future, separately-approved phase
  wires it into the live pipeline or GUI.
- Did not call any external service, model API, or introduce any new
  runtime dependency.
- Did not write into `reports/` or `logs/` — output goes to a new,
  separate `ai_assessments/` directory, invisible to the GUI's Reports/
  History pages until that future phase.
- Did not touch `engines/functional_outcome/` — it is a consumer of that
  package's already-public `confidence.DEFECT_CONFIRMED` constant and the
  report section it already produces, nothing more.

## 7. Live validation

`tools/ai_assisted_validate.py` run against the real, most recent
production report (`reports/report_20260721_000341.json` — the MSIL Jimny
run shown earlier this session) completed with exit code 0, all four
detectors ran with zero failures, and produced zero findings — correctly
silent, since that report predates the `webgl_runtime` evidence source and
has too few variants/no recorded regressions to trigger the other three
detectors. This confirms the extraction layer survives real, complex
production data without error and does not manufacture false findings
where there is genuinely nothing to flag. Each detector's positive-firing
path is exercised directly by the 27 unit tests in `tests/unit/
test_ai_assisted_validation.py`, built against synthetic report dicts
matching this same real schema.
