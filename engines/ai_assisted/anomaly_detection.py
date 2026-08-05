"""
engines/ai_assisted/anomaly_detection.py — the reasoning itself.

Every detector below is a pure function: RunEvidence in, List[Finding]
out, never touches a driver, never re-executes a check, never overrides
an existing status. Each is independently fault-isolated by
assessor.AIAssessor — one detector raising never blocks the others.

Generic and engine-agnostic by construction: every detector reasons over
module `kind` strings and `status`/`checks` values the Universal Engine's
own discovery/classification and plugins already produced — no vehicle
name, manufacturer name, or fixed capability list appears anywhere here.
The two kind strings referenced by name ("dom_baseline", "webgl_runtime",
"runtime_api") are the Universal Engine's own generic evidence-source
identifiers (the same ones component_classifier.py and plugins/validators/
already use), not an assumption about any specific site's content.

Each detector's docstring explains, in plain terms, what it is actually
claiming and what it deliberately does NOT claim — the same "never a
fabricated verdict, always an honest reason" discipline as every FOVE
oracle before it.
"""
from __future__ import annotations

from collections import Counter
from typing import List

from engines.ai_assisted.evidence import RunEvidence
from engines.ai_assisted.findings import Finding
from engines.functional_outcome.confidence import DEFECT_CONFIRMED

# A cross-variant outlier is only meaningful with a real sample to compare
# against — two data points can't distinguish "outlier" from "50/50 split
# with no majority". Mirrors engines/functional_outcome/oracles/
# self_consistency.py's own `_relevant_channels()` gating on pair count.
_MIN_VARIANTS_FOR_OUTLIER_CHECK = 3

# Kind strings this package treats as the named "Runtime API"/"WebGL
# Runtime" evidence sources for the silent-evidence-gap check. Not an
# exhaustive vocabulary of every possible module kind — only the ones this
# phase was explicitly asked to reason about (DOM Validation, Runtime API,
# WebGL Runtime, FOVE). "dom_baseline" is deliberately excluded here: it is
# an always-on, always-attempted baseline, never legitimately silent the
# way an optional evidence source can be.
_OPTIONAL_EVIDENCE_KINDS = ("runtime_api", "webgl_runtime")


def detect_confirmed_regressions(run: RunEvidence) -> List[Finding]:
    """Surfaces functional_outcome.regression_intelligence findings whose
    verdict is already DEFECT_CONFIRMED. This detector does not re-judge
    anything — confidence.score() already did that work; this is
    synthesis and prioritization: pulling an already-strong, already-
    computed FOVE signal into the top-level assessment where a reviewer
    scanning findings by severity will actually see it, rather than only
    inside a nested regressions[] array many report readers never open."""
    out: List[Finding] = []
    for r in run.regression_findings:
        if r.verdict != DEFECT_CONFIRMED:
            continue
        out.append(Finding(
            detector="detect_confirmed_regressions",
            severity="critical",
            confidence=r.confidence,
            summary=(f"{r.capability_kind!r} regressed for variant "
                     f"{r.variant!r} (confirmed against its own prior run)"),
            reasoning=(
                f"functional_outcome.regression_intelligence compared this run's "
                f"{r.capability_kind!r} outcome for variant {r.variant!r} against "
                f"its own most recent prior recording and confirmed a regression: "
                f"{r.reasoning or 'no further detail recorded'}."
            ),
            variant=r.variant,
            module_kind=r.capability_kind,
            evidence_refs=["functional_outcome.regression_intelligence"],
        ))
    return out


def detect_dom_webgl_contradiction(run: RunEvidence) -> List[Finding]:
    """The flagship cross-source check this phase exists for: DOM-level
    validation (dom_baseline) reporting PASS tells you the page loaded and
    threw no JS errors — it says nothing about whether the 3D scene is
    actually rendering. webgl_runtime's own checks (context_not_lost,
    webgl_context) are the one evidence source that can see a broken
    rendering context. Neither layer, read alone, would catch a page that
    looks structurally fine while its WebGL canvas is dead — that
    combination is exactly what this detector looks for.

    Two severities: a definitively lost/gone context alongside a clean DOM
    read is `critical` (specific, positive evidence of breakage — the
    same "never FAIL on an inability to discover" checks webgl_runtime's
    own plugin already applies, just re-surfaced across sources). A
    context that's present but drew zero calls on its one sampled frame is
    `notice` only — webgl_runtime's own design already treats a single
    zero-draw-call reading as weak, non-defect-confirming evidence, and
    this detector inherits that same caution rather than escalating it."""
    out: List[Finding] = []
    for v in run.real_variants():
        dom = v.module("dom_baseline")
        webgl = v.module("webgl_runtime")
        if dom is None or webgl is None or dom.status != "PASS":
            continue

        context_lost = webgl.check_status("context_not_lost")
        context_present = webgl.check_status("webgl_context")
        if context_lost == "FAIL" or context_present == "FAIL":
            out.append(Finding(
                detector="detect_dom_webgl_contradiction",
                severity="critical",
                confidence=0.8,
                summary=(f"variant {v.variant!r}: DOM validation passed but the "
                         f"WebGL context is lost or gone"),
                reasoning=(
                    f"dom_baseline reported PASS for variant {v.variant!r} (page "
                    f"loaded, no JS errors), but webgl_runtime's own context check "
                    f"reported FAIL — the page may look structurally fine while its "
                    f"3D scene is not actually rendering."
                ),
                variant=v.variant, module_kind="webgl_runtime",
                evidence_refs=["dom_baseline", "webgl_runtime"],
            ))
            continue  # a lost context is the stronger, subsuming signal

        draw_calls = webgl.check_status("draw_calls_observed")
        if draw_calls == "WARNING":
            out.append(Finding(
                detector="detect_dom_webgl_contradiction",
                severity="notice",
                confidence=0.4,
                summary=(f"variant {v.variant!r}: DOM validation passed but the "
                         f"renderer reported zero draw calls on its sampled frame"),
                reasoning=(
                    f"dom_baseline reported PASS for variant {v.variant!r}, but "
                    f"webgl_runtime's draw_calls_observed check found zero draw "
                    f"calls on the frame it sampled. webgl_runtime's own design "
                    f"already treats a single zero-draw-call reading as weak "
                    f"evidence (a WARNING, not a FAIL) — flagged here at the same "
                    f"low confidence, worth a second look rather than a confirmed "
                    f"defect."
                ),
                variant=v.variant, module_kind="webgl_runtime",
                evidence_refs=["dom_baseline", "webgl_runtime"],
            ))
    return out


def detect_variant_status_outlier(run: RunEvidence) -> List[Finding]:
    """Statistical cross-variant outlier detection: for a capability kind
    discovered on enough variants to form a real majority, one variant
    disagreeing with all (or nearly all) the others is worth a targeted
    look — the same "an isolated collision/distinction is weaker evidence
    of a site-wide issue than everyone agreeing, but stronger evidence of
    a per-variant issue" reasoning engines/functional_outcome/oracles/
    self_consistency.py already applies to per-channel evidence, applied
    here one level up, to whole-module status agreement across variants.

    Deliberately requires >=3 variants carrying the same kind (a 2-variant
    disagreement has no way to tell which one is the outlier) and a real
    majority (>50%) before firing — never invented per-vehicle thresholds,
    just "is there a majority, and does this variant belong to it"."""
    out: List[Finding] = []
    by_kind: dict = {}
    for v in run.real_variants():
        for kind, mod in v.modules.items():
            by_kind.setdefault(kind, []).append((v, mod))

    for kind, pairs in by_kind.items():
        if len(pairs) < _MIN_VARIANTS_FOR_OUTLIER_CHECK:
            continue
        statuses = Counter(mod.status for _, mod in pairs if mod.status)
        if not statuses:
            continue
        majority_status, majority_count = statuses.most_common(1)[0]
        total = sum(statuses.values())
        if majority_count <= total / 2:
            continue  # no real majority — a genuine split, not an outlier pattern
        agreement_ratio = majority_count / total
        for v, mod in pairs:
            if mod.status and mod.status != majority_status:
                out.append(Finding(
                    detector="detect_variant_status_outlier",
                    severity="warning",
                    confidence=round(agreement_ratio, 3),
                    summary=(f"variant {v.variant!r}: {kind!r} status "
                             f"({mod.status}) differs from the majority "
                             f"({majority_status}, {majority_count}/{total} variants)"),
                    reasoning=(
                        f"{majority_count} of {total} variants carrying a {kind!r} "
                        f"result agree on status {majority_status!r}; variant "
                        f"{v.variant!r} alone reports {mod.status!r}. Worth a "
                        f"targeted re-verification of this one variant/capability "
                        f"pair before treating it as confirmed."
                    ),
                    variant=v.variant, module_kind=kind,
                    evidence_refs=[f"variants[].modules.{kind}"],
                ))
    return out


def detect_silent_evidence_gap(run: RunEvidence) -> List[Finding]:
    """Coverage/observability anomaly: an evidence source that WAS
    discovered/attempted (present in at least one variant's modules) but
    produced only SKIP across every single variant it appeared in means
    this run's overall verification leaned entirely on the remaining
    sources for that whole run — worth knowing even though no individual
    SKIP is itself wrong (a plugin declining to run is never a failure).
    Never fires for a kind that's simply absent everywhere — that just
    means the site has no such capability, which is normal, not anomalous."""
    out: List[Finding] = []
    for kind in _OPTIONAL_EVIDENCE_KINDS:
        present = run.variants_with_module(kind)
        if not present:
            continue  # never discovered at all on this site — not a gap
        if all(v.module(kind).status == "SKIP" for v in present):
            out.append(Finding(
                detector="detect_silent_evidence_gap",
                severity="notice",
                confidence=0.5,
                summary=(f"{kind!r} evidence was unavailable across all "
                         f"{len(present)} variant(s) it was attempted on"),
                reasoning=(
                    f"{kind!r} was discovered/attempted on {len(present)} "
                    f"variant(s) this run, and every one resulted in SKIP. "
                    f"Verification for those variants relied on the remaining "
                    f"evidence sources alone for this capability."
                ),
                module_kind=kind,
                evidence_refs=[f"variants[].modules.{kind}"],
            ))
    return out
