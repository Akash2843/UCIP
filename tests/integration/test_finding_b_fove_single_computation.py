"""Regression test for Finding B (docs/FINAL_REPORTING_INTEGRATION_
PROPOSAL.md §0). Before Phase 6, `fove_report.build_section()` was called
2-3x per run (once each inside html_reporter.py, json_reporter.py, and
gui/app.py's own explicit block) — each call generates its own fresh
`run_id` and excludes only that id from its "most recent prior" lookup, so
a SECOND call within the same run would see the FIRST call's own
just-written row as "the prior run" instead of the true previous run.

This test proves both halves directly against the real FOVE engine (no
mocking): the bug is real when build_section() is called more than once
per run (reproducing the exact old multi-reporter pattern), and Phase 6's
fix — call it exactly once per run, per gui/app.py's/launcher.py's own
_compute_report_sections() — does not exhibit it.
"""
from __future__ import annotations

from discovery.blueprint import WebsiteBlueprint
from engines.functional_outcome import baseline_store
from engines.functional_outcome import report as fove_report


def _pass_result(variant="SIGMA"):
    from runner.execution_engine import VariantResult
    vr = VariantResult(variant, browser_id=1)
    vr.add_module("doors", "PASS", 0.5, [{"name": "on", "status": "PASS"}], [])
    vr.finish("PASS")
    return vr


def _fail_result(variant="SIGMA"):
    from runner.execution_engine import VariantResult
    vr = VariantResult(variant, browser_id=1)
    vr.add_module("doors", "FAIL", 0.5, [{"name": "on", "status": "FAIL"}], [])
    vr.finish("FAIL")
    return vr


def _bp():
    return WebsiteBlueprint(url="https://example.com/finding-b", title="Example")


def test_old_multicall_pattern_masks_a_real_regression(tmp_path, monkeypatch):
    """Reproduces the pre-Phase-6 bug directly: seed run 1 (PASS), then
    call build_section() TWICE for run 2 (FAIL) -- simulating the old
    html_reporter.py-then-json_reporter.py double call within one run. The
    SECOND call incorrectly sees the FIRST call's own just-written
    duplicate as "the prior run" and therefore does NOT report the real
    PASS-to-FAIL regression -- proving the bug was real, not hypothetical."""
    monkeypatch.setattr(baseline_store, "_default_store_dir", lambda: tmp_path)
    bp = _bp()

    fove_report.build_section([_pass_result()], blueprint=bp)  # run 1 (seed)

    fove_report.build_section([_fail_result()], blueprint=bp)          # run 2, call #1 (e.g. html_reporter's own, pre-Phase-6)
    second_call = fove_report.build_section([_fail_result()], blueprint=bp)  # run 2, call #2 (e.g. json_reporter's own, pre-Phase-6)

    ri = second_call["regression_intelligence"]
    # The second call's "prior" is the first call's own just-written FAIL
    # row (same run), not run 1's PASS row -- FAIL-vs-FAIL looks like no
    # change, silently masking the real PASS-to-FAIL regression.
    assert ri["evaluable"] is True
    assert ri["regressions_found"] == 0


def test_single_call_per_run_correctly_finds_the_true_prior_run(tmp_path, monkeypatch):
    """Phase 6's fix: build_section() called exactly ONCE per run (the
    contract every entry point's _compute_report_sections() now follows)
    correctly detects the same PASS-to-FAIL regression the test above
    proved gets masked by a second same-run call."""
    monkeypatch.setattr(baseline_store, "_default_store_dir", lambda: tmp_path)
    bp = _bp()

    fove_report.build_section([_pass_result()], blueprint=bp)  # run 1

    run_2_section = fove_report.build_section([_fail_result()], blueprint=bp)  # run 2 -- ONE call only

    ri = run_2_section["regression_intelligence"]
    assert ri["evaluable"] is True
    assert ri["regressions_found"] == 1
    reg = ri["regressions"][0]
    assert reg["prior_status"] == "PASS" and reg["current_status"] == "FAIL"
    assert reg["confidence_result"]["verdict"] == "defect_confirmed"
