"""
engines/functional_outcome/state_capture.py — browser-facing capture
primitive for FOVE's oracles.

Wraps discovery/verification.py's VerificationEngine.snapshot() —
already public, already proven safe to call from an independently
constructed instance: multiple independent VerificationEngine instances
already coexist in production today (discovery/api_variant_picker.py,
discovery/runtime_api/test_generator.py, discovery/variant_discovery.py
each construct their own). Nothing here modifies VerificationEngine,
its calibration, or any of its existing callers — this is one more,
additional consumer of its already-public snapshot() method.

The one thing this module adds that VerificationEngine's own assess()
doesn't: it RETAINS the actual per-channel values across MULTIPLE
captures, not just a before/after pair collapsed into a changed-bit.
VerificationEngine computes real values on every snapshot() call and
discards them the moment assess() produces a verdict; this module keeps
them so an oracle can compare capture N against capture M for the same
capability, arbitrarily many captures later.

Batch boundary (2026-08-02): every real caller (plugins/validators/
colors.py, environment.py, interior.py, variants.py, views.py, toggles.py)
constructs exactly one StateCapture per capability execution, calls
capture() some number of times across it (2 for a before/after pair, N
for a per-option loop), then hands the whole set to an oracle —
self_consistency.check_capability() in particular compares ALL PAIRS
among them, not just adjacent ones. That comparison requires every
capture's api_state dict to agree on which getters were attempted; a
getter excluded partway through the batch would otherwise desync capture
1's shape against captures 2..N (see discovery/verification.py's module
docstring, "Frozen windows"). StateCapture now opens one frozen window at
construction and closes it in close() — the SAME primitive verify() uses
for its own cycle, just spanning this batch instead of one action. A
getter discovered slow mid-batch is still paid for on every remaining
capture() call IN THAT BATCH (bounded by the batch's own size — never
worse than every capture paying it, which is what happened before any of
this exclusion mechanism existed) and is excluded starting the next
capability's own StateCapture, once this one's close() runs.

Startup-stall fix (2026-08): the one exception is capture #1 itself —
see capture()'s own docstring. A getter discovered slow on the very
first capture of a batch is excluded and that same capture re-taken
immediately, exactly like VerificationEngine.calibrate() already does
for verify()'s own window, since nothing else in the batch has committed
to a shape that includes it yet. This is what keeps a before/after pair
(variants.py, environment.py) from paying a pathologically slow getter's
cost twice (once per capture) before the shared registry ever learns
about it.

close() MUST run once this StateCapture is done being used, on every
path (success, early exit, exception) — callers with a single contiguous
capture loop use `with StateCapture(...) as capture:`; callers whose
batch spans a real site action they don't control (environment.py,
variants.py, whose real action sits between two separately-guarded FOVE
hook calls) wrap that span in their own try/finally instead. capture()
raises if called after close() — a programmer-contract violation (a
batch used after its window closed), never a site-driven condition, so
it does not fall under this module's "never raises" promise, which is
about the browser/page, not caller misuse.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from discovery.verification import (
    CHANNEL_WEIGHTS,
    NUMERIC_CHANNELS,
    NUMERIC_NOISE_FLOOR,
    VerificationEngine,
)


@dataclass
class CapturedState:
    """One labeled snapshot. `label` is caller-defined and is what
    oracles compare on — e.g. a selected value name ("Red", "night"),
    or "before"/"after" for a single-action comparison."""

    label: str
    snapshot: Dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
    capture_failed: bool = False
    failure_reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "label": self.label,
            "snapshot": self.snapshot,
            "timestamp": self.timestamp,
            "capture_failed": self.capture_failed,
            "failure_reason": self.failure_reason,
        }


class StateCapture:
    """Captures labeled, value-retaining snapshots for one browser
    session. Construct once per session/variant (mirrors
    VerificationEngine's own "construct once, call verify()/snapshot()
    many times, calibration reused" usage pattern) and call capture()
    once per distinct value/moment worth comparing later.

    Either pass an already-constructed VerificationEngine (`engine=`,
    e.g. one the caller already built and calibrated — sharing it avoids
    a second idle-noise calibration pass) or let this class build its
    own from `driver`/`api_global`/`api_inventory`, exactly the
    constructor signature VerificationEngine itself accepts.

    Opens a frozen window (see the module docstring's "Batch boundary"
    note) on the underlying engine for its whole life — every capture()
    call shares one getter set, however many are taken, until close()
    runs. Usable as a context manager (`with StateCapture(...) as
    capture:`) for a single contiguous capture loop; call close()
    explicitly (from your own try/finally) when the batch spans a real
    site action outside this object's control.
    """

    def __init__(
        self,
        driver=None,
        engine: Optional[VerificationEngine] = None,
        api_global: str = "ONE3D",
        api_inventory: Any = None,
        logger: Any = None,
    ) -> None:
        self._logger = logger
        if engine is not None:
            self._engine = engine
        else:
            self._engine = VerificationEngine(
                driver, api_global=api_global, api_inventory=api_inventory, logger=logger,
            )
        self._engine._begin_frozen_window()
        self._closed = False
        self._captures_taken = 0

    def __enter__(self) -> "StateCapture":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def close(self) -> None:
        """End this batch: merge whatever getters this StateCapture
        discovered slow into the shared, session-wide registry, so the
        NEXT capability's own StateCapture starts already excluding them.
        Idempotent — safe to call more than once (e.g. once from a
        caller's own try/finally and again via __exit__)."""
        if self._closed:
            return
        self._closed = True
        self._engine._end_frozen_window()

    def capture(self, label: str) -> CapturedState:
        """One labeled snapshot. Never raises on a site/browser-driven
        failure — a failed capture is recorded as such
        (capture_failed=True) so callers can filter it out rather than
        crash or silently compare against empty data. Logs the failure
        reason (when a logger was supplied) so a live run is diagnosable
        instead of silently degrading — this was the exact visibility gap
        found the first time this ran against a real, slow site: capture
        failures were swallowed with nothing in the logs to show for it.

        Raises RuntimeError if called after close() — this batch's
        window is gone, so a new capture here could no longer be trusted
        to share a getter set with the ones already taken; that is a
        caller bug, not a site condition, so it is not swallowed the way
        a site-driven failure is."""
        if self._closed:
            raise RuntimeError(
                "StateCapture.capture() called after close() — this batch's "
                "frozen window has already ended"
            )
        try:
            snap = self._engine.snapshot()
            self._captures_taken += 1
            # First-capture retake (startup-stall fix, 2026-08): mirrors
            # VerificationEngine.calibrate()'s own within-window retake
            # (see its docstring) — a getter THIS very first capture just
            # discovered as slow is excluded and the snapshot re-taken
            # immediately, before anything else in this batch has
            # committed to a shape that includes it. Safe only for
            # capture #1: nothing else has been retained yet in this
            # window for a reduction to desync against (captures #2+
            # must keep paying for a getter proven slow mid-batch —
            # shrinking the shape there is exactly what the frozen-window
            # design exists to prevent, see the module docstring). Without
            # this, a pathologically slow getter (root-caused live at
            # ~50s/call) was paid for on BOTH the "before" and "after"
            # capture of every before/after pair (variants.py,
            # environment.py) before the exclusion could ever reach the
            # shared registry — a ~100s stall at the very start of a run,
            # down to the one unavoidable ~50s first measurement.
            if (
                self._captures_taken == 1
                and isinstance(snap, dict)
                and getattr(self._engine, "_newly_slow_this_cycle", None)
            ):
                self._engine._active_getters = [
                    g for g in self._engine._active_getters
                    if g not in self._engine._newly_slow_this_cycle
                ]
                snap = self._engine.snapshot()
            if not isinstance(snap, dict):
                state = CapturedState(label=label, capture_failed=True,
                                      failure_reason="snapshot() returned a non-dict result")
                self._log_failure(state)
                return state
            return CapturedState(label=label, snapshot=snap)
        except Exception as exc:
            state = CapturedState(label=label, capture_failed=True,
                                  failure_reason=f"snapshot() raised: {exc}")
            self._log_failure(state)
            return state

    def _log_failure(self, state: CapturedState) -> None:
        if self._logger is None:
            return
        try:
            self._logger.warning(
                f"StateCapture failed for label={state.label!r}: {state.failure_reason}",
                module="FOVE",
            )
        except Exception:
            pass  # logging itself must never be the thing that raises


# ── Channel comparison helpers (shared by every oracle) ─────────────────────
# Every channel VerificationEngine's own snapshot() can produce, plus the
# internal timestamp key oracles must never compare as if it were evidence.
_ALL_CHANNELS = tuple(CHANNEL_WEIGHTS.keys())
_NON_EVIDENCE_KEYS = {"_t"}


def compare_channel(a: CapturedState, b: CapturedState, channel: str) -> Optional[bool]:
    """True if the channel's captured value differs between a and b,
    False if identical, None if unavailable on either side (never
    guessed — an unavailable channel contributes nothing, exactly
    VerificationEngine's own "unavailable" bucket discipline) OR if
    either state's snapshot is malformed. Never raises on its own —
    guarded directly, not only via compare_all_channels' wrapper, since
    this function is public and called directly by oracles/tests too.

    `resources`/`mutations` are cumulative counters (root-cause analysis,
    2026-07-18, Finding 3), not one-shot values — raw inequality treats
    ANY incidental background activity between two captures as a real
    "changed" signal, exactly the noise VerificationEngine.assess()
    already calibrates a floor against for these same two channels
    (NUMERIC_NOISE_FLOOR). Reusing that constant here closes the gap
    between the two systems' interpretation of the same channel, rather
    than inventing a new one; every other (hash/discrete) channel is
    unaffected and keeps the exact same equality check as before."""
    try:
        if a.capture_failed or b.capture_failed:
            return None
        va = (a.snapshot or {}).get(channel)
        vb = (b.snapshot or {}).get(channel)
        if va is None or vb is None:
            return None
        if channel in NUMERIC_CHANNELS:
            try:
                return abs(float(vb) - float(va)) > NUMERIC_NOISE_FLOOR
            except (TypeError, ValueError):
                return va != vb
        return va != vb
    except Exception:
        return None


def compare_all_channels(a: CapturedState, b: CapturedState) -> Dict[str, Optional[bool]]:
    """{channel: True/False/None} for every channel VerificationEngine
    can produce. Never raises."""
    try:
        return {ch: compare_channel(a, b, ch) for ch in _ALL_CHANNELS}
    except Exception:
        return {ch: None for ch in _ALL_CHANNELS}


def available_channel_count(a: CapturedState, b: CapturedState) -> int:
    """How many of VerificationEngine's channels actually had a
    comparable (non-None on both sides) value between a and b — the
    diagnostic a caller needs to distinguish "captures technically
    succeeded but came back mostly empty" (a slow/loaded page degrading
    individual channels without ever raising) from "captures succeeded
    and simply found nothing interesting". Never raises."""
    try:
        diffs = compare_all_channels(a, b)
        return sum(1 for v in diffs.values() if v is not None)
    except Exception:
        return 0


def get_api_value(state: CapturedState, getter: str) -> Any:
    """Extract one specific runtime-API getter's captured value from a
    state's api_state channel (itself a {getter_name: value} dict —
    VerificationEngine's _API_SNAPSHOT_JS already captures every
    configured getter in one round-trip). Returns None when unavailable,
    never raises."""
    try:
        api_state = state.snapshot.get("api_state")
        if not isinstance(api_state, dict):
            return None
        return api_state.get(getter)
    except Exception:
        return None


def get_channel_value(state: CapturedState, channel: str) -> Any:
    """The captured value for ANY channel — get_api_value's more general
    sibling. Used by oracles/target_match.py's scalar_equals/
    composite_multi_field checks, which may need to compare a channel
    other than api_state (e.g. "url") against a target. Returns None
    when unavailable, never raises."""
    try:
        return (state.snapshot or {}).get(channel)
    except Exception:
        return None


def get_list_value(state: CapturedState, getter: str) -> Optional[list]:
    """Step 4 (Functional Outcome roadmap): the collection_membership
    shape's evidence primitive — get_api_value's sibling for LIST-valued
    getters (e.g. a getAddedAccList()-shaped API: "what's currently in
    this collection"). Generalizes what
    engines/functional_outcome/oracles/accessory_conflict_crosscheck.py's
    functions already do generically (they take plain List[str] in/out) —
    this is the missing piece that lets ANY inventoried, list-returning
    getter feed them, not just accessories' specific getter name, which
    was the only caller before this existed.

    VerificationEngine's _API_SNAPSHOT_JS JSON.stringifies every getter's
    return value (capped at 500 chars) before it ever reaches Python, so a
    list-valued getter arrives here as a JSON string, not a Python list —
    this function is the one place that parses it back. Returns None when
    the getter is unavailable, the value isn't valid JSON (including a
    value truncated by that 500-char cap — corrupting the JSON is exactly
    what a cap can do to a long collection), or the parsed JSON isn't a
    list — never guessed, never raises.
    """
    try:
        raw = get_api_value(state, getter)
        if raw is None:
            return None
        if isinstance(raw, list):
            return [str(x) for x in raw]
        if isinstance(raw, str):
            import json
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [str(x) for x in parsed]
        return None
    except Exception:
        return None
