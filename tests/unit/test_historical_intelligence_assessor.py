"""Unit tests -- engines/historical_intelligence/assessor.py
(HistoricalIntelligenceAssessor), the package's single public facade."""
from __future__ import annotations

import json

from engines.historical_intelligence.assessor import HistoricalIntelligenceAssessor


def _module(status="PASS", checks=None):
    return {"status": status, "checks": checks or [], "js_errors": [], "error": None}


def _variant(name, modules=None):
    return {"variant": name, "browser_id": 0, "synthetic": False, "status": "PASS", "modules": modules or {}}


def _report(url, run_start, variants=None, summary=None):
    return {
        "meta": {"url": url, "run_start": run_start, "run_end": run_start,
                  "duration_s": 1.0, "generated_at": run_start},
        "summary": summary or {"total_variants": 0, "passed": 0, "failed": 0, "skipped": 0, "warned": 0},
        "variants": variants or [],
    }


def _write(tmp_path, name, payload):
    (tmp_path / name).write_text(json.dumps(payload), encoding="utf-8")


def test_assess_never_raises_on_a_missing_directory(tmp_path):
    result = HistoricalIntelligenceAssessor().assess("https://example.com/x", reports_dir=tmp_path / "nope")
    assert result.runs_analyzed == 0
    assert result.insufficient_history is True


def test_assess_never_raises_on_a_garbage_url(tmp_path):
    result = HistoricalIntelligenceAssessor().assess(None, reports_dir=tmp_path)
    assert result.identity_url == ""
    assert result.insufficient_history is True


def test_assess_single_run_reports_insufficient_history(tmp_path):
    _write(tmp_path, "report_20260101_000000.json", _report(
        "https://example.com/x", "2026-01-01T00:00:00",
        summary={"total_variants": 1, "passed": 1, "failed": 0, "skipped": 0, "warned": 0},
    ))
    result = HistoricalIntelligenceAssessor().assess("https://example.com/x", reports_dir=tmp_path)
    assert result.runs_analyzed == 1
    assert result.insufficient_history is True
    assert len(result.stability_trend) == 1
    assert result.new_issues == []
    assert result.comparison is None


def test_assess_single_run_still_populates_frequency_table(tmp_path):
    """frequency_table needs no "prior" to compare against (unlike new/
    recurring/resolved/comparison) so it must not be gated behind
    insufficient_history -- adversarial review found the original
    implementation withheld it even for a single run, contradicting
    trends.py's own documented intent."""
    _write(tmp_path, "report_20260101_000000.json", _report(
        "https://example.com/x", "2026-01-01T00:00:00",
        variants=[_variant("Red", modules={"colors": _module("FAIL", checks=[{"name": "swap", "status": "FAIL"}])})],
        summary={"total_variants": 1, "passed": 0, "failed": 1, "skipped": 0, "warned": 0},
    ))
    result = HistoricalIntelligenceAssessor().assess("https://example.com/x", reports_dir=tmp_path)
    assert result.insufficient_history is True
    assert result.frequency_table == [
        {"signature": "variant=Red module=colors check=swap", "category": None, "occurrences": 1, "runs_analyzed": 1}
    ]


def test_assess_two_runs_computes_full_trends(tmp_path):
    _write(tmp_path, "report_20260101_000000.json", _report(
        "https://example.com/x", "2026-01-01T00:00:00",
        variants=[_variant("Red", modules={"colors": _module("FAIL", checks=[{"name": "swap", "status": "FAIL"}])})],
        summary={"total_variants": 1, "passed": 0, "failed": 1, "skipped": 0, "warned": 0},
    ))
    _write(tmp_path, "report_20260102_000000.json", _report(
        "https://example.com/x", "2026-01-02T00:00:00",
        variants=[_variant("Red", modules={"colors": _module("PASS")})],
        summary={"total_variants": 1, "passed": 1, "failed": 0, "skipped": 0, "warned": 0},
    ))
    result = HistoricalIntelligenceAssessor().assess("https://example.com/x", reports_dir=tmp_path)
    assert result.runs_analyzed == 2
    assert result.insufficient_history is False
    assert len(result.stability_trend) == 2
    assert result.comparison is not None
    assert result.comparison["removed"] == ["variant=Red module=colors check=swap"]
    assert any(r["signature"] == "variant=Red module=colors check=swap" for r in result.resolved_issues)


def test_assess_only_matches_the_requested_identity(tmp_path):
    _write(tmp_path, "report_20260101_000000.json", _report("https://a.example.com/x", "2026-01-01T00:00:00"))
    _write(tmp_path, "report_20260102_000000.json", _report("https://b.example.com/x", "2026-01-02T00:00:00"))
    _write(tmp_path, "report_20260103_000000.json", _report("https://a.example.com/x", "2026-01-03T00:00:00"))
    result = HistoricalIntelligenceAssessor().assess("https://a.example.com/x", reports_dir=tmp_path)
    assert result.runs_analyzed == 2


def test_assess_normalizes_query_string_variance_as_the_same_identity(tmp_path):
    _write(tmp_path, "report_20260101_000000.json", _report("https://example.com/x?session=1", "2026-01-01T00:00:00"))
    _write(tmp_path, "report_20260102_000000.json", _report("https://example.com/x?session=2", "2026-01-02T00:00:00"))
    result = HistoricalIntelligenceAssessor().assess("https://example.com/x", reports_dir=tmp_path)
    assert result.runs_analyzed == 2
    assert result.insufficient_history is False


def test_assess_propagates_skipped_files_from_the_whole_directory_scan(tmp_path):
    _write(tmp_path, "report_20260101_000000.json", _report("https://example.com/x", "2026-01-01T00:00:00"))
    _write(tmp_path, "report_20260102_000000.json", _report("https://example.com/x", "2026-01-02T00:00:00"))
    (tmp_path / "report_20260103_000000.json").write_text("{not json", encoding="utf-8")
    result = HistoricalIntelligenceAssessor().assess("https://example.com/x", reports_dir=tmp_path)
    assert result.runs_analyzed == 2
    assert len(result.skipped_files) == 1
