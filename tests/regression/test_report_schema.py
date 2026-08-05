"""Regression — JSON report schema stability.

Downstream consumers (CI dashboards, the dual-run comparison gate defined
in the migration strategy) key off this structure; a field disappearing or
being renamed must fail loudly here, not in a dashboard three weeks later.
"""
import json
from datetime import datetime

from reports.json_reporter import JSONReporter
from reports.sections import ReportSections
from reports.self_evaluation import evaluate as self_evaluate
from reports.unknown_components import build_section as build_unknown_components


def _sections(results):
    return ReportSections(
        self_evaluation=self_evaluate(results, None, None),
        functional_outcome={"version": "0.1", "engines_active": [], "generated_at": ""},
        unknown_components=build_unknown_components(None),
    )


REQUIRED_TOP_LEVEL = {"meta", "environment", "summary", "variants",
                      "self_evaluation", "functional_outcome"}
REQUIRED_SELF_EVALUATION = {"execution", "recommendations"}
REQUIRED_FUNCTIONAL_OUTCOME = {"version", "engines_active", "generated_at"}
REQUIRED_META = {"url", "run_start", "run_end", "duration_s", "generated_at"}
REQUIRED_SUMMARY = {"total_variants", "passed", "failed", "skipped", "warned",
                    "pass_rate", "once_per_run_steps"}
REQUIRED_VARIANT_ROW = {"variant", "browser_id", "synthetic", "status",
                        "duration_s", "start", "end", "error", "js_errors", "modules"}
REQUIRED_MODULE_FIELDS = {"status", "duration_s", "checks", "js_errors", "error"}


def test_json_report_schema_is_stable(tmp_path, variant_results):
    rep = JSONReporter()
    rep._out_dir = tmp_path
    path = rep.generate(variant_results, datetime.now(), datetime.now(),
                        sections=_sections(variant_results))
    payload = json.loads(path.read_text(encoding="utf-8"))

    assert REQUIRED_TOP_LEVEL <= set(payload)
    assert REQUIRED_META <= set(payload["meta"])
    assert REQUIRED_SUMMARY <= set(payload["summary"])
    assert REQUIRED_SELF_EVALUATION <= set(payload["self_evaluation"])
    assert REQUIRED_FUNCTIONAL_OUTCOME <= set(payload["functional_outcome"])
    for row in payload["variants"]:
        assert REQUIRED_VARIANT_ROW <= set(row)
        for mod in row["modules"].values():
            assert REQUIRED_MODULE_FIELDS <= set(mod)


def test_summary_counts_are_internally_consistent(tmp_path, variant_results):
    rep = JSONReporter()
    rep._out_dir = tmp_path
    path = rep.generate(variant_results, datetime.now(), datetime.now(),
                        sections=_sections(variant_results))
    s = json.loads(path.read_text(encoding="utf-8"))["summary"]
    assert s["passed"] + s["failed"] + s["skipped"] + s["warned"] == s["total_variants"]
