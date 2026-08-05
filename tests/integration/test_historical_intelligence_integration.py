"""Integration tests -- the full pipeline from a REAL JSONReporter-written
report file through to HistoricalIntelligenceAssessor's cross-run trends.

Unlike tests/unit/test_historical_intelligence_*.py (which construct report
dicts by hand to isolate parsing/trend math), these prove engines/
historical_intelligence/ can actually consume reports/json_reporter.py's
real, current-shape output end-to-end -- the same report_*.json files a
live run would leave in reports_dir.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from discovery.blueprint import Component, One3DInfo, WebsiteBlueprint
from engines.historical_intelligence.assessor import HistoricalIntelligenceAssessor
from reports.json_reporter import JSONReporter
from reports.sections import ReportSections

_URL = "https://example.com/conf"


def _blueprint():
    return WebsiteBlueprint(
        url=_URL, title="Example",
        variants=["SIGMA", "DELTA", "ZETA", "ALPHA"],
        components=[Component(kind="dom_baseline", source="pattern", count=1)],
        one3d=One3DInfo(),
    )


def _sections():
    return ReportSections(
        self_evaluation={},
        functional_outcome={"version": "0.1", "engines_active": [], "generated_at": ""},
        unknown_components=[],
    )


def test_full_pipeline_recurring_issue_from_two_real_reports(tmp_path, variant_results):
    """Same failing variant set written twice, a day apart -- the ZETA
    dom_baseline failure must surface as recurring, not new."""
    rep = JSONReporter()
    rep._out_dir = tmp_path
    bp = _blueprint()

    day_ago = datetime.now() - timedelta(days=1)
    rep.generate(variant_results, day_ago - timedelta(minutes=2), day_ago, sections=_sections(), blueprint=bp)
    rep.generate(variant_results, datetime.now() - timedelta(minutes=2), datetime.now(), sections=_sections(), blueprint=bp)

    result = HistoricalIntelligenceAssessor().assess(_URL, reports_dir=tmp_path)
    assert result.runs_analyzed == 2
    assert result.insufficient_history is False
    signatures = {r["signature"] for r in result.recurring_issues}
    assert "variant=ZETA module=dom_baseline check=DOM ready state" in signatures
    assert result.new_issues == []
    assert result.resolved_issues == []


def test_full_pipeline_resolved_issue_from_two_real_reports(tmp_path, variant_results):
    """First run fails ZETA's dom_baseline check (from the shared fixture);
    second run has the exact same variant fixed to PASS -- the assessor
    must report it as resolved, and the comparison must show it removed."""
    from runner.execution_engine import VariantResult

    rep = JSONReporter()
    rep._out_dir = tmp_path
    bp = _blueprint()

    rep.generate(variant_results, datetime.now() - timedelta(days=1, minutes=2),
                 datetime.now() - timedelta(days=1), sections=_sections(), blueprint=bp)

    fixed = []
    for name, status, synthetic in (
        ("SIGMA", "PASS", False), ("DELTA", "PASS", False),
        ("ZETA", "PASS", False), ("ALPHA", "SKIP", False),
        ("VARIANT_COMPARE", "SKIP", True),
    ):
        vr = VariantResult(name, browser_id=1, synthetic=synthetic)
        vr.add_module("dom_baseline", status, 0.5, [{"name": "DOM ready state", "status": status}], [])
        vr.finish(status)
        fixed.append(vr)
    rep.generate(fixed, datetime.now() - timedelta(minutes=2), datetime.now(), sections=_sections(), blueprint=bp)

    result = HistoricalIntelligenceAssessor().assess(_URL, reports_dir=tmp_path)
    assert result.runs_analyzed == 2
    resolved_signatures = {r["signature"] for r in result.resolved_issues}
    assert "variant=ZETA module=dom_baseline check=DOM ready state" in resolved_signatures
    assert result.comparison is not None
    assert "variant=ZETA module=dom_baseline check=DOM ready state" in result.comparison["removed"]
