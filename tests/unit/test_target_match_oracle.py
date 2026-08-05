"""Unit tests — engines/functional_outcome/oracles/target_match.py.
Pure data-function tests: no driver, no VerificationEngine — CapturedState
objects are constructed directly, exactly as a real caller's
state_capture.StateCapture.capture() output would look (same convention
as test_self_consistency_oracle.py)."""
from __future__ import annotations

from engines.functional_outcome.oracles.target_match import check_channel, check_fields
from engines.functional_outcome.state_capture import CapturedState


def _state(label, **snapshot):
    return CapturedState(label=label, snapshot=snapshot)


# ── check_channel (scalar_equals) ────────────────────────────────────────────
def test_matching_value_produces_consistent_evidence():
    state = _state("after", url="https://example.com/red")
    evidence = check_channel(state, "url", "https://example.com/red")
    assert len(evidence) == 1
    assert evidence[0].supports_defect is False
    assert evidence[0].source == "target_match:url"


def test_mismatched_value_produces_defect_evidence():
    state = _state("after", url="https://example.com/blue")
    evidence = check_channel(state, "url", "https://example.com/red")
    assert len(evidence) == 1
    assert evidence[0].supports_defect is True


def test_api_state_target_uses_dict_subset_matching():
    """Targeting one specific getter inside api_state's {getter: value}
    dict must not require predicting every other getter's value."""
    state = _state("after", api_state={"getCurrentColor": "Red", "getPrice": "1000"})
    evidence = check_channel(state, "api_state", {"getCurrentColor": "Red"})
    assert evidence and evidence[0].supports_defect is False

    evidence_mismatch = check_channel(state, "api_state", {"getCurrentColor": "Blue"})
    assert evidence_mismatch and evidence_mismatch[0].supports_defect is True


def test_unavailable_channel_produces_nothing():
    state = _state("after", url=None)
    assert check_channel(state, "url", "https://x") == []


def test_channel_not_in_channel_weights_produces_nothing():
    state = _state("after", made_up_channel="value")
    assert check_channel(state, "made_up_channel", "value") == []


def test_failed_capture_produces_nothing():
    state = CapturedState(label="after", snapshot={"url": "x"}, capture_failed=True)
    assert check_channel(state, "url", "x") == []


def test_check_channel_never_raises_on_malformed_state():
    state = CapturedState(label="after", snapshot=None)  # type: ignore[arg-type]
    assert check_channel(state, "url", "x") == []


# ── check_fields (composite_multi_field) ─────────────────────────────────────
def test_check_fields_scores_each_field_independently():
    """A variant whose price matches but whose trim doesn't must stay
    visible as two separate findings, not collapse into one."""
    state = _state("after", api_state={
        "getModel": "SUV-X", "getTrim": "Base", "getPrice": "25000"})
    targets = {"getModel": "SUV-X", "getTrim": "Sport", "getPrice": "25000"}
    evidence = check_fields(state, "api_state", targets)
    assert len(evidence) == 3
    by_field = {e.source: e.supports_defect for e in evidence}
    assert by_field["target_match:api_state.getModel"] is False
    assert by_field["target_match:api_state.getTrim"] is True
    assert by_field["target_match:api_state.getPrice"] is False


def test_check_fields_skips_absent_fields_never_guesses():
    """A field the site's inventory never exposed is skipped, not
    reported as a mismatch — absence is not evidence of anything."""
    state = _state("after", api_state={"getModel": "SUV-X"})
    evidence = check_fields(state, "api_state", {"getModel": "SUV-X", "getTrim": "Sport"})
    assert len(evidence) == 1
    assert evidence[0].source == "target_match:api_state.getModel"


def test_check_fields_non_dict_channel_value_produces_nothing():
    state = _state("after", api_state="not-a-dict")
    assert check_fields(state, "api_state", {"getModel": "x"}) == []


def test_check_fields_failed_capture_produces_nothing():
    state = CapturedState(label="after", snapshot={"api_state": {"getModel": "x"}},
                          capture_failed=True)
    assert check_fields(state, "api_state", {"getModel": "x"}) == []


def test_check_fields_empty_targets_produces_nothing():
    state = _state("after", api_state={"getModel": "SUV-X"})
    assert check_fields(state, "api_state", {}) == []
    assert check_fields(state, "api_state", None) == []  # type: ignore[arg-type]


def test_check_fields_never_raises_on_malformed_state():
    state = CapturedState(label="after", snapshot=None)  # type: ignore[arg-type]
    assert check_fields(state, "api_state", {"getModel": "x"}) == []
