"""Unit tests -- engines/historical_intelligence/trends.py. All functions
here are pure over a chronologically-sorted List[RunRecord]; records below
are constructed directly rather than via loader.py to isolate the trend
math from file parsing."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from engines.historical_intelligence import trends
from engines.historical_intelligence.loader import RunRecord


def _record(ts, issues=None, categories=None, passed=0, failed=0, skipped=0, warned=0):
    return RunRecord(
        path=Path(f"report_{ts.replace(':', '').replace('-', '')}.json"),
        url="https://example.com/x",
        normalized_url="https://example.com/x",
        timestamp=datetime.fromisoformat(ts),
        total_variants=passed + failed + skipped + warned,
        passed=passed, failed=failed, skipped=skipped, warned=warned,
        issues=frozenset(issues or []),
        issue_categories=categories or {},
    )


# ── pass_rate_pct ─────────────────────────────────────────────────────────────
def test_pass_rate_pct_none_when_nothing_decided():
    assert trends.pass_rate_pct(0, 0) is None


def test_pass_rate_pct_computed_over_decided_results_only():
    assert trends.pass_rate_pct(3, 1) == 75.0


# ── stability_trend ───────────────────────────────────────────────────────────
def test_stability_trend_one_point_per_record():
    records = [
        _record("2026-01-01T00:00:00", passed=1, failed=1),
        _record("2026-01-02T00:00:00", passed=3, failed=1),
    ]
    points = trends.stability_trend(records)
    assert len(points) == 2
    assert points[0]["pass_rate_pct"] == 50.0
    assert points[1]["pass_rate_pct"] == 75.0


# ── new_recurring_resolved ────────────────────────────────────────────────────
def test_new_recurring_resolved_empty_with_fewer_than_two_records():
    records = [_record("2026-01-01T00:00:00", issues=["A"])]
    assert trends.new_recurring_resolved(records) == ([], [], [])


def test_new_recurring_resolved_detects_a_new_issue():
    r1 = _record("2026-01-01T00:00:00", issues=["A"])
    r2 = _record("2026-01-02T00:00:00", issues=["A", "B"])
    new, recurring, resolved = trends.new_recurring_resolved([r1, r2])
    assert [x["signature"] for x in new] == ["B"]
    assert [x["signature"] for x in recurring] == ["A"]
    assert resolved == []


def test_new_recurring_resolved_detects_a_resolved_issue():
    r1 = _record("2026-01-01T00:00:00", issues=["A", "B"])
    r2 = _record("2026-01-02T00:00:00", issues=["A"])
    new, recurring, resolved = trends.new_recurring_resolved([r1, r2])
    assert new == []
    assert [x["signature"] for x in recurring] == ["A"]
    assert len(resolved) == 1
    assert resolved[0]["signature"] == "B"
    assert resolved[0]["last_seen_failing"] == r1.timestamp.isoformat()
    assert resolved[0]["resolved_in"] == r2.timestamp.isoformat()


def test_new_recurring_resolved_carries_category_enrichment():
    r1 = _record("2026-01-01T00:00:00", issues=["A"], categories={"A": "coverage_gap"})
    r2 = _record("2026-01-02T00:00:00", issues=["A"], categories={"A": "coverage_gap"})
    _, recurring, _ = trends.new_recurring_resolved([r1, r2])
    assert recurring[0]["category"] == "coverage_gap"


def test_new_recurring_resolved_recurring_occurrence_count_spans_full_history():
    r1 = _record("2026-01-01T00:00:00", issues=["A"])
    r2 = _record("2026-01-02T00:00:00", issues=[])
    r3 = _record("2026-01-03T00:00:00", issues=["A"])
    _, recurring, _ = trends.new_recurring_resolved([r1, r2, r3])
    assert recurring[0]["occurrences"] == 2
    assert recurring[0]["first_seen"] == r1.timestamp.isoformat()
    assert recurring[0]["last_seen"] == r3.timestamp.isoformat()


# ── frequency_table ───────────────────────────────────────────────────────────
def test_frequency_table_empty_for_no_records():
    assert trends.frequency_table([]) == []


def test_frequency_table_sorted_by_occurrences_desc_then_signature_asc():
    r1 = _record("2026-01-01T00:00:00", issues=["A", "B"])
    r2 = _record("2026-01-02T00:00:00", issues=["A"])
    r3 = _record("2026-01-03T00:00:00", issues=["A", "C"])
    freq = trends.frequency_table([r1, r2, r3])
    assert [(f["signature"], f["occurrences"]) for f in freq] == [("A", 3), ("B", 1), ("C", 1)]
    assert freq[0]["runs_analyzed"] == 3


# ── comparison ────────────────────────────────────────────────────────────────
def test_comparison_none_with_fewer_than_two_records():
    assert trends.comparison([_record("2026-01-01T00:00:00")]) is None


def test_comparison_computes_diff_and_pass_rate_delta():
    r1 = _record("2026-01-01T00:00:00", issues=["A", "B"], passed=2, failed=2)
    r2 = _record("2026-01-02T00:00:00", issues=["A", "C"], passed=3, failed=1)
    cmp = trends.comparison([r1, r2])
    assert cmp["added"] == ["C"]
    assert cmp["removed"] == ["B"]
    assert cmp["previous_pass_rate_pct"] == 50.0
    assert cmp["latest_pass_rate_pct"] == 75.0
    assert cmp["pass_rate_delta_pct"] == 25.0


def test_comparison_pass_rate_delta_none_when_undecided():
    r1 = _record("2026-01-01T00:00:00", skipped=3)
    r2 = _record("2026-01-02T00:00:00", passed=1)
    cmp = trends.comparison([r1, r2])
    assert cmp["previous_pass_rate_pct"] is None
    assert cmp["pass_rate_delta_pct"] is None
