"""Unit tests — engines/functional_outcome/regression.py (Regression
Intelligence Engine). Uses the real runner.execution_engine.VariantResult
(pure Python, no driver dependency) exactly like tests/unit/
test_execution_units.py does, and isolates storage via tmp_path so
nothing here touches the real baseline ledger."""
from __future__ import annotations

from runner.execution_engine import VariantResult

from engines.functional_outcome import baseline_store, regression
from engines.functional_outcome.confidence import DEFECT_CONFIRMED, NOT_EVALUABLE


class _FakeBlueprint:
    def __init__(self, url="https://example.com/configurator"):
        self.url = url


def _vr(variant, module, status, error=None):
    vr = VariantResult(variant, browser_id=1)
    vr.add_module(module, status, 1.0, [{"name": module, "status": status}], [], error)
    vr.finish(status)
    return vr


# ── _default_run_id (Step 6 regression fix) ─────────────────────────────────
def test_default_run_id_is_unique_across_rapid_successive_calls():
    """Found via Step 6 reporting tests: two report generations within
    the same wall-clock second used to collide on the exact same
    run_id — which made find_regressions()'s own exclude_run_id filter
    exclude the first run's just-written outcome from its own history
    lookup, silently producing 'no regression found'. Microsecond
    precision closes this for any realistic call pattern."""
    ids = {regression._default_run_id() for _ in range(50)}
    assert len(ids) == 50   # every call in a tight loop still produced a distinct id


def test_evaluate_with_default_run_id_still_detects_a_regression(tmp_path):
    """The real end-to-end case the bug hid: two evaluate() calls with no
    explicit run_id (exactly how reports/json_reporter.py calls it via
    engines.functional_outcome.report.build_section()), back to back,
    must still find the regression between them."""
    bp = _FakeBlueprint()
    regression.evaluate([_vr("GT+", "colors", "PASS")], blueprint=bp, store_dir=tmp_path)
    out = regression.evaluate([_vr("GT+", "colors", "FAIL")], blueprint=bp, store_dir=tmp_path)
    assert out["regressions_found"] == 1


# ── extract_outcomes ─────────────────────────────────────────────────────────
def test_extract_outcomes_skips_synthetic_rows():
    synthetic = VariantResult("VARIANT_COMPARE", browser_id=1, synthetic=True)
    synthetic.finish("SKIP")
    real = _vr("GT+", "colors", "PASS")
    outcomes = regression.extract_outcomes([synthetic, real], "https://x.example", "run1")
    assert len(outcomes) == 1
    assert outcomes[0].capability_kind == "colors"
    assert outcomes[0].variant == "GT+"


def test_extract_outcomes_never_raises_on_malformed_result():
    class _Broken:
        synthetic = False
        variant_name = property(lambda self: (_ for _ in ()).throw(RuntimeError("boom")))

    outcomes = regression.extract_outcomes([_Broken(), None], "https://x.example", "run1")
    assert outcomes == []


def test_extract_outcomes_confidence_from_status():
    vr = _vr("GT+", "colors", "FAIL")
    outcomes = regression.extract_outcomes([vr], "https://x.example", "run1")
    assert outcomes[0].status == "FAIL"
    assert outcomes[0].confidence == 1.0


# ── evaluate() — first run, no baseline yet ─────────────────────────────────
def test_first_run_has_no_regressions(tmp_path):
    results = [_vr("GT+", "colors", "PASS")]
    out = regression.evaluate(results, blueprint=_FakeBlueprint(), run_id="run1",
                              store_dir=tmp_path)
    assert out["evaluable"] is True
    assert out["regressions"] == []
    assert out["capabilities_tracked"] == 1
    # this run's outcome IS now persisted, becoming the baseline for next time
    history = baseline_store.load_history("https://example.com/configurator", "colors",
                                          store_dir=tmp_path)
    assert len(history) == 1


# ── evaluate() — second run compares against the first ──────────────────────
def test_pass_to_fail_is_confirmed_regression(tmp_path):
    bp = _FakeBlueprint()
    regression.evaluate([_vr("GT+", "colors", "PASS")], blueprint=bp, run_id="run1",
                        store_dir=tmp_path)
    out = regression.evaluate([_vr("GT+", "colors", "FAIL")], blueprint=bp, run_id="run2",
                              store_dir=tmp_path)
    assert out["regressions_found"] == 1
    finding = out["regressions"][0]
    assert finding["prior_status"] == "PASS"
    assert finding["current_status"] == "FAIL"
    assert finding["confidence_result"]["verdict"] == DEFECT_CONFIRMED


def test_stable_pass_produces_no_regression(tmp_path):
    bp = _FakeBlueprint()
    regression.evaluate([_vr("GT+", "colors", "PASS")], blueprint=bp, run_id="run1",
                        store_dir=tmp_path)
    out = regression.evaluate([_vr("GT+", "colors", "PASS")], blueprint=bp, run_id="run2",
                              store_dir=tmp_path)
    assert out["regressions_found"] == 0
    assert out["regressions"] == []


def test_capability_disappearing_is_soft_not_confirmed(tmp_path):
    bp = _FakeBlueprint()
    regression.evaluate([_vr("GT+", "colors", "PASS")], blueprint=bp, run_id="run1",
                        store_dir=tmp_path)
    out = regression.evaluate([_vr("GT+", "colors", "SKIP")], blueprint=bp, run_id="run2",
                              store_dir=tmp_path)
    # a single soft signal (weight 0.5) never confirms alone — reported,
    # but honestly as NOT_EVALUABLE, not an inflated confirmed regression
    assert out["regressions_found"] == 0
    assert len(out["regressions"]) == 1
    assert out["regressions"][0]["confidence_result"]["verdict"] == NOT_EVALUABLE


def test_different_variant_is_not_compared_against_each_other(tmp_path):
    bp = _FakeBlueprint()
    regression.evaluate([_vr("GT+", "colors", "PASS")], blueprint=bp, run_id="run1",
                        store_dir=tmp_path)
    # a DIFFERENT variant's first-ever "colors" outcome has no same-variant
    # baseline yet, even though "colors" has history under another variant
    out = regression.evaluate([_vr("LXI", "colors", "FAIL")], blueprint=bp, run_id="run2",
                              store_dir=tmp_path)
    assert out["regressions"] == []


# ── never-raises / graceful degradation ─────────────────────────────────────
def test_evaluate_without_blueprint_is_honestly_not_evaluable(tmp_path):
    out = regression.evaluate([_vr("GT+", "colors", "PASS")], blueprint=None,
                              store_dir=tmp_path)
    assert out["evaluable"] is False
    assert "site_url" in out["reason"]


def test_evaluate_never_raises_on_completely_malformed_input(tmp_path):
    out = regression.evaluate("not a list of results", blueprint=object(), store_dir=tmp_path)
    assert out["evaluable"] is False


# ── High Priority #2: single-read caching within one evaluate() call ────────
def test_find_regressions_reads_the_ledger_exactly_once_per_call(tmp_path, monkeypatch):
    """THE fix: regardless of how many outcomes are compared, the ledger
    must be read from disk exactly once per find_regressions() call —
    not once per outcome, which is what made this the "one genuinely
    expensive" cost this fix removes."""
    bp = _FakeBlueprint()
    # Seed a baseline for several capabilities so find_regressions() has
    # real history to look up for each of them below.
    regression.evaluate(
        [_vr("GT+", "colors", "PASS"), _vr("GT+", "environment", "PASS"),
         _vr("GT+", "interior", "PASS"), _vr("GT+", "doors", "PASS")],
        blueprint=bp, run_id="run1", store_dir=tmp_path,
    )

    calls = []
    real_load_all = baseline_store.load_all_records

    def spy_load_all(*args, **kwargs):
        calls.append((args, kwargs))
        return real_load_all(*args, **kwargs)

    monkeypatch.setattr(baseline_store, "load_all_records", spy_load_all)

    # 10 outcomes this time — regardless of the count, exactly one read.
    current = [_vr("GT+", "colors", "FAIL"), _vr("GT+", "environment", "PASS"),
               _vr("GT+", "interior", "PASS"), _vr("GT+", "doors", "PASS")] + [
        _vr("GT+", f"extra{i}", "PASS") for i in range(6)
    ]
    out = regression.evaluate(current, blueprint=bp, run_id="run2", store_dir=tmp_path)

    assert len(calls) == 1, f"expected exactly 1 ledger read, got {len(calls)}"
    # And the result is unaffected by the caching change — still finds the
    # real regression among the 10 outcomes.
    assert out["regressions_found"] == 1
    assert out["regressions"][0]["capability_kind"] == "colors"


def test_find_regressions_result_unaffected_by_caching_change(tmp_path):
    """End-to-end equivalence: the SAME sequence of evaluate() calls
    produces the SAME regressions, prior_status/current_status, and
    confidence verdicts as before this change — the caching is provably
    invisible from the caller's side.

    Deliberately single-variant: find_regressions()'s own load_history()
    call uses limit=1 BEFORE filtering by variant (see its own "Same-
    variant history only" comment) — with two variants sharing a
    capability_kind, whichever variant's record happens to be most
    recent overall can win that limit=1 slot even when it's the wrong
    variant, silently dropping the other variant's real regression. That
    is a pre-existing characteristic of find_regressions() (confirmed
    identical on the unmodified pre-caching code — not something this
    change touches or is meant to fix), so it's avoided here rather than
    exercised, to keep this test scoped to what it actually verifies."""
    bp = _FakeBlueprint()
    regression.evaluate(
        [_vr("GT+", "colors", "PASS"), _vr("GT+", "environment", "SKIP")],
        blueprint=bp, run_id="run1", store_dir=tmp_path,
    )
    out = regression.evaluate(
        [_vr("GT+", "colors", "FAIL"), _vr("GT+", "environment", "PASS")],
        blueprint=bp, run_id="run2", store_dir=tmp_path,
    )
    by_kind = {f["capability_kind"]: f for f in out["regressions"]}
    assert by_kind["colors"]["prior_status"] == "PASS"
    assert by_kind["colors"]["current_status"] == "FAIL"
    assert by_kind["colors"]["confidence_result"]["verdict"] == DEFECT_CONFIRMED
    # environment SKIP -> PASS is not a regression shape at all (only
    # PASS -> FAIL/ERROR/SKIP is), so it must not appear here.
    assert "environment" not in by_kind
