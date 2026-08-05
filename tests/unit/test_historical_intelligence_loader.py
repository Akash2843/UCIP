"""Unit tests -- engines/historical_intelligence/loader.py (normalize_url,
load_reports, list_known_identities)."""
from __future__ import annotations

import json

from engines.historical_intelligence.loader import list_known_identities, load_reports, normalize_url


# ── Report-dict builders (same shape convention as test_rca_assessor.py) ────
def _module(status="PASS", checks=None):
    return {"status": status, "checks": checks or [], "js_errors": [], "error": None}


def _variant(name, modules=None, synthetic=False):
    return {"variant": name, "browser_id": 0, "synthetic": synthetic, "status": "PASS",
            "modules": modules or {}}


def _report(url, run_start="2026-01-01T00:00:00", variants=None, summary=None, rca_findings=None):
    payload = {
        "meta": {"url": url, "run_start": run_start, "run_end": run_start,
                  "duration_s": 1.0, "generated_at": run_start},
        "summary": summary or {"total_variants": 0, "passed": 0, "failed": 0, "skipped": 0, "warned": 0},
        "variants": variants or [],
    }
    if rca_findings is not None:
        payload["root_cause_analysis"] = {"findings": rca_findings}
    return payload


def _write(tmp_path, name, payload):
    (tmp_path / name).write_text(json.dumps(payload), encoding="utf-8")


# ── normalize_url ────────────────────────────────────────────────────────────
def test_normalize_url_lowercases_scheme_and_host():
    assert normalize_url("HTTPS://Example.COM/path") == "https://example.com/path"


def test_normalize_url_strips_query_and_fragment():
    assert normalize_url("https://example.com/path?x=1#frag") == "https://example.com/path"


def test_normalize_url_strips_trailing_slash():
    assert normalize_url("https://example.com/path/") == "https://example.com/path"


def test_normalize_url_empty_or_unparseable_returns_empty_string():
    assert normalize_url("") == ""
    assert normalize_url(None) == ""
    assert normalize_url("not-a-url") == ""


# ── load_reports ──────────────────────────────────────────────────────────────
def test_load_reports_empty_or_missing_directory_returns_no_records(tmp_path):
    records, skipped = load_reports(tmp_path / "does-not-exist")
    assert records == []
    assert skipped == []

    records, skipped = load_reports(tmp_path)
    assert records == []
    assert skipped == []


def test_load_reports_parses_a_valid_report(tmp_path):
    _write(tmp_path, "report_20260101_000000.json", _report(
        "https://example.com/configurator",
        summary={"total_variants": 2, "passed": 1, "failed": 1, "skipped": 0, "warned": 0},
    ))
    records, skipped = load_reports(tmp_path)
    assert skipped == []
    assert len(records) == 1
    r = records[0]
    assert r.normalized_url == "https://example.com/configurator"
    assert r.total_variants == 2
    assert r.passed == 1
    assert r.failed == 1


def test_load_reports_skips_invalid_json_with_a_reason(tmp_path):
    (tmp_path / "report_20260101_000000.json").write_text("{not json", encoding="utf-8")
    records, skipped = load_reports(tmp_path)
    assert records == []
    assert len(skipped) == 1
    assert "invalid JSON" in skipped[0]["reason"]


def test_load_reports_skips_non_object_json_root(tmp_path):
    (tmp_path / "report_20260101_000000.json").write_text("[1, 2, 3]", encoding="utf-8")
    records, skipped = load_reports(tmp_path)
    assert records == []
    assert len(skipped) == 1
    assert "not a JSON object" in skipped[0]["reason"]


def test_load_reports_skips_report_with_missing_url(tmp_path):
    _write(tmp_path, "report_20260101_000000.json", _report(""))
    records, skipped = load_reports(tmp_path)
    assert records == []
    assert len(skipped) == 1
    assert "meta.url" in skipped[0]["reason"]


def test_load_reports_ignores_files_not_matching_report_glob(tmp_path):
    _write(tmp_path, "report_20260101_000000.json", _report("https://example.com/x"))
    (tmp_path / "functional_outcome_20260101_000000.json").write_text("not even json", encoding="utf-8")
    records, skipped = load_reports(tmp_path)
    assert len(records) == 1
    assert skipped == []  # the sibling file was never glob-matched, so never attempted


def test_load_reports_tolerates_legacy_schema_fields(tmp_path):
    """Reports written before the current json_reporter.py carried
    meta.vehicle/meta.brand -- loader must not choke on extra legacy keys."""
    payload = _report("https://example.com/x")
    payload["meta"]["vehicle"] = "GRAND_VITARA"
    payload["meta"]["brand"] = "NEXA"
    _write(tmp_path, "report_20260101_000000.json", payload)
    records, skipped = load_reports(tmp_path)
    assert skipped == []
    assert len(records) == 1


def test_load_reports_extracts_issue_signatures_from_failing_checks(tmp_path):
    payload = _report("https://example.com/x", variants=[
        _variant("Red", modules={
            "colors": _module("FAIL", checks=[{"name": "swap", "status": "FAIL"}]),
            "dom_baseline": _module("PASS", checks=[{"name": "ready", "status": "PASS"}]),
        }),
    ])
    _write(tmp_path, "report_20260101_000000.json", payload)
    records, _ = load_reports(tmp_path)
    assert records[0].issues == {"variant=Red module=colors check=swap"}


def test_load_reports_module_level_failure_signature_matches_rca_effect_ref_format(tmp_path):
    """A module-level FAIL with no itemized checks list must produce the
    EXACT same signature format engines.rca.evidence.Effect.ref uses for
    this same case ("variant=V module=M check=", with a literal trailing
    empty check= -- Effect.kind is "check" even here, and check_name
    defaults to ""). Adversarial review (2026-07-25) found the original
    implementation instead produced "variant=V module=M" with no trailing
    "check=", which silently broke RCA category enrichment for every
    module-level-only effect since the two strings never matched."""
    payload = _report("https://example.com/x", variants=[
        _variant("Red", modules={"webgl_runtime": _module("FAIL", checks=[])}),
    ])
    _write(tmp_path, "report_20260101_000000.json", payload)
    records, _ = load_reports(tmp_path)
    assert records[0].issues == {"variant=Red module=webgl_runtime check="}


def test_load_reports_enriches_module_level_failure_with_rca_category(tmp_path):
    """End-to-end proof of the fix above: an RCA finding whose effect_ref
    is the module-level form must now actually match and enrich."""
    payload = _report("https://example.com/x", variants=[
        _variant("Red", modules={"webgl_runtime": _module("FAIL", checks=[])}),
    ], rca_findings=[
        {"effect_ref": "variant=Red module=webgl_runtime check=", "category": "rendering_state_desync"},
    ])
    _write(tmp_path, "report_20260101_000000.json", payload)
    records, _ = load_reports(tmp_path)
    assert records[0].issue_categories == {
        "variant=Red module=webgl_runtime check=": "rendering_state_desync"
    }


def test_load_reports_enriches_matching_signature_with_rca_category(tmp_path):
    payload = _report("https://example.com/x", variants=[
        _variant("Red", modules={
            "colors": _module("FAIL", checks=[{"name": "swap", "status": "FAIL"}]),
        }),
    ], rca_findings=[
        {"effect_ref": "variant=Red module=colors check=swap", "category": "site_behavioral_regression"},
    ])
    _write(tmp_path, "report_20260101_000000.json", payload)
    records, _ = load_reports(tmp_path)
    assert records[0].issue_categories == {
        "variant=Red module=colors check=swap": "site_behavioral_regression"
    }


def test_load_reports_ignores_rca_findings_with_index_keyed_refs(tmp_path):
    """fove_regression/ai_finding-kind RCA findings use index-based refs
    (e.g. "functional_outcome...regressions[0]") that aren't stable across
    runs -- these must never be folded into issue_categories since there is
    no real check signature to attach them to."""
    payload = _report("https://example.com/x", variants=[
        _variant("Red", modules={"colors": _module("PASS")}),
    ], rca_findings=[
        {"effect_ref": "functional_outcome.regression_intelligence.regressions[0]",
         "category": "site_behavioral_regression"},
    ])
    _write(tmp_path, "report_20260101_000000.json", payload)
    records, _ = load_reports(tmp_path)
    assert records[0].issue_categories == {}
    assert records[0].issues == set()


def test_load_reports_never_raises_on_a_directory_full_of_garbage(tmp_path):
    for i in range(3):
        (tmp_path / f"report_2026010{i}_000000.json").write_text("garbage", encoding="utf-8")
    records, skipped = load_reports(tmp_path)
    assert records == []
    assert len(skipped) == 3


# ── list_known_identities ─────────────────────────────────────────────────────
def test_list_known_identities_returns_sorted_distinct_normalized_urls(tmp_path):
    _write(tmp_path, "report_20260101_000000.json", _report("https://b.example.com/x"))
    _write(tmp_path, "report_20260102_000000.json", _report("https://a.example.com/x"))
    _write(tmp_path, "report_20260103_000000.json", _report("https://a.example.com/x?session=1"))
    assert list_known_identities(tmp_path) == ["https://a.example.com/x", "https://b.example.com/x"]
