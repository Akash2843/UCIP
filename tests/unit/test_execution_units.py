"""Unit tests — ExecutionEngine pure helpers, VariantResult, and
ParallelRunner chunking (Execution layer units)."""
import inspect

from discovery.blueprint import Component
from discovery.capability_engine import PlanStep
from runner.execution_engine import (
    IMPLICIT_CHUNK,
    IMPLICIT_FALLBACK_NAME,
    ExecutionEngine,
    VariantResult,
)
from runner.parallel_runner import ParallelRunner
from config.settings import Settings

from tests.conftest import FakeDriver, FakeLogger


# ── ExecutionEngine.run() context (Step 2 — plan plumbing) ──────────────────
# run() drives a full browser session (launch, discovery, the per-variant
# loop) and has no seam to call in isolation without a real WebDriver — the
# same "browser-bound, requires a real Chrome session" carve-out Phase 0
# already applied to this method. A source guard (the same pattern already
# used for e.g. the launch-page manufacturer-selector check) verifies the
# one-line addition directly instead of skipping coverage entirely.
def test_run_context_carries_the_execution_plan():
    src = inspect.getsource(ExecutionEngine.run)
    assert '"plan": plan' in src, (
        "context dict must carry the resolved ExecutionPlan so "
        "ValidationPlugin.expected_outcomes_for() can resolve a component's "
        "declared Expected Outcomes — see plugins/base.py"
    )


# ── Universal Discovery Increment 2b: discovery_only structural gate ────────
# Same "no seam to call in isolation without a real WebDriver" carve-out as
# the plan-plumbing test above — verified at the source level instead.
def test_understand_signature_defaults_discovery_only_true():
    params = inspect.signature(ExecutionEngine.understand).parameters
    assert "discovery_only" in params
    assert params["discovery_only"].default is True, (
        "understand()'s discovery_only must default to True so every "
        "existing direct caller keeps today's exact behavior (no "
        "generic-capability confirmation clicks) without passing anything new"
    )


def test_run_passes_discovery_only_false_to_understand():
    src = inspect.getsource(ExecutionEngine.run)
    assert "discovery_only=False" in src, (
        "run() must explicitly pass discovery_only=False to its own "
        "understand() call — run() always proceeds into full per-variant "
        "interaction, so its discovery pass is not a discovery-only session "
        "the way a direct understand() call is"
    )


# ── VariantResult ────────────────────────────────────────────────────────────
def test_variant_result_lifecycle_and_dict():
    vr = VariantResult("SIGMA", browser_id=2)
    vr.add_module("colors", "PASS", 1.234, [{"name": "c1", "status": "PASS"}],
                  ["js err"])
    vr.add_module("doors", "FAIL", 0.5, [], ["js err 2"], error="boom")
    vr.finish("FAIL", "one module failed")

    d = vr.to_dict()
    assert d["variant"] == "SIGMA"
    assert d["browser_id"] == 2
    assert d["synthetic"] is False          # default: a real variant row
    assert d["status"] == "FAIL"
    assert d["js_errors"] == ["js err", "js err 2"]   # aggregated
    assert d["modules"]["colors"]["duration_s"] == 1.234
    assert d["modules"]["doors"]["error"] == "boom"
    assert vr.duration_seconds >= 0


def test_variant_result_synthetic_flag():
    vr = VariantResult("VARIANT_COMPARE", browser_id=1, synthetic=True)
    vr.finish("SKIP")
    assert vr.synthetic is True
    assert vr.to_dict()["synthetic"] is True


def test_variant_result_unfinished_duration_is_zero():
    assert VariantResult("X").duration_seconds == 0.0


# ── High Priority #3 (2026-08): extraction is a true re-export/delegation,
# not a duplicate definition — these fail if a future edit accidentally
# forks VariantResult into two classes, or re-inlines the extracted logic
# back into the orchestrator instead of calling out to it. ──────────────────
def test_variant_result_is_the_same_class_object_as_the_extracted_module():
    from runner.variant_result import VariantResult as ExtractedVariantResult
    assert VariantResult is ExtractedVariantResult


def test_maybe_refresh_runtime_api_delegates_to_late_refresh_probe():
    src = inspect.getsource(ExecutionEngine._maybe_refresh_runtime_api)
    assert "late_refresh.probe(" in src, (
        "the detect+enumerate probe must live in discovery.runtime_api."
        "late_refresh (High Priority #3) — this method should only keep "
        "the short-circuit check and the atomic publish"
    )
    assert "detector.detect(" not in src, (
        "detection logic re-inlined into the orchestrator — should be "
        "delegated to discovery.runtime_api.late_refresh.probe() instead"
    )


def test_save_failure_artifacts_delegates_to_diagnostics_module():
    src = inspect.getsource(ExecutionEngine._save_failure_artifacts)
    assert "failure_artifacts.save(" in src, (
        "on-failure DOM/console capture must live in diagnostics."
        "failure_artifacts (High Priority #3) — this method should be a "
        "thin delegating wrapper"
    )
    assert "dom_snapshot_on_failure" not in src, (
        "failure-artifact I/O re-inlined into the orchestrator — should "
        "be delegated to diagnostics.failure_artifacts.save() instead"
    )


# ── _normalise_result ────────────────────────────────────────────────────────
class _WithToDict:
    def to_dict(self):
        return {"name": "n", "status": "PASS"}


class _WithStatus:
    status = "SKIP"


def test_normalise_none_and_bool():
    n = ExecutionEngine._normalise_result
    assert n(None) == []
    assert n(True) == [{"status": "PASS"}]
    assert n(False) == [{"status": "FAIL"}]


def test_normalise_list_shapes():
    n = ExecutionEngine._normalise_result
    out = n([{"name": "a", "status": "PASS"}, _WithToDict(), "PASS"])
    assert out[0] == {"name": "a", "status": "PASS"}
    assert out[1] == {"name": "n", "status": "PASS"}
    assert out[2] == {"status": "PASS"}


def test_normalise_dict_of_checkresults():
    n = ExecutionEngine._normalise_result
    out = n({"DOORS": _WithStatus(), "LIGHTS": "PASS"})
    assert {"name": "DOORS", "status": "SKIP"} in out
    assert {"name": "LIGHTS", "status": "PASS"} in out


def test_normalise_dict_of_bools_maps_to_pass_fail():
    # ToggleMixin.validate_toggle returns {"on": bool, "off": bool} — a bare
    # bool has no .status, so the dict branch must map it to PASS/FAIL
    # explicitly instead of falling through to str(v) ("True"/"False"),
    # which the caller's FAIL-upgrade check can never match.
    n = ExecutionEngine._normalise_result
    out = n({"on": True, "off": False})
    assert {"name": "on", "status": "PASS"} in out
    assert {"name": "off", "status": "FAIL"} in out


def test_normalise_scalar_fallback():
    assert ExecutionEngine._normalise_result(42) == [{"status": "42"}]


def test_normalise_nested_dict_all_true_maps_to_pass():
    # AccessoriesPage.validate_all()'s shape: {item_name: {field: value}}.
    # Production Freeze audit Finding 1 — previously str(v) stringified the
    # whole nested dict, so this never matched "PASS"/"FAIL" either way.
    n = ExecutionEngine._normalise_result
    out = n({"Roof Rail": {"price": "₹2,500", "add": True, "remove": True,
                            "thumbnail": True, "thumbnail_reason": ""}})
    assert out == [{"name": "Roof Rail", "status": "PASS"}]


def test_normalise_nested_dict_any_false_maps_to_fail():
    n = ExecutionEngine._normalise_result
    out = n({"Roof Rail": {"price": "₹2,500", "add": False, "remove": True,
                            "thumbnail": True}})
    assert out == [{"name": "Roof Rail", "status": "FAIL"}]
    # This is exactly what lets the caller's FAIL-upgrade check
    # (if "FAIL" in check_statuses) finally see an accessory failure.
    assert "FAIL" in {c["status"] for c in out}


def test_normalise_nested_dict_with_no_bool_fields_falls_back_to_repr():
    # Nothing to judge a verdict from -- stays inert (never "PASS"/"FAIL"),
    # rather than guessing.
    n = ExecutionEngine._normalise_result
    out = n({"X": {"price": "₹100", "note": "no bool signal here"}})
    assert out[0]["status"] not in ("PASS", "FAIL")


# ── _resolve_target_variants (Phase 1: DEFAULT_VARIANT eliminated) ───────────
_resolve = ExecutionEngine._resolve_target_variants


def test_resolve_discovered_without_restriction():
    assert _resolve(["A", "B"], None, "Title") == (["A", "B"], False)


def test_resolve_restricts_to_chunk_in_discovery_order():
    names, implicit = _resolve(["A", "B", "C"], ["C", "A"], "Title")
    assert names == ["A", "C"] and implicit is False


def test_resolve_disjoint_chunk_falls_back_to_chunk():
    # Names didn't line up (re-render changed formatting) — run the chunk
    # as given rather than silently running zero variants.
    names, implicit = _resolve(["A", "B"], ["X"], "Title")
    assert names == ["X"] and implicit is False


def test_resolve_no_variants_uses_page_title_implicitly():
    names, implicit = _resolve([], None, "  MG Majestor Visualizer  ")
    assert names == ["MG Majestor Visualizer"] and implicit is True


def test_resolve_no_variants_no_title_uses_honest_fallback_name():
    names, implicit = _resolve([], None, "")
    assert names == [IMPLICIT_FALLBACK_NAME] and implicit is True
    assert "DEFAULT_VARIANT" not in names


def test_resolve_ignores_implicit_chunk_placeholder():
    # A pool-sizing placeholder must never become a variant name…
    names, implicit = _resolve([], [IMPLICIT_CHUNK], "Site Title")
    assert names == ["Site Title"] and implicit is True
    # …and must not restrict a worker that DID discover real variants.
    names, implicit = _resolve(["A", "B"], [IMPLICIT_CHUNK], "Site Title")
    assert names == ["A", "B"] and implicit is False


# ── _run_once_per_run_steps (stop-skip must be logged, not silent) ──────────
def _fake_plan(kind="compare"):
    class _Plan:
        steps = [PlanStep(kind=kind,
                          component=Component(kind=kind, source="adapter"),
                          plugin_name=kind, frequency="once_per_run")]
    return _Plan()


def _engine():
    eng = ExecutionEngine(FakeDriver(), FakeLogger())
    eng._logger = FakeLogger()
    return eng


def test_stop_before_once_per_run_step_yields_explicit_skip():
    """THE fix: a stop request must produce a visible SKIP result and a
    logged reason — never silently vanish from results/logs."""
    engine = _engine()
    engine._stop_event.set()   # simulate a stop requested before compare

    results = engine._run_once_per_run_steps(_fake_plan("compare"), {})

    assert len(results) == 1
    vr = results[0]
    assert vr.variant_name == "VARIANT_COMPARE"
    assert vr.synthetic is True
    assert vr.status == "SKIP"
    assert vr.modules["compare"]["status"] == "SKIP"
    assert "stopped before this step was reached" in vr.modules["compare"]["error"]
    assert any("COMPARE not run" in m for m in engine._logger.messages("WARNING"))


def test_no_stop_runs_the_once_per_run_step_normally(monkeypatch):
    engine = _engine()
    called = {}

    def fake_run_once_step(step, context):
        called["kind"] = step.kind
        vr = VariantResult(f"VARIANT_{step.kind.upper()}", 1, synthetic=True)
        vr.finish("PASS")
        return vr

    monkeypatch.setattr(engine, "_run_once_step", fake_run_once_step)
    results = engine._run_once_per_run_steps(_fake_plan("compare"), {})

    assert called["kind"] == "compare"
    assert len(results) == 1 and results[0].status == "PASS"


def test_per_variant_steps_are_never_touched_by_the_once_per_run_loop():
    engine = _engine()

    class _Plan:
        steps = [PlanStep(kind="colors",
                          component=Component(kind="colors", source="pattern"),
                          plugin_name="colors", frequency="per_variant")]

    assert engine._run_once_per_run_steps(_Plan(), {}) == []


# ── _run_module status aggregation (Finding 5) ───────────────────────────────
# Exercises the real ExecutionEngine._run_module() end to end, not a
# hand-built VariantResult — the gap that let Finding 5 go unnoticed for the
# whole campaign was that no existing test actually drove this method with a
# WARNING-shaped check list; every prior WARNING test (tests/integration/
# test_reporting.py) started from a VariantResult already built by hand.
def test_run_module_upgrades_to_warning_when_only_a_warning_check_is_present():
    """THE Finding-5 fix: a WARNING-only check (plugins/base.py
    fold_reconciliation()'s exact shape) must reach
    vr.modules[...]["status"] as WARNING, not be silently capped at PASS
    the way only-FAIL used to allow."""
    engine = _engine()
    vr = VariantResult("SIGMA", browser_id=1)

    def fn():
        return [
            {"name": "on", "status": "PASS"},
            {"name": "off", "status": "PASS"},
            {"name": "doors FUNCTIONAL OUTCOME", "status": "WARNING",
             "reason": "FOVE observed a specific, unconfirmed discrepancy"},
        ]

    engine._run_module(vr, "doors", fn)

    assert vr.modules["doors"]["status"] == "WARNING"


def test_run_module_fail_still_outranks_warning():
    engine = _engine()
    vr = VariantResult("SIGMA", browser_id=1)

    def fn():
        return [
            {"name": "on", "status": "FAIL"},
            {"name": "doors FUNCTIONAL OUTCOME", "status": "WARNING"},
        ]

    engine._run_module(vr, "doors", fn)

    assert vr.modules["doors"]["status"] == "FAIL"


def test_run_module_logs_warning_not_fail_for_warning_status():
    """Finding 6: the console text (not just vr.modules[...]['status'])
    must reflect WARNING — a WARNING-status module must not fall through
    to fail()'s FAIL text the way the previous binary PASS/FAIL log-level
    choice forced it to."""
    engine = _engine()
    vr = VariantResult("SIGMA", browser_id=1)

    def fn():
        return [
            {"name": "on", "status": "PASS"},
            {"name": "doors FUNCTIONAL OUTCOME", "status": "WARNING"},
        ]

    engine._run_module(vr, "doors", fn)

    finished = [(lvl, m) for lvl, m in engine._logger.records if "DOORS finished" in m]
    assert finished, "expected a 'finished' log line"
    lvl, msg = finished[-1]
    assert lvl == "CHECK_WARNING"
    assert "WARNING" in msg and "⚠" in msg
    assert not msg.startswith("FAIL")


def test_run_module_all_pass_checks_stay_pass():
    """Regression guard: the FAIL/WARNING upgrade must never fire when
    nothing in the checks list warrants it — byte-identical to pre-fix
    behavior for the overwhelming majority of modules that never touch
    FOVE reconciliation."""
    engine = _engine()
    vr = VariantResult("SIGMA", browser_id=1)

    def fn():
        return [{"name": "on", "status": "PASS"}, {"name": "off", "status": "PASS"}]

    engine._run_module(vr, "doors", fn)

    assert vr.modules["doors"]["status"] == "PASS"


# ── ParallelRunner._split ────────────────────────────────────────────────────
def test_split_even_and_uneven():
    assert ParallelRunner._split(list("ABCDEF"), 2) == [["A", "B", "C"], ["D", "E", "F"]]
    assert ParallelRunner._split(list("ABCDE"), 2) == [["A", "B", "C"], ["D", "E"]]


def test_split_more_workers_than_items_drops_empty_chunks():
    chunks = ParallelRunner._split(["A", "B"], 4)
    assert chunks == [["A"], ["B"]]


def test_split_edge_cases():
    assert ParallelRunner._split([], 4) == []
    assert ParallelRunner._split(["A", "B"], 1) == [["A", "B"]]
    assert ParallelRunner._split(["A"], 0) == [["A"]]
    # Union of chunks always equals input, order preserved
    items = list(range(11))
    chunks = ParallelRunner._split(items, 3)
    assert [x for c in chunks for x in c] == items


# ── ParallelRunner max_workers ceiling (config cleanup, 2026) ───────────────
# execution.max_workers was previously defined in config.json/Settings/the
# GUI but never read by any runner — ParallelRunner's actual thread-pool
# size came solely from parallel_browsers, with no enforced upper bound.
# These tests prove the ceiling is now real, using Settings' own in-memory
# set()/restore pattern (never save()) already used across this suite.
def _cfg_snapshot():
    c = Settings()
    return c, c.get("execution.max_workers")


def test_max_workers_clamps_requested_browser_count():
    cfg, saved = _cfg_snapshot()
    cfg.set("execution.max_workers", 2)
    try:
        runner = ParallelRunner(FakeLogger(), browser_count=5, settings=cfg)
        assert runner._n == 2
    finally:
        cfg.set("execution.max_workers", saved)


def test_max_workers_does_not_raise_requested_count_below_ceiling():
    cfg, saved = _cfg_snapshot()
    cfg.set("execution.max_workers", 4)
    try:
        runner = ParallelRunner(FakeLogger(), browser_count=2, settings=cfg)
        assert runner._n == 2
    finally:
        cfg.set("execution.max_workers", saved)


def test_max_workers_floors_at_one_even_if_misconfigured():
    cfg, saved = _cfg_snapshot()
    cfg.set("execution.max_workers", 0)
    try:
        runner = ParallelRunner(FakeLogger(), browser_count=3, settings=cfg)
        assert runner._n == 1
    finally:
        cfg.set("execution.max_workers", saved)
