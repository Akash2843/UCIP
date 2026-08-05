"""Unit tests — universal Module Exit Cleanup (UI State Restore).

`ExecutionEngine._run_module` is the single choke point every module
execution passes through (both the per-variant loop and the once-per-run
loop funnel into it — see `_run_variant`/`_run_once_step`). These tests
verify it now marks a clean-state baseline before a module runs and,
whatever the module did (opened a panel, failed, raised), verifies the UI
was restored before control returns — using only the generic, structural
`discovery/overlay_guard` primitives already exercised in
test_live_regression_fixes.py. No module-specific (Help/Accessories/...)
logic is involved anywhere in this file or in the code under test.
"""
import pytest

from discovery import overlay_guard
from runner.execution_engine import ExecutionEngine, VariantResult

from tests.conftest import FakePlaywrightPage, FakeLogger


class _PanelWorld:
    """Simulates a module that opens a small panel (not a full-viewport
    blocker — the case `overlay_guard.clear_blockers` alone never catches)
    and, depending on `dismissible`, either lets it be closed by the
    universal close-control conventions or not at all."""

    def __init__(self, dismissible: bool = True):
        self.dismissible = dismissible
        self.panel_open = False
        self.mark_calls = 0
        self.dismiss_attempts = 0

    def open_panel(self) -> None:
        self.panel_open = True

    def router(self, script, arg=None):
        if "__UCIP_OVERLAY_DETECT__" in script:
            return None  # never a full-viewport blocker in this scenario
        if "__UCIP_MARK_VISIBLE__" in script:
            self.mark_calls += 1
            return True
        if "__UCIP_COUNT_NEW_VISIBLE__" in script:
            return 1 if self.panel_open else 0
        if "__UCIP_DISMISS_NEW_PANEL__" in script:
            self.dismiss_attempts += 1
            if self.dismissible:
                self.panel_open = False
                return "close-control"
            return {"tag": "DIV", "class": "help-panel"}
        if "__UCIP_OVERLAY_DISMISS__" in script:
            return None
        return None


class _InFlowMarkerWorld:
    """Simulates a module whose successful, permanent result is ordinary
    in-flow DOM (a selected-color checkmark, a toggled-state icon, an
    active card indicator) — NOT a floating panel. THE regression this
    guards: __UCIP_COUNT_NEW_VISIBLE__ must never count this as dirty,
    since it has no fixed/absolute-positioned ancestor at all — the same
    structural signal _PanelWorld's genuine panel scenarios rely on (see
    discovery/overlay_guard.py's _COUNT_NEW_VISIBLE_JS)."""

    def __init__(self):
        self.marker_left = False
        self.dismiss_attempts = 0

    def leave_marker(self) -> None:
        self.marker_left = True

    def router(self, script, arg=None):
        if "__UCIP_OVERLAY_DETECT__" in script:
            return None
        if "__UCIP_MARK_VISIBLE__" in script:
            return True
        if "__UCIP_COUNT_NEW_VISIBLE__" in script:
            # An in-flow marker is never floating, so it is never counted
            # — regardless of self.marker_left.
            return 0
        if "__UCIP_DISMISS_NEW_PANEL__" in script:
            self.dismiss_attempts += 1
            return None
        return None


def _engine(driver, logger):
    eng = ExecutionEngine(driver, logger)
    eng._logger = logger
    return eng


@pytest.fixture(autouse=True)
def _no_real_sleep(monkeypatch):
    # confirm_ui_clean polls the real DOM, never a blind sleep — but its
    # poll interval is still a real time.sleep() call between checks.
    # Neutralise it so these tests run in milliseconds, exactly like the
    # existing overlay_guard preloader tests do.
    monkeypatch.setattr(overlay_guard.time, "sleep", lambda s: None)


def test_baseline_is_marked_before_the_module_runs():
    world = _PanelWorld()
    driver = FakePlaywrightPage(script_router=world.router)
    engine = _engine(driver, FakeLogger())
    vr = VariantResult("ALPHA", browser_id=1)

    def fn():
        assert world.mark_calls == 1  # baseline already captured by now
        return True

    engine._run_module(vr, "help", fn, step=(1, 1))
    assert world.mark_calls == 1


def test_exit_cleanup_closes_a_panel_the_module_left_open():
    world = _PanelWorld(dismissible=True)
    driver = FakePlaywrightPage(script_router=world.router)
    logger = FakeLogger()
    engine = _engine(driver, logger)
    vr = VariantResult("ALPHA", browser_id=1)

    def fn():
        world.open_panel()   # module opens something and never closes it
        return True

    engine._run_module(vr, "help", fn, step=(1, 1))

    assert world.panel_open is False               # cleanup closed it
    assert world.dismiss_attempts >= 1
    assert vr.modules["help"]["status"] == "PASS"   # module's own result untouched
    assert not any("modified state" in m for m in logger.messages("WARNING"))


def test_next_module_starts_clean_after_previous_module_left_a_panel_open():
    """End-to-end shape of the reported bug: module A (e.g. Help) leaves a
    panel open; module B (e.g. Accessories) must not run behind it."""
    world = _PanelWorld(dismissible=True)
    driver = FakePlaywrightPage(script_router=world.router)
    logger = FakeLogger()
    engine = _engine(driver, logger)
    vr = VariantResult("ALPHA", browser_id=1)

    def module_a():
        world.open_panel()
        return True

    seen_dirty_at_start = {}

    def module_b():
        seen_dirty_at_start["panel_open"] = world.panel_open
        return True

    engine._run_module(vr, "help", module_a, step=(1, 2))
    engine._run_module(vr, "accessories", module_b, step=(2, 2))

    assert seen_dirty_at_start["panel_open"] is False


def test_exit_cleanup_warns_with_module_name_when_panel_cannot_be_dismissed(monkeypatch):
    # Fast-forward confirm_ui_clean's deadline instead of waiting out its
    # real 4s timeout.
    clock = {"t": 0.0}

    def fake_monotonic():
        clock["t"] += 2.0
        return clock["t"]

    monkeypatch.setattr(overlay_guard.time, "monotonic", fake_monotonic)

    world = _PanelWorld(dismissible=False)
    driver = FakePlaywrightPage(script_router=world.router)
    logger = FakeLogger()
    engine = _engine(driver, logger)
    vr = VariantResult("ALPHA", browser_id=1)

    def fn():
        world.open_panel()
        return True

    engine._run_module(vr, "help", fn, step=(1, 1))

    warnings = logger.messages("WARNING")
    assert any("HELP" in m and "modified state" in m for m in warnings)
    # The module's own checks still ran and were recorded — cleanup failure
    # is reported, never silently swallowed, but doesn't fabricate a result.
    assert vr.modules["help"]["status"] == "PASS"


def test_exit_cleanup_still_runs_when_the_module_raises_and_is_not_swallowed():
    world = _PanelWorld(dismissible=True)
    driver = FakePlaywrightPage(script_router=world.router)
    logger = FakeLogger()
    engine = _engine(driver, logger)
    engine._cfg.set("on_failure.continue_on_failure", False)
    vr = VariantResult("ALPHA", browser_id=1)

    def fn():
        world.open_panel()
        raise RuntimeError("boom")

    try:
        with pytest.raises(RuntimeError):
            engine._run_module(vr, "help", fn, step=(1, 1))
        # Cleanup ran in `finally` before the exception propagated.
        assert world.panel_open is False
        assert world.dismiss_attempts >= 1
    finally:
        engine._cfg.set("on_failure.continue_on_failure", True)


# ── Medium (2026-08): missing module entry / duplicate artifact save ────────
def test_module_entry_is_recorded_even_when_continue_on_failure_aborts():
    """THE first half of the fix: the normal post-try/finally
    vr.add_module() call is never reached once _run_module() re-raises to
    abort the run (continue_on_failure=False) -- the failed module must
    still get an entry in vr.modules, not be silently missing even though
    it's exactly what caused the variant's overall FAIL."""
    world = _PanelWorld(dismissible=True)
    driver = FakePlaywrightPage(script_router=world.router)
    logger = FakeLogger()
    engine = _engine(driver, logger)
    engine._cfg.set("on_failure.continue_on_failure", False)
    vr = VariantResult("ALPHA", browser_id=1)

    def fn():
        raise RuntimeError("boom")

    try:
        with pytest.raises(RuntimeError):
            engine._run_module(vr, "help", fn, step=(1, 1))

        assert "help" in vr.modules
        assert vr.modules["help"]["status"] == "FAIL"
        assert vr.modules["help"]["error"] == "boom"
        assert vr.modules["help"]["checks"] == []
    finally:
        engine._cfg.set("on_failure.continue_on_failure", True)


def test_run_module_marks_vr_so_the_outer_handler_can_skip_a_duplicate_save():
    """THE second half of the fix: _run_module() must mark vr so that
    run()'s own outer per-variant exception handler (which this re-raise
    propagates into) knows this failure already got its own artifact
    save, and doesn't capture the identical failure again."""
    world = _PanelWorld(dismissible=True)
    driver = FakePlaywrightPage(script_router=world.router)
    logger = FakeLogger()
    engine = _engine(driver, logger)
    engine._cfg.set("on_failure.continue_on_failure", False)
    vr = VariantResult("ALPHA", browser_id=1)

    save_calls = []
    engine._save_failure_artifacts = lambda variant, module, exc: save_calls.append((variant, module))

    def fn():
        raise RuntimeError("boom")

    try:
        assert not getattr(vr, "_module_failure_artifacts_saved", False)
        with pytest.raises(RuntimeError):
            engine._run_module(vr, "help", fn, step=(1, 1))

        # _run_module() itself saved exactly once, under the real module name.
        assert save_calls == [("ALPHA", "help")]
        # ...and left the marker run()'s outer handler checks before saving again.
        assert vr._module_failure_artifacts_saved is True
    finally:
        engine._cfg.set("on_failure.continue_on_failure", True)


def test_continue_on_failure_true_never_sets_the_duplicate_save_marker():
    """Backward compatibility: the default, common case (continue_on_
    failure=True, no re-raise at all) must be completely unaffected --
    no marker, module entry recorded exactly as it always was."""
    world = _PanelWorld(dismissible=True)
    driver = FakePlaywrightPage(script_router=world.router)
    logger = FakeLogger()
    engine = _engine(driver, logger)   # default continue_on_failure=True
    vr = VariantResult("ALPHA", browser_id=1)

    def fn():
        raise RuntimeError("boom")

    engine._run_module(vr, "help", fn, step=(1, 1))   # must not raise

    assert vr.modules["help"]["status"] == "FAIL"
    assert not hasattr(vr, "_module_failure_artifacts_saved")


def test_run_saves_failure_artifacts_exactly_once_end_to_end(monkeypatch):
    """End-to-end proof through the REAL ExecutionEngine.run(): a plugin
    failure with continue_on_failure=False must save its failure
    artifacts exactly ONCE across the whole call -- not once from
    _run_module() and again from run()'s own outer per-variant exception
    handler -- and the failed module must still appear in the returned
    VariantResult.modules."""
    monkeypatch.setattr("utils.waits.time.sleep", lambda s: None)

    from discovery.blueprint import Component, WebsiteBlueprint
    from plugins.base import ValidationPlugin
    from plugins.registry import PluginRegistry

    kind = "_test_dup_artifact_probe"

    class _BoomPlugin(ValidationPlugin):
        kinds = [kind]
        name = "test_dup_artifact_probe"

        def run(self, driver, logger, component, variant="", context=None):
            raise RuntimeError("boom")

    PluginRegistry.register(_BoomPlugin)
    try:
        def _overlay_router(script, arg=None):
            if "__UCIP_OVERLAY_DETECT__" in script:
                return None
            if "__UCIP_MARK_VISIBLE__" in script:
                return True
            if "__UCIP_COUNT_NEW_VISIBLE__" in script:
                return 0
            if "__UCIP_DISMISS_NEW_PANEL__" in script:
                return None
            if "__UCIP_OVERLAY_DISMISS__" in script:
                return None
            # precondition_gate.check()'s SmartWait.for_react_settle() sends
            # an unmarked plain script (DOM node count under "body") and
            # busy-waits on REAL wall-clock time until 3 consecutive stable
            # (equal, positive) reads -- neutralizing time.sleep alone
            # doesn't help, since its loop condition is time.time() <
            # deadline, not a sleep-call count. A constant positive int
            # here satisfies that check on the very first poll.
            return 5

        driver = FakePlaywrightPage(script_router=_overlay_router)
        logger = FakeLogger()
        engine = _engine(driver, logger)
        engine._cfg.set("on_failure.continue_on_failure", False)

        blueprint = WebsiteBlueprint(
            url="https://example.com/configurator", title="Example",
            variants=["V1"],
            components=[Component(kind=kind, source="pattern", confidence=1.0, label="PROBE")],
        )
        monkeypatch.setattr(
            ExecutionEngine, "understand",
            lambda self, url=None, scout_blueprint=None, discovery_only=True: (blueprint, object()),
        )

        save_calls = []
        monkeypatch.setattr(
            ExecutionEngine, "_save_failure_artifacts",
            lambda self, variant, module, exc: save_calls.append((variant, module)),
        )

        try:
            results = engine.run("https://example.com/configurator")

            assert len(save_calls) == 1
            assert save_calls[0] == ("V1", kind)

            assert len(results) == 1
            vr = results[0]
            assert vr.status == "FAIL"
            assert kind in vr.modules
            assert vr.modules[kind]["status"] == "FAIL"
        finally:
            engine._cfg.set("on_failure.continue_on_failure", True)
    finally:
        PluginRegistry._plugins = [p for p in PluginRegistry._plugins if kind not in p.kinds]


def test_ordinary_successful_state_change_is_not_treated_as_a_stuck_panel():
    """THE production false-positive: colors/environment/toggle modules
    leave real, permanent, in-flow DOM behind on success (a selected
    checkmark, an active-state class) — this must never be mistaken for
    a leftover panel, never trigger a dismiss attempt, and never log the
    "modified state" warning the way a genuine stuck panel does."""
    world = _InFlowMarkerWorld()
    driver = FakePlaywrightPage(script_router=world.router)
    logger = FakeLogger()
    engine = _engine(driver, logger)
    vr = VariantResult("ALPHA", browser_id=1)

    def fn():
        world.leave_marker()
        return True

    engine._run_module(vr, "colors", fn, step=(1, 1))

    assert world.marker_left is True     # the module's own result stands
    assert world.dismiss_attempts == 0   # nothing floating was ever counted
    assert not any("modified state" in m for m in logger.messages("WARNING"))


def test_exit_cleanup_runs_when_module_raises_and_failure_is_swallowed():
    world = _PanelWorld(dismissible=True)
    driver = FakePlaywrightPage(script_router=world.router)
    logger = FakeLogger()
    engine = _engine(driver, logger)  # default continue_on_failure=True
    vr = VariantResult("ALPHA", browser_id=1)

    def fn():
        world.open_panel()
        raise RuntimeError("boom")

    engine._run_module(vr, "help", fn, step=(1, 1))

    assert world.panel_open is False
    assert vr.modules["help"]["status"] == "FAIL"
