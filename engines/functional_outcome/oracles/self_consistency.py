"""
engines/functional_outcome/oracles/self_consistency.py — Self-Consistency
Oracle: for a capability with >=2 discovered options, distinct selected
values must produce distinguishable captured states. Catches "selecting
a different option renders the same result" — e.g. two colors that leave
the vehicle visually and structurally identical.

Scope/contract (per design review): this module trusts the caller to
supply TEMPORALLY-ADJACENT captures — e.g. every capture taken within
one plugin's own per-capability selection loop, seconds apart, the same
order of magnitude VerificationEngine itself calibrates idle noise for.
It has no timing policy of its own and no visibility into wall-clock
gaps between captures it wasn't given; feeding it captures taken minutes
apart across unrelated modules risks unrelated page churn (a lazy-loaded
banner, an ad refresh) reading as a false collision or false distinction.

Per-channel weights reuse discovery/verification.py's CHANNEL_WEIGHTS —
the same already-calibrated domain knowledge about which channels are
reliable (api_state) vs noisy-alone (canvas, dom_shape) applies equally
to "are these two states the same" as it does to "did this state
change". The DEFECT_CONFIRMED threshold is this oracle's own (via
confidence.score()'s independently-tunable default) — "did it change"
and "is this a defect" are different questions on a different scale, so
verification.py's CONFIRM_WEIGHT is deliberately not reused here.

A capability where EVERY option collides with EVERY other option is
weaker evidence than one where most options are distinguishable but one
specific pair collides — the former more likely means "this capability
has no observable effect at all" (e.g. an administrative/financial
option with no visual footprint), not a defect. This module reports each
pair's own verdict rather than blending the whole capability into one
score, so that distinction survives into the report instead of being
averaged away.

Channel-relevance remediation (root-cause analysis, 2026-07-19): a global
live validation of functional_outcome.reconciliation_enabled found that
EVERY FOVE-wired capability reconciled to WARNING, even ones behaving
perfectly. Root cause, confirmed by direct experiment: this oracle treats
every one of discovery.verification's 8 channels as something that
SHOULD differ whenever two distinctly-labeled captures represent
genuinely different values — but confidence.score()'s FUNCTIONALLY_
CONSISTENT verdict requires zero defect-supporting weight, so a single
channel that's structurally irrelevant to a given capability (most
reliably: `url`, which never changes for any in-page SPA action —
colors/environment/doors/etc. never navigate) is enough to block a clean
PASS on every single comparison, on every site, every time — not
occasional noise, a deterministic false signal.

Two narrow, complementary fixes, both additive and both able to fall
back to today's exact behavior:
  * `url` never contributes defect-supporting evidence for its ABSENCE of
    change (_NEVER_PENALIZE_ABSENCE) — a structural fact about what the
    channel represents (navigation), not a guess about any one site. It
    still contributes normal corroborating evidence when it DOES change
    (a hash-routed site loses nothing there).
  * For a capability with enough data to judge (>=2 usable pairs —
    exactly what a multi-option capability like colors/environment/
    interior/views/variants has, and a binary toggle's single open/close
    pair does NOT), _relevant_channels() derives, purely from that
    capability's OWN observed captures, which channels ever actually
    vary for ANY pair. A channel that never varies for ANY pair is
    excluded from evidence when identical (the same treatment as url,
    but derived from data instead of hardcoded) — EXCEPT when nothing
    varies on ANY channel for ANY pair at all, which reads as a
    genuinely inert/broken capability (today's DEFECT_CONFIRMED-worthy
    case) and must keep producing that signal, not vanish into "every
    channel is irrelevant". Deliberately NOT extended to any other
    channel by hardcoded name (no speculative canvas/dom_shape/aria
    carve-outs) — only url has an experimentally-confirmed, always-true
    structural justification; every other channel's relevance is
    decided per-capability, per-site, per-run from real data.
"""
from __future__ import annotations

from itertools import combinations
from typing import Any, Dict, FrozenSet, List, Optional, Sequence

from discovery.verification import CHANNEL_WEIGHTS

from engines.functional_outcome.confidence import ConfidenceResult, Evidence, score
from engines.functional_outcome.state_capture import CapturedState, compare_all_channels

# `url` reflects navigation — categorically different from the other
# channels, which reflect in-page state. An in-page SPA action (select a
# color, open a door, change environment) structurally never navigates,
# so url staying identical is never itself evidence of a defect; url
# actually changing remains valid corroborating evidence either way.
_NEVER_PENALIZE_ABSENCE: FrozenSet[str] = frozenset({"url"})


def _relevant_channels(
    captures: Sequence[CapturedState], weights: Dict[str, float] = CHANNEL_WEIGHTS,
) -> Optional[FrozenSet[str]]:
    """Which channels have been observed to actually vary for THIS
    capability, on THIS site, THIS run — derived purely from the
    capability's own capture set, never a hardcoded assumption about any
    specific channel. A channel absent from the returned set never
    differed for any pair; check_pair() treats its absence of change as
    uninformative rather than defect-suggesting, the same treatment url
    always gets, just earned from evidence instead of given
    unconditionally.

    Returns None (apply no restriction beyond check_pair's own
    unconditional url handling) in two cases: fewer than 2 usable,
    distinctly-labeled pairs exist (a toggle's single open/close capture
    — not enough data to tell "irrelevant channel" apart from "only one
    data point"), or NOTHING ever varies on ANY channel for ANY pair —
    which looks like a genuinely inert/broken capability, exactly what
    DEFECT_CONFIRMED exists to catch, and must not be reclassified as
    "every channel is irrelevant" merely because none of them moved.
    Never raises."""
    try:
        usable = [c for c in (captures or []) if not c.capture_failed]
        pairs = [(a, b) for a, b in combinations(usable, 2) if a.label != b.label]
        if len(pairs) < 2:
            return None
        relevant: set = set()
        for a, b in pairs:
            diffs = compare_all_channels(a, b)
            relevant |= {ch for ch, d in diffs.items() if d is True and weights.get(ch, 0.0) > 0}
        if not relevant:
            return None
        return frozenset(relevant)
    except Exception:
        return None


def check_pair(
    a: CapturedState, b: CapturedState,
    weights: Dict[str, float] = CHANNEL_WEIGHTS,
    relevant_channels: Optional[FrozenSet[str]] = None,
) -> List[Evidence]:
    """One pair of distinctly-labeled captures -> independent evidence,
    one item per available, weighted channel. Never raises.

    `relevant_channels`, when supplied (check_capability() derives it via
    _relevant_channels() when enough pairs exist), excludes a channel's
    "identical" reading from evidence when that channel is known to never
    vary for this capability at all. None (the default — and what any
    caller with too few pairs to derive it, e.g. a toggle's single pair,
    passes) applies no such restriction; `url` is excluded from
    defect-supporting evidence unconditionally either way (see
    _NEVER_PENALIZE_ABSENCE)."""
    try:
        if a.label == b.label:
            return []  # not a distinct-value pair — nothing to assert
        if a.capture_failed or b.capture_failed:
            return []  # can't judge from a failed capture — NOT_EVALUABLE via absence

        diffs = compare_all_channels(a, b)
        evidence: List[Evidence] = []
        for channel, differs in diffs.items():
            if differs is None:
                continue  # unavailable on one/both sides — contributes nothing
            weight = weights.get(channel, 0.0)
            if weight <= 0:
                continue
            if not differs:
                if channel in _NEVER_PENALIZE_ABSENCE:
                    continue
                if relevant_channels is not None and channel not in relevant_channels:
                    continue
            if differs:
                evidence.append(Evidence(
                    source=f"self_consistency:{channel}", weight=weight, supports_defect=False,
                    detail=f"{a.label!r} vs {b.label!r}: {channel} differs (expected)",
                ))
            else:
                evidence.append(Evidence(
                    source=f"self_consistency:{channel}", weight=weight, supports_defect=True,
                    detail=(f"{a.label!r} vs {b.label!r}: {channel} identical "
                            "(unexpected for two distinct selections)"),
                ))
        return evidence
    except Exception:
        return []


def check_capability(
    captures: Sequence[CapturedState], weights: Dict[str, float] = CHANNEL_WEIGHTS,
) -> List[Dict[str, Any]]:
    """Every distinctly-labeled pair among `captures`, each scored
    independently. Returns one row per pair — never raises; a capability
    with fewer than 2 usable (non-failed, distinctly-labeled) captures
    simply produces no rows (NOT_EVALUABLE by absence, not fabricated).

    Channel relevance (see _relevant_channels()) is computed ONCE across
    the whole capability's captures and reused for every pair — a
    channel's relevance is a property of the capability/site/run, not of
    any one pair."""
    try:
        usable = [c for c in (captures or []) if not c.capture_failed]
        relevant_channels = _relevant_channels(captures, weights)
        rows: List[Dict[str, Any]] = []
        for a, b in combinations(usable, 2):
            if a.label == b.label:
                continue
            evidence = check_pair(a, b, weights=weights, relevant_channels=relevant_channels)
            if not evidence:
                continue
            result: ConfidenceResult = score(evidence)
            rows.append({
                "label_a": a.label,
                "label_b": b.label,
                "confidence_result": result.to_dict(),
            })
        return rows
    except Exception:
        return []
