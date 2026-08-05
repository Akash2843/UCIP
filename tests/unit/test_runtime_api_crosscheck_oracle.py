"""Unit tests — engines/functional_outcome/oracles/runtime_api_crosscheck.py.
Mostly pure data-function tests over CapturedState objects, no driver
needed — plus a dedicated section at the end for _measure_noisy_channels()
and the noise-gated corroboration fix (Critical #3), which does need a
fake driver to exercise its own local VerificationEngine calibration."""
from __future__ import annotations

from engines.functional_outcome.confidence import DEFECT_CONFIRMED
from engines.functional_outcome.oracles.runtime_api_crosscheck import (
    _measure_noisy_channels,
    check_all_pairs,
    check_pair,
    find_toggle_getter_pairs,
)
from engines.functional_outcome.state_capture import CapturedState
from tests.conftest import FakeLogger, FakePlaywrightPage


def _state(label, api=None, **rest):
    snap = dict(rest)
    if api is not None:
        snap["api_state"] = api
    return CapturedState(label=label, snapshot=snap)


# ── find_toggle_getter_pairs ──────────────────────────────────────────────
def test_pairs_toggle_with_matching_is_getter():
    pairs = find_toggle_getter_pairs({"toggleDoors", "isDoorOpen", "irrelevantMethod"})
    assert ("toggleDoors", "isDoorOpen") in pairs


def test_pairs_toggle_with_matching_get_or_has_getter():
    pairs = find_toggle_getter_pairs({"toggleLights", "getLightsState"})
    assert ("toggleLights", "getLightsState") in pairs

    pairs2 = find_toggle_getter_pairs({"toggleSunroof", "hasSunroofOpen"})
    assert ("toggleSunroof", "hasSunroofOpen") in pairs2


def test_toggle_with_no_partner_is_omitted():
    pairs = find_toggle_getter_pairs({"toggleWheels", "getUnrelatedThing"})
    assert pairs == []


def test_never_pairs_a_toggle_with_another_toggle():
    pairs = find_toggle_getter_pairs({"toggleDoors", "toggleDoorsAlternate"})
    assert pairs == []


def test_find_pairs_never_raises_on_garbage():
    assert find_toggle_getter_pairs(None) == []  # type: ignore[arg-type]
    assert find_toggle_getter_pairs([None, 42, "toggle"]) == []  # type: ignore[list-item]


# ── check_pair ────────────────────────────────────────────────────────────
def test_getter_flips_is_consistent_evidence():
    before = _state("before", api={"isDoorOpen": "false"})
    after = _state("after", api={"isDoorOpen": "true"})
    evidence = check_pair("isDoorOpen", before, after, other_channels_changed=True)
    assert evidence and all(not e.supports_defect for e in evidence)


def test_getter_stuck_with_corroboration_is_defect_evidence():
    before = _state("before", api={"isDoorOpen": "false"}, text=1)
    after = _state("after", api={"isDoorOpen": "false"}, text=2)  # something else moved
    evidence = check_pair("isDoorOpen", before, after, other_channels_changed=True)
    assert evidence and all(e.supports_defect for e in evidence)
    result = evidence[0]
    assert "possible runtime-API/UI desync" in result.detail


def test_getter_stuck_without_corroboration_reports_nothing():
    """The ORVM/WHEEL trap: a getter that never updates AND nothing else
    moved either is more likely an unreliable getter than a real defect —
    this oracle must not blame it alone."""
    before = _state("before", api={"isOrvmFolded": "false"})
    after = _state("after", api={"isOrvmFolded": "false"})
    evidence = check_pair("isOrvmFolded", before, after, other_channels_changed=False)
    assert evidence == []


def test_check_pair_derives_corroboration_when_not_supplied():
    before = _state("before", api={"isDoorOpen": "false"}, text=1)
    after = _state("after", api={"isDoorOpen": "false"}, text=2)
    evidence = check_pair("isDoorOpen", before, after)  # no explicit flag
    assert evidence and evidence[0].supports_defect is True


def test_check_pair_missing_getter_returns_nothing():
    before = _state("before", api={})
    after = _state("after", api={"isDoorOpen": "true"})
    assert check_pair("isDoorOpen", before, after, other_channels_changed=True) == []


def test_check_pair_failed_capture_returns_nothing():
    before = CapturedState(label="before", snapshot={}, capture_failed=True)
    after = _state("after", api={"isDoorOpen": "true"})
    assert check_pair("isDoorOpen", before, after) == []


def test_check_pair_never_raises_on_malformed_input():
    before = CapturedState(label="before", snapshot=None)  # type: ignore[arg-type]
    after = _state("after", api={"isDoorOpen": "true"})
    assert check_pair("isDoorOpen", before, after) == []


# ── check_all_pairs ────────────────────────────────────────────────────────
def test_check_all_pairs_end_to_end():
    before = _state("before", api={"isDoorOpen": "false", "isLightsOn": "false"}, text=1)
    after = _state("after", api={"isDoorOpen": "false", "isLightsOn": "true"}, text=2)
    rows = check_all_pairs(
        methods={"toggleDoors", "isDoorOpen", "toggleLights", "isLightsOn"},
        before=before, after=after,
    )
    by_getter = {r["getter"]: r["confidence_result"]["verdict"] for r in rows}
    assert by_getter["isDoorOpen"] == DEFECT_CONFIRMED     # stuck + corroborated elsewhere
    assert "isLightsOn" not in by_getter or \
        by_getter["isLightsOn"] != DEFECT_CONFIRMED         # flipped correctly, not a defect


def test_check_all_pairs_never_raises_on_garbage():
    assert check_all_pairs(None, CapturedState(label="a"), CapturedState(label="b")) == []  # type: ignore[arg-type]


# ── traced_action_methods scoping (Tier 2 real-world finding: hotspots) ────
def test_check_all_pairs_scopes_to_traced_action_methods():
    """THE fix: without scoping, an untouched toggle's stuck getter gets
    misattributed as a confirmed defect purely because an unrelated
    action moved some other channel elsewhere. With traced_action_methods
    restricting to what the probe actually invoked, the untouched toggle
    is excluded entirely — even though its own corroboration condition
    is technically met, exactly reproducing the real-world staging/
    production probe (toggleHotspot's actual click called
    viewFeatureHotspot/hideAllButtons, never toggleDoors/toggleLights,
    yet both were flagged as confirmed defects before this fix)."""
    before = _state("before", api={"isDoorOpen": "false", "isLightsOn": "false"}, text=1)
    after = _state("after", api={"isDoorOpen": "false", "isLightsOn": "false"}, text=2)
    methods = {"toggleDoors", "isDoorOpen", "toggleLights", "isLightsOn"}

    # Without scoping (the pre-fix, buggy call shape): both get flagged.
    unscoped = check_all_pairs(methods=methods, before=before, after=after)
    assert len(unscoped) == 2
    assert all(r["confidence_result"]["verdict"] == DEFECT_CONFIRMED for r in unscoped)

    # Scoped to only what was actually traced as called: the untouched
    # toggle is excluded entirely, not just down-weighted.
    scoped = check_all_pairs(methods=methods, before=before, after=after,
                              traced_action_methods={"toggleDoors"})
    assert len(scoped) == 1
    assert scoped[0]["action_method"] == "toggleDoors"


def test_check_all_pairs_empty_traced_set_excludes_everything():
    before = _state("before", api={"isDoorOpen": "false"}, text=1)
    after = _state("after", api={"isDoorOpen": "false"}, text=2)
    rows = check_all_pairs(methods={"toggleDoors", "isDoorOpen"}, before=before, after=after,
                            traced_action_methods=set())
    assert rows == []


def test_check_all_pairs_none_traced_methods_is_unrestricted():
    """Default (no restriction) stays byte-identical to this function's
    behavior before traced_action_methods existed."""
    before = _state("before", api={"isDoorOpen": "false"}, text=1)
    after = _state("after", api={"isDoorOpen": "false"}, text=2)
    rows = check_all_pairs(methods={"toggleDoors", "isDoorOpen"}, before=before, after=after,
                            traced_action_methods=None)
    assert len(rows) == 1
    assert rows[0]["confidence_result"]["verdict"] == DEFECT_CONFIRMED


# ── Noise-gated corroboration (Critical #3 fix, 2026-08) ───────────────────
# Root cause: a permanently-stuck ORVM/WHEEL-shaped getter's verdict could
# flip between "no finding" and a confirmed mismatch purely because SOME
# unrelated equality channel (canvas/dom_shape/text/aria/url) happened to
# move between the before/after captures for a reason that had nothing to
# do with the toggle under test (idle camera animation, a lazy-loaded
# string, ...). _measure_noisy_channels() calibrates a throwaway
# VerificationEngine of its own -- never StateCapture's, never
# self_consistency's shared comparison helpers -- purely to exclude a
# channel like that from counting as corroboration here.
class _NoisyTextWorld:
    """Fake page whose `text` channel changes on every read even with zero
    interaction -- standing in for the exact kind of ambient noise
    (a lazily-updating spec string, an idle-ticking clock, a rotating
    camera frame) that used to be indistinguishable from real
    corroborating evidence. Every other channel stays constant."""

    def __init__(self):
        self.reads = 0

    def router(self, script, arg=None):
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            self.reads += 1
            include_canvas = arg if arg is not None else True
            return {
                "url": "https://example.com/conf", "text": self.reads,
                "aria": 5, "canvas": "48211:0" if include_canvas else None,
                "canvas_ms": 0.0, "dom_shape": "1500#42",
                "resources": 100, "mutations": 1000,
            }
        return None


def test_measure_noisy_channels_identifies_a_channel_that_moves_at_idle(fast_verification):
    world = _NoisyTextWorld()
    driver = FakePlaywrightPage(script_router=world.router)
    noisy = _measure_noisy_channels(driver, FakeLogger())
    assert "text" in noisy
    assert "aria" not in noisy   # constant across idle reads -- not noisy


def test_measure_noisy_channels_empty_when_driver_is_none():
    assert _measure_noisy_channels(None) == set()


def test_measure_noisy_channels_empty_when_calibration_raises():
    class _BoomPage:
        def evaluate(self, script, arg=None):
            raise RuntimeError("boom")

    assert _measure_noisy_channels(_BoomPage()) == set()


def test_reproduced_flakiness_without_driver_matches_pre_fix_behavior():
    """Regression guard for the reproduction itself: omitting driver=
    (every call site before this fix existed) must stay byte-for-byte
    identical to the old, unfixed behavior -- an unrelated `text` delta
    alone still swings a permanently-stuck getter to DEFECT_CONFIRMED
    when no calibration is requested. This is what proves the fix is
    additive, not a silent behavior change for anyone who doesn't opt in."""
    before = _state("before", api={"isWheelExtended": "false"}, text="Doors")
    after = _state("after", api={"isWheelExtended": "false"}, text="Doors ")
    rows = check_all_pairs(
        methods={"toggleWheel", "isWheelExtended"}, before=before, after=after,
        traced_action_methods={"toggleWheel"},
    )
    assert len(rows) == 1
    assert rows[0]["confidence_result"]["verdict"] == DEFECT_CONFIRMED


def test_noise_calibration_suppresses_the_false_finding_for_a_stuck_getter(fast_verification):
    """THE fix: the exact same before/after pair as the reproduction above
    -- the only difference is passing driver=/logger= so the corroboration
    gate calibrates first. `text` is measured idle-noisy on this fake page
    (_NoisyTextWorld), so the same unrelated `text` delta that used to
    swing the verdict to DEFECT_CONFIRMED no longer counts as
    corroboration -- the permanently-stuck getter correctly produces NO
    finding instead, exactly the ORVM/WHEEL trap this oracle's own
    docstring says it must never fall into."""
    world = _NoisyTextWorld()
    driver = FakePlaywrightPage(script_router=world.router)
    logger = FakeLogger()

    before = _state("before", api={"isWheelExtended": "false"}, text="Doors")
    after = _state("after", api={"isWheelExtended": "false"}, text="Doors ")
    rows = check_all_pairs(
        methods={"toggleWheel", "isWheelExtended"}, before=before, after=after,
        traced_action_methods={"toggleWheel"}, driver=driver, logger=logger,
    )
    assert rows == []


def test_noise_calibration_does_not_suppress_genuine_corroboration(fast_verification):
    """The fix must only filter the SPECIFIC channel(s) measured noisy --
    a real, independently-corroborating change on a DIFFERENT (non-noisy)
    channel must still produce the confirmed-mismatch finding exactly as
    before. Proves this isn't a blunt "never corroborate" regression."""
    world = _NoisyTextWorld()
    driver = FakePlaywrightPage(script_router=world.router)
    logger = FakeLogger()

    # `aria` is untouched by _NoisyTextWorld's idle noise (only `text`
    # increments every read) -- a real, independent corroborating change.
    before = _state("before", api={"isWheelExtended": "false"}, aria=1, text="Doors")
    after = _state("after", api={"isWheelExtended": "false"}, aria=2, text="Doors ")
    rows = check_all_pairs(
        methods={"toggleWheel", "isWheelExtended"}, before=before, after=after,
        traced_action_methods={"toggleWheel"}, driver=driver, logger=logger,
    )
    assert len(rows) == 1
    assert rows[0]["confidence_result"]["verdict"] == DEFECT_CONFIRMED
