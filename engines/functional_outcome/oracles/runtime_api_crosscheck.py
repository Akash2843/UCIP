"""
engines/functional_outcome/oracles/runtime_api_crosscheck.py — generalizes
the RUNTIME_API_MISMATCH pattern universally.

Today that pattern is hardcoded to DOORS/LIGHTS/SUNROOF inside the
frozen validators/one3d_api_validator.py: toggle a method, read a paired
isXOpen()-style getter, fail if they disagree. docs/FLIGHT_RECORDER_
DESIGN.md records that a dedicated Flight Recorder trigger was built
around exactly this check, AND that ORVM/WHEEL's equivalent getters had
to be manually excluded — "already documented as unreliable" — after
naive single-getter trust broke in production. This module generalizes
the check to any discovered runtime-API method pair, while building in
the lesson that exclusion list was manually encoding: a getter is never
trusted alone.

Pairing heuristic mirrors — does not import — discovery/runtime_api/
test_generator.py's toggle/getter convention ("toggle<Noun>" pairs with
an "is<Noun>...", "has<Noun>..." or "get<Noun>..." getter). That
convention lives in a private, underscore-prefixed helper there
(_partner_getter); depending on another module's implementation detail
across a package boundary is more fragile than reproducing this small,
already-published, five-line regex convention independently. Nothing in
discovery/runtime_api/ is imported, read, or modified by this file.

False-positive discipline: an untested getter NEVER stands alone to
confirm a defect. It only contributes weight when there is independent
corroboration that the action had SOME observable effect elsewhere
(another channel moved) — exactly generalizing the real lesson above:
a getter that silently never updates AND nothing else on the page moved
either is much more likely a getter neither this engine nor the site
itself keeps in sync (an ORVM/WHEEL-shaped getter), not proof the action
failed. Without that corroboration this oracle reports nothing at all
for that getter, rather than guessing.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from discovery.verification import CHANNEL_WEIGHTS

from engines.functional_outcome.confidence import Evidence
from engines.functional_outcome.state_capture import CapturedState, get_api_value

_TOGGLE_RE = re.compile(r"^toggle(.+)$", re.I)
_GETTER_FOR_NOUN_RE = r"^(is|has|get).*{noun}"

# The corroborating-evidence weight when the getter disagrees with an
# observed effect elsewhere. Deliberately not CHANNEL_WEIGHTS["api_state"]
# (1.0) — a MISMATCH is a weaker, more surprising signal than an ordinary
# agreement would be a strong one; asserting it confidently requires more
# than one occurrence, which is exactly what corroboration below enforces.
_MISMATCH_WEIGHT = 0.7
_AGREEMENT_WEIGHT = CHANNEL_WEIGHTS.get("api_state", 1.0)


def find_toggle_getter_pairs(methods: Iterable[str]) -> List[Tuple[str, str]]:
    """(toggle_method, partner_getter) pairs found purely from the
    inventory's own method names — never a fixed vendor method list.
    A toggle with no matching getter is simply not returned; that's an
    ordinary, expected outcome (this oracle has nothing to say about
    that toggle), not an error."""
    try:
        method_set: Set[str] = set(methods or [])
        pairs: List[Tuple[str, str]] = []
        for method in sorted(method_set):
            tg = _TOGGLE_RE.match(method)
            if not tg:
                continue
            noun = re.escape(tg.group(1).rstrip("s"))
            partner_re = re.compile(_GETTER_FOR_NOUN_RE.format(noun=noun), re.I)
            partner = next(
                (m for m in sorted(method_set)
                 if partner_re.match(m) and not _TOGGLE_RE.match(m)),
                None,
            )
            if partner:
                pairs.append((method, partner))
        return pairs
    except Exception:
        return []


def _measure_noisy_channels(driver: Any, logger: Any = None) -> Set[str]:
    """Local, short-lived, throwaway calibration for THIS corroboration
    gate's own use only. Reproduced live (2026-08): a permanently-stuck
    ORVM/WHEEL-shaped getter's verdict flipped between "no finding" and a
    confirmed mismatch purely because SOME unrelated equality channel
    (canvas/dom_shape/text/aria/url) happened to move between the before/
    after captures for a reason that had nothing to do with the toggle
    under test at all (idle camera animation, a lazy-loaded string, ...).
    _other_channels_changed() below is the ONLY thing gating that verdict,
    so calibrating it the same way discovery/verification.py's
    VerificationEngine already calibrates its OWN idle noise — measure
    which equality channels move with zero interaction, exclude them —
    closes the gap.

    Deliberately NOT a change to engines/functional_outcome/
    state_capture.py's shared compare_channel()/compare_all_channels(): a
    channel excluded here would, if applied there, also blind
    self_consistency's corroboration (every FOVE-wired plugin feeds it,
    not just toggles) — that oracle intentionally wants every channel
    raw and uncalibrated (see the module docstring above). This function
    builds its OWN engine, on its own, and never touches — or even shares
    an instance with — the StateCapture already in flight for this same
    probe (plugins/validators/toggles.py's `capture`/`before`/`after_open`
    are never passed in here). It reads the resulting noisy-channel set
    directly off the engine instance it just built: VerificationEngine
    exposes no public accessor for it, and this fix is deliberately
    scoped to this file plus minimal wiring in toggles.py, not a change
    to discovery/verification.py itself — read-only, nothing here
    mutates it.

    Best-effort: any failure (no driver, calibration itself raising)
    degrades to "nothing known noisy" — today's exact, pre-fix behavior —
    never raises, never blocks the corroboration check that follows."""
    if driver is None:
        return set()
    try:
        from discovery.verification import VerificationEngine
        engine = VerificationEngine(driver, logger=logger)
        engine.calibrate()
        return set(getattr(engine, "_noisy", None) or ())
    except Exception:
        return set()


def _other_channels_changed(
    before: CapturedState, after: CapturedState,
    noisy_channels: Optional[Iterable[str]] = None,
) -> bool:
    """Did anything besides api_state — and besides any channel
    `noisy_channels` names as measured-idle-noisy (see
    _measure_noisy_channels() above) — move between these two captures?
    Cheap corroboration check reusing the same comparison state_capture.py
    already provides — no new capture logic here. `noisy_channels` is
    optional and additive: omitting it (every call site before this
    parameter existed) is byte-for-byte identical to today's behavior."""
    from engines.functional_outcome.state_capture import compare_all_channels
    diffs = compare_all_channels(before, after)
    excluded = {"api_state"} | set(noisy_channels or ())
    return any(v is True for ch, v in diffs.items() if ch not in excluded)


def check_pair(
    getter: str,
    before: CapturedState,
    after: CapturedState,
    other_channels_changed: Optional[bool] = None,
    noisy_channels: Optional[Iterable[str]] = None,
) -> List[Evidence]:
    """One action's paired getter, before vs after. Never raises.

    `other_channels_changed`, when not supplied, is derived from
    `before`/`after` directly (any non-api_state, non-noisy channel that
    differs). Passing it explicitly lets a caller reuse a comparison it
    already computed (e.g. from a self_consistency check on the same
    capture pair) instead of recomputing it here — `noisy_channels` is
    then ignored, exactly as before this parameter existed.

    `noisy_channels`, when supplied and `other_channels_changed` is not,
    excludes those channels from the derived comparison (see
    _measure_noisy_channels()/_other_channels_changed() above). Omitting
    it is byte-for-byte identical to today's behavior.
    """
    try:
        if before.capture_failed or after.capture_failed:
            return []
        before_val = get_api_value(before, getter)
        after_val = get_api_value(after, getter)
        if before_val is None or after_val is None:
            return []  # getter unavailable this capture — nothing to assert

        flipped = before_val != after_val
        if flipped:
            return [Evidence(
                source=f"runtime_api_crosscheck:{getter}", weight=_AGREEMENT_WEIGHT,
                supports_defect=False,
                detail=f"{getter}: {before_val!r} -> {after_val!r} (agrees with the action)",
            )]

        changed_elsewhere = (
            other_channels_changed if other_channels_changed is not None
            else _other_channels_changed(before, after, noisy_channels=noisy_channels)
        )
        if not changed_elsewhere:
            # No corroboration this action did anything observable at all —
            # this is the ORVM/WHEEL trap: blaming an unreliable getter for
            # what might just be a no-op action. Report nothing, not a guess.
            return []

        return [Evidence(
            source=f"runtime_api_crosscheck:{getter}", weight=_MISMATCH_WEIGHT,
            supports_defect=True,
            detail=(f"{getter} unchanged ({before_val!r}) despite an observable "
                    "effect elsewhere — possible runtime-API/UI desync"),
        )]
    except Exception:
        return []


def check_all_pairs(
    methods: Iterable[str],
    before: CapturedState,
    after: CapturedState,
    traced_action_methods: Optional[Set[str]] = None,
    driver: Any = None,
    logger: Any = None,
) -> List[Dict[str, Any]]:
    """Every discovered toggle/getter pair, checked against one
    before/after capture pair (the action already ran between them).

    `traced_action_methods`, when given, restricts which PAIRS get
    CHECKED to those whose action method (the toggle) is in that set —
    `methods` itself still supplies the full inventory to
    find_toggle_getter_pairs() so pairing (which needs to find the
    getter too) is unaffected. None (default) checks every pair found,
    identical to this function's behavior before this parameter existed.

    `driver`/`logger`, when given, let the corroboration gate below run
    its own short-lived, local calibration first (_measure_noisy_
    channels()) to exclude any equality channel that fluctuates with NO
    interaction at all from counting as corroborating evidence for every
    pair checked in this call. Omitting `driver` (every call site before
    this parameter existed) skips calibration entirely — identical to
    this function's behavior before this parameter existed.

    Why this matters: `_other_channels_changed` is computed ONCE for the
    whole capture pair, not per-toggle. Without this restriction, an
    action that legitimately moves some generic channel (text/dom_shape/
    mutations) gets that movement misattributed to EVERY OTHER toggle on
    the site whose getter — correctly — never moved, because that toggle
    was never touched. A real-world probe traced only two calls
    (viewFeatureHotspot, hideAllButtons) yet flagged four unrelated
    toggles (including doors/lights/rotation, never called) as confirmed
    defects purely because the actual action's own DOM/text changes
    satisfied every OTHER toggle's "something moved elsewhere" corroboration
    check. Scoping to what the tracer actually saw called closes that gap.
    Never raises."""
    try:
        from engines.functional_outcome.confidence import score as _score
        rows: List[Dict[str, Any]] = []
        noisy = _measure_noisy_channels(driver, logger) if driver is not None else set()
        changed_elsewhere = _other_channels_changed(before, after, noisy_channels=noisy)
        for action_method, getter in find_toggle_getter_pairs(methods):
            if traced_action_methods is not None and action_method not in traced_action_methods:
                continue
            evidence = check_pair(getter, before, after, other_channels_changed=changed_elsewhere)
            if not evidence:
                continue
            rows.append({
                "action_method": action_method,
                "getter": getter,
                "confidence_result": _score(evidence).to_dict(),
            })
        return rows
    except Exception:
        return []
