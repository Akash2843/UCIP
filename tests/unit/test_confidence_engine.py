"""Unit tests — engines/functional_outcome/confidence.py (shared scoring
contract for every Functional Defect Detection engine)."""
from __future__ import annotations

import math

from engines.functional_outcome.confidence import (
    DEFECT_CONFIRMED,
    FUNCTIONALLY_CONSISTENT,
    NOT_EVALUABLE,
    Evidence,
    compose_chain_confidence,
    score,
)


# ── score() ──────────────────────────────────────────────────────────────────
def test_no_evidence_is_not_evaluable():
    result = score([])
    assert result.verdict == NOT_EVALUABLE
    assert result.confidence == 0.0

    result_none = score(None)
    assert result_none.verdict == NOT_EVALUABLE


def test_single_weak_defect_signal_never_confirms_alone():
    result = score([Evidence("weak_signal", weight=0.3, supports_defect=True)])
    assert result.verdict == NOT_EVALUABLE
    assert "weak_signal" in result.reasoning


def test_strong_single_defect_signal_confirms():
    result = score([Evidence("strong_signal", weight=0.7, supports_defect=True)])
    assert result.verdict == DEFECT_CONFIRMED
    assert result.confidence == 0.7
    assert result.sources_used() == ["strong_signal"]


def test_multiple_weak_defect_signals_can_sum_to_confirmed():
    result = score([
        Evidence("a", weight=0.35, supports_defect=True),
        Evidence("b", weight=0.35, supports_defect=True),
    ])
    assert result.verdict == DEFECT_CONFIRMED
    assert math.isclose(result.confidence, 0.7)


def test_all_consistent_evidence_is_functionally_consistent():
    result = score([
        Evidence("a", weight=0.4, supports_defect=False),
        Evidence("b", weight=0.3, supports_defect=False),
    ])
    assert result.verdict == FUNCTIONALLY_CONSISTENT


def test_consistent_evidence_below_observation_floor_is_not_evaluable():
    result = score([Evidence("a", weight=0.1, supports_defect=False)])
    assert result.verdict == NOT_EVALUABLE


def test_defect_weight_capped_at_one():
    result = score([
        Evidence("a", weight=0.9, supports_defect=True),
        Evidence("b", weight=0.9, supports_defect=True),
    ])
    assert result.confidence == 1.0


def test_custom_thresholds_respected():
    result = score(
        [Evidence("a", weight=0.5, supports_defect=True)],
        confirm_weight=0.4,
    )
    assert result.verdict == DEFECT_CONFIRMED


def test_never_raises_on_malformed_evidence():
    bad_items = [
        None, "not evidence", 42,
        Evidence("nan_weight", weight=float("nan"), supports_defect=True),
        Evidence("negative_weight", weight=-1.0, supports_defect=True),
    ]
    result = score(bad_items)  # must not raise
    assert result.verdict == NOT_EVALUABLE


# ── Fix 1 (2026-07-18): netting condition, locking the confirmed root
# cause of Finding 3 (real-world validation, variants.py false FAIL) —
# mirrors the isolated experiments that proved the mechanism directly.
def test_defect_confirmed_blocked_when_consistent_evidence_also_substantial():
    """Experiment 1A: one quiet channel at exactly the confirm bar (0.6)
    alongside one clearly-positive channel (0.7) must no longer confirm —
    both sides independently clear the bar, which is a genuine conflict,
    not proof either way."""
    result = score([
        Evidence("text", weight=0.7, supports_defect=False),
        Evidence("quiet_channel", weight=0.6, supports_defect=True),
    ])
    assert result.verdict == NOT_EVALUABLE
    assert "conflicting evidence" in result.reasoning


def test_overwhelming_consistent_evidence_still_blocks_confirmation():
    """Experiment 1B: raising the positive evidence to an extreme (5.0)
    must not change the outcome versus 1A — proves there is still no
    magnitude-dependent netting, just a fixed floor on the consistent
    side, matching the smallest-possible-fix design."""
    result = score([
        Evidence("text", weight=5.0, supports_defect=False),
        Evidence("quiet_channel", weight=0.6, supports_defect=True),
    ])
    assert result.verdict == NOT_EVALUABLE


def test_defect_confirmed_still_fires_with_no_competing_evidence():
    """Regression lock: the pre-existing 'blind toggle' canary shape
    (nothing changed anywhere, zero consistent evidence) must still
    confirm exactly as before Fix 1 — the new condition must never
    interfere when there's nothing on the other side to conflict with."""
    result = score([Evidence("aria", weight=0.6, supports_defect=True)])
    assert result.verdict == DEFECT_CONFIRMED
    assert result.confidence == 0.6


def test_to_dict_shape():
    result = score([Evidence("a", weight=0.8, supports_defect=True, detail="x")])
    d = result.to_dict()
    assert set(d) == {"verdict", "confidence", "evidence", "sources", "reasoning"}
    assert d["evidence"][0] == {
        "source": "a", "weight": 0.8, "supports_defect": True, "detail": "x",
    }


# ── compose_chain_confidence() ──────────────────────────────────────────────
def test_chain_with_no_confirmed_findings_is_not_evaluable():
    inconclusive = score([Evidence("a", weight=0.1, supports_defect=True)])
    result = compose_chain_confidence([inconclusive])
    assert result.verdict == NOT_EVALUABLE


def test_chain_of_confirmed_findings_composes():
    a = score([Evidence("a", weight=0.8, supports_defect=True)])
    b = score([Evidence("b", weight=0.8, supports_defect=True)])
    result = compose_chain_confidence([a, b], correlation_strength=1.0)
    assert result.verdict == DEFECT_CONFIRMED
    assert len(result.evidence) == 2


def test_chain_discounted_by_weak_correlation():
    a = score([Evidence("a", weight=0.9, supports_defect=True)])
    result = compose_chain_confidence([a], correlation_strength=0.1)
    assert result.confidence < 0.2


def test_chain_never_raises_on_empty_input():
    assert compose_chain_confidence([]).verdict == NOT_EVALUABLE
    assert compose_chain_confidence(None).verdict == NOT_EVALUABLE
