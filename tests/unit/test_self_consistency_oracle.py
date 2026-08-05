"""Unit tests — engines/functional_outcome/oracles/self_consistency.py.
Pure data-function tests: no driver, no VerificationEngine — CapturedState
objects are constructed directly, exactly as a real caller's
state_capture.StateCapture.capture() output would look."""
from __future__ import annotations

from engines.functional_outcome.confidence import DEFECT_CONFIRMED, FUNCTIONALLY_CONSISTENT, NOT_EVALUABLE, score
from engines.functional_outcome.oracles.self_consistency import (
    _relevant_channels,
    check_capability,
    check_pair,
)
from engines.functional_outcome.state_capture import CapturedState


def _state(label, **snapshot):
    return CapturedState(label=label, snapshot=snapshot)


# ── check_pair ────────────────────────────────────────────────────────────
def test_distinguishable_selections_produce_consistent_evidence():
    a = _state("Red", text=1, canvas="sig-red", dom_shape="100#5")
    b = _state("Blue", text=2, canvas="sig-blue", dom_shape="100#6")
    evidence = check_pair(a, b)
    assert evidence
    assert all(not e.supports_defect for e in evidence)


def test_colliding_selections_produce_defect_evidence():
    a = _state("Red", text=1, canvas="same-sig", dom_shape="100#5")
    b = _state("Blue", text=1, canvas="same-sig", dom_shape="100#5")
    evidence = check_pair(a, b)
    assert evidence
    assert all(e.supports_defect for e in evidence)


def test_partial_collision_mixed_evidence():
    a = _state("Red", text=1, canvas="same-sig")
    b = _state("Blue", text=2, canvas="same-sig")
    evidence = check_pair(a, b)
    by_channel = {e.source: e.supports_defect for e in evidence}
    assert by_channel["self_consistency:text"] is False       # differs -> consistent
    assert by_channel["self_consistency:canvas"] is True       # identical -> defect signal


def test_same_label_pair_returns_nothing():
    a = _state("Red", text=1)
    b = _state("Red", text=1)
    assert check_pair(a, b) == []


def test_failed_capture_returns_nothing():
    a = _state("Red", text=1)
    b = CapturedState(label="Blue", snapshot={"text": 1}, capture_failed=True)
    assert check_pair(a, b) == []


def test_unavailable_channels_are_skipped_not_guessed():
    a = _state("Red", text=None, canvas="sig")
    b = _state("Blue", text=None, canvas="sig")
    evidence = check_pair(a, b)
    assert all(e.source != "self_consistency:text" for e in evidence)


def test_check_pair_never_raises_on_malformed_snapshot():
    a = CapturedState(label="Red", snapshot=None)  # type: ignore[arg-type]
    b = _state("Blue", text=1)
    assert check_pair(a, b) == []


# ── check_capability ─────────────────────────────────────────────────────────
def test_check_capability_scores_each_pair_independently():
    # resources/mutations are cumulative counters (Finding 3 root-cause
    # analysis, 2026-07-18): compare_channel() now requires a delta past
    # NUMERIC_NOISE_FLOOR (5) before counting them as genuinely changed,
    # so "Blue" needs a real jump here, not +1, to stay distinguishable.
    red = _state("Red", text=1, canvas="a", dom_shape="1", aria=1, resources=1, mutations=1, url="u")
    blue = _state("Blue", text=2, canvas="b", dom_shape="2", aria=2, resources=20, mutations=20, url="u2")
    green_collides_with_red = _state(
        "Green", text=1, canvas="a", dom_shape="1", aria=1, resources=1, mutations=1, url="u",
    )
    rows = check_capability([red, blue, green_collides_with_red])
    assert len(rows) == 3  # 3 choose 2 pairs

    verdicts = {(r["label_a"], r["label_b"]): r["confidence_result"]["verdict"] for r in rows}
    assert verdicts[("Red", "Green")] == DEFECT_CONFIRMED
    assert verdicts[("Red", "Blue")] == FUNCTIONALLY_CONSISTENT
    assert verdicts[("Blue", "Green")] == FUNCTIONALLY_CONSISTENT


def test_check_capability_ignores_failed_captures():
    good = _state("Red", text=1)
    failed = CapturedState(label="Blue", snapshot={}, capture_failed=True)
    assert check_capability([good, failed]) == []


def test_check_capability_fewer_than_two_captures_produces_nothing():
    assert check_capability([_state("Red", text=1)]) == []
    assert check_capability([]) == []


def test_check_capability_never_raises_on_garbage_input():
    assert check_capability(None) == []  # type: ignore[arg-type]
    assert check_capability(["not", "captured", "states"]) == []  # type: ignore[list-item]


# ── Finding 3 end-to-end regression lock (2026-07-18) ───────────────────────
# The real-world validation run's actual evidence shape reproduced directly:
# a genuinely narrow-scope action (only `text` changes) with several
# legitimately-quiet channels (aria/dom_shape/url — no reason to move for a
# content-only update) plus resources/mutations sitting just under
# NUMERIC_NOISE_FLOOR (delta=3, matching the real run's own log). Before
# Fixes 1+3, this reconciled to a false DEFECT_CONFIRMED; this test locks
# the corrected outcome so the exact confirmed scenario can never silently
# regress back.
def test_finding_3_real_scenario_no_longer_false_confirms():
    before = _state(
        "before_variant_select",
        text=100, aria=555, dom_shape="12#999", url="http://x",
        resources=20, mutations=40,
    )
    after = _state(
        "after_variant_select",
        text=200, aria=555, dom_shape="12#999", url="http://x",
        resources=23, mutations=43,   # delta=3, below the noise floor (5)
    )
    evidence = check_pair(before, after)
    result = score(evidence)
    assert result.verdict == NOT_EVALUABLE
    assert result.verdict != DEFECT_CONFIRMED


# ── Channel-relevance remediation (2026-07-19 root-cause fix) ───────────────
# Global reconciliation validation found EVERY FOVE-wired capability
# reconciling to WARNING — confirmed by direct experiment to be caused by
# self_consistency treating every channel as something that SHOULD differ
# between distinct values, when several (most reliably `url`, which never
# navigates for an in-page SPA action) structurally never do. Design C
# (hybrid): url is unconditionally never penalized for staying unchanged;
# every other channel's relevance is derived per-capability from its own
# observed captures, with a guard so a genuinely inert/broken capability
# still confirms as a defect rather than vanishing into "nothing is
# relevant".

# ── url: unconditional one-directional treatment ────────────────────────────
def test_spa_action_unchanged_url_no_longer_penalized_single_pair():
    """The exact experiment that identified the root cause: a real,
    correctly-working in-page action (every other channel moves as
    expected) with an unchanged url (no navigation, as any real SPA
    toggle/color/environment action would have) must now score as
    consistent, not a weak defect."""
    before = _state(
        "closed",
        api_state={"isDoorOpen": False}, text="Doors: Closed", aria="pressed=false",
        canvas="sig-AAA", dom_shape="shape-1",
        url="https://www.nexaexperience.com/configurator/e-vitara",
        resources=120, mutations=400,
    )
    after = _state(
        "open",
        api_state={"isDoorOpen": True}, text="Doors: Open", aria="pressed=true",
        canvas="sig-BBB", dom_shape="shape-2",
        url="https://www.nexaexperience.com/configurator/e-vitara",  # unchanged — no navigation
        resources=135, mutations=480,
    )
    evidence = check_pair(before, after)
    assert not any(e.source == "self_consistency:url" for e in evidence)
    result = score(evidence)
    assert result.verdict == FUNCTIONALLY_CONSISTENT


def test_hash_routed_url_change_still_counts_as_consistent_evidence():
    """A site that DOES encode capability state in the URL (hash routing)
    must not lose that signal — url differing is still valid,
    non-excluded corroborating evidence either way."""
    a = _state("Red", url="https://x/config#color=red", text=1)
    b = _state("Blue", url="https://x/config#color=blue", text=2)
    evidence = check_pair(a, b)
    url_evidence = next(e for e in evidence if e.source == "self_consistency:url")
    assert url_evidence.supports_defect is False


def test_url_identical_alone_produces_no_evidence_at_all():
    a = _state("Red", url="https://x/config")
    b = _state("Blue", url="https://x/config")
    assert check_pair(a, b) == []


# ── _relevant_channels() direct tests ───────────────────────────────────────
def test_relevant_channels_none_for_a_single_pair():
    """A toggle's exactly-one open/close pair — not enough data to tell
    "genuinely irrelevant channel" apart from "only one data point"."""
    a = _state("closed", aria=1, dom_shape="d")
    b = _state("open", aria=2, dom_shape="d")
    assert _relevant_channels([a, b]) is None


def test_relevant_channels_detected_across_multiple_pairs():
    red = _state("Red", aria="red", canvas="sig-red", dom_shape="D1")
    blue = _state("Blue", aria="blue", canvas="sig-blue", dom_shape="D1")
    green = _state("Green", aria="green", canvas="sig-green", dom_shape="D1")
    relevant = _relevant_channels([red, blue, green])
    assert relevant is not None
    assert "aria" in relevant and "canvas" in relevant
    assert "dom_shape" not in relevant   # never varied across any pair


def test_relevant_channels_none_when_capability_completely_inert():
    """Nothing ever varies on ANY channel, for ANY pair — must return
    None (no restriction), not an empty set, so a genuinely broken
    capability still confirms as a defect instead of every channel being
    misread as "irrelevant"."""
    a = _state("Red", text=1, aria=1, canvas="s", dom_shape="d")
    b = _state("Blue", text=1, aria=1, canvas="s", dom_shape="d")
    c = _state("Green", text=1, aria=1, canvas="s", dom_shape="d")
    assert _relevant_channels([a, b, c]) is None


# ── End-to-end: colors with structurally-unchanged DOM ──────────────────────
def test_colors_structurally_unchanged_channels_excluded_end_to_end():
    """Realistic color-swap capture set: a paint-only change legitimately
    never touches dom_shape (same DOM structure) or url (no navigation),
    and — for base colors with no price difference — text either. Only
    aria (selection state) and canvas (texture signature) genuinely vary.
    Before this fix: dom_shape/url/text all "identical" contributed
    defect weight 1.4, exactly reproducing the real 45-findings-across-
    10-colors live pattern. After: excluded, clean FUNCTIONALLY_CONSISTENT."""
    red = _state("Red", aria="red-selected", canvas="sig-red",
                 dom_shape="D1", url="https://x/config", text="Choose Color")
    blue = _state("Blue", aria="blue-selected", canvas="sig-blue",
                  dom_shape="D1", url="https://x/config", text="Choose Color")
    green = _state("Green", aria="green-selected", canvas="sig-green",
                   dom_shape="D1", url="https://x/config", text="Choose Color")

    rows = check_capability([red, blue, green])
    assert len(rows) == 3
    for row in rows:
        assert row["confidence_result"]["verdict"] == FUNCTIONALLY_CONSISTENT, row


# ── Regression: genuinely broken capability still confirms ─────────────────
def test_genuinely_inert_capability_still_confirms_defect():
    """The critical guard: a capability where NOTHING ever changes across
    ANY pair (today's DEFECT_CONFIRMED-worthy case) must keep producing
    that verdict — channel-relevance exclusion must never mask a real,
    total collision."""
    a = _state("Red", text=1, aria=1, canvas="s", dom_shape="d", url="u")
    b = _state("Blue", text=1, aria=1, canvas="s", dom_shape="d", url="u")
    c = _state("Green", text=1, aria=1, canvas="s", dom_shape="d", url="u")
    rows = check_capability([a, b, c])
    assert len(rows) == 3
    for row in rows:
        assert row["confidence_result"]["verdict"] == DEFECT_CONFIRMED, row


def test_partial_collision_within_multi_pair_capability_still_flagged():
    """A channel that DOES genuinely vary for the capability overall must
    still flag a specific pair where it happens to collide — channel
    relevance must not blanket-suppress a real, localized defect signal
    just because the channel is "usually" informative."""
    red = _state("Red", aria="red", canvas="sig-red", dom_shape="D1")
    blue = _state("Blue", aria="blue", canvas="sig-blue", dom_shape="D1")
    # Green collides with Red on canvas specifically (aria still differs) —
    # canvas is relevant overall (it varies for Red-Blue/Blue-Green), so
    # this collision must still be visible, not excluded.
    green = _state("Green", aria="green", canvas="sig-red", dom_shape="D1")

    rows = check_capability([red, blue, green])
    by_pair = {(r["label_a"], r["label_b"]): r["confidence_result"] for r in rows}
    red_green = by_pair[("Red", "Green")]
    assert any(
        e["source"] == "self_consistency:canvas" and e["supports_defect"]
        for e in red_green["evidence"]
    )


# ── Regression: toggle's exact real-world single-pair shape ────────────────
def test_toggle_single_pair_via_check_capability_now_consistent():
    """toggles.py's own real call shape:
    self_consistency.check_capability([before, after_open]) — exactly two
    captures, one pair. Confirms the fix reaches that call path too, not
    just check_pair() called directly."""
    before = _state(
        "closed", api_state={"isDoorOpen": False}, text="Closed", aria="false",
        canvas="sig-A", dom_shape="shape-1", url="https://x/config",
    )
    after = _state(
        "open", api_state={"isDoorOpen": True}, text="Open", aria="true",
        canvas="sig-B", dom_shape="shape-2", url="https://x/config",
    )
    rows = check_capability([before, after])
    assert len(rows) == 1
    assert rows[0]["confidence_result"]["verdict"] == FUNCTIONALLY_CONSISTENT
