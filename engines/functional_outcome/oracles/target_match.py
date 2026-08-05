"""
engines/functional_outcome/oracles/target_match.py — Target-Match Oracle:
for the scalar_equals and composite_multi_field shapes, does a captured
state's value for one or more channels equal the expected target?

This is the one oracle that needs only a SINGLE captured state (the
"after" state), not a before/after pair (runtime_api_crosscheck) or a set
of many captures (self_consistency) or two labeled scene snapshots
(accessory_conflict_crosscheck). The claim here is "does it now equal X",
a different question from "did something change" (discovery/verification.
py's own question, answered independently of this oracle) or "are these
states distinguishable from each other" (self_consistency's question).

No new comparison logic is invented here: matches_target() is the SAME
function discovery/verification.py's own assess() already uses to compute
ChannelEvidence.matched_target for a live verify(..., target_values=...)
call — this oracle is what lets a caller who captured state separately
(StateCapture.capture(), not a live verify() call) ask the identical
question against an already-taken snapshot. Reused directly, not
duplicated, because engines/functional_outcome/state_capture.py already
legitimately imports from discovery/verification.py.

composite_multi_field reuses the exact same per-field check against one
dict-shaped channel (today, only api_state has this shape — multiple
runtime-API getters read in one round-trip): a variant whose price
matches but whose trim doesn't stays visible as two separate findings
instead of collapsing into one blended verdict that would hide it.
"""
from __future__ import annotations

from typing import Any, Dict, List

from discovery.verification import CHANNEL_WEIGHTS, matches_target

from engines.functional_outcome.confidence import Evidence
from engines.functional_outcome.state_capture import CapturedState, get_channel_value


def check_channel(state: CapturedState, channel: str, target: Any) -> List[Evidence]:
    """scalar_equals: one channel, one target -> independent Evidence, or
    [] if the channel is unavailable on this capture or carries no
    positive weight (never guessed, never fabricated). Never raises."""
    try:
        if state.capture_failed:
            return []
        weight = CHANNEL_WEIGHTS.get(channel, 0.0)
        if weight <= 0:
            return []
        value = get_channel_value(state, channel)
        if value is None:
            return []
        matched = matches_target(value, target)
        return [Evidence(
            source=f"target_match:{channel}", weight=weight, supports_defect=not matched,
            detail=(f"{channel}: matches expected target {target!r}" if matched
                    else f"{channel}: {value!r} does not match expected target {target!r}"),
        )]
    except Exception:
        return []


def check_fields(state: CapturedState, channel: str, targets: Dict[str, Any]) -> List[Evidence]:
    """composite_multi_field: for a channel whose captured value is
    itself a dict (today, only api_state), one independent Evidence per
    {field: target} pair. A field absent from the captured dict is
    skipped, not guessed as a mismatch — it may simply not have been
    inventoried on this site. Never raises; a capability with no usable
    fields at all simply produces no rows."""
    try:
        if state.capture_failed:
            return []
        weight = CHANNEL_WEIGHTS.get(channel, 0.0)
        if weight <= 0:
            return []
        value = get_channel_value(state, channel)
        if not isinstance(value, dict):
            return []
        evidence: List[Evidence] = []
        for field, target in (targets or {}).items():
            actual = value.get(field)
            if actual is None:
                continue
            matched = matches_target(actual, target)
            evidence.append(Evidence(
                source=f"target_match:{channel}.{field}", weight=weight,
                supports_defect=not matched,
                detail=(f"{channel}.{field}: matches expected target {target!r}" if matched
                        else f"{channel}.{field}: {actual!r} does not match "
                             f"expected target {target!r}"),
            ))
        return evidence
    except Exception:
        return []
