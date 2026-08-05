"""Unit tests — ExecutionEngine._maybe_refresh_runtime_api (late runtime-API
re-probe).

Discovery's own bounded retry window (discovery/one3d_prober.py) can miss a
slow-attaching runtime API under headless/software-rendered 3D engines —
observed live: an engine that attached instantly under normal GPU rendering
took several minutes to attach under headless SwiftShader on the same URL,
well past Discovery's bounded budget. This hook gives every module boundary
a free, single-shot second look on the same thread/driver (no background
thread — Selenium sessions aren't safe for concurrent command dispatch),
publishing a fully-populated replacement RuntimeApiInfo onto
self.last_blueprint.one3d with a single atomic assignment so every plugin
that already reads context["blueprint"] live at its own run() time
(colors' engine signal, toggles.py's FOVE runtime_api_crosscheck) picks it
up on their very next call — with zero plugin-side changes.

Race fix (2026-08-0X): in parallel execution, every worker's
WebsiteBlueprint.one3d starts as the SAME RuntimeApiInfo object
(_reuse_scout_blueprint shares it by reference, unlike components, which
are deep-copied) — mutating that shared object's fields one at a time let
a concurrent reader on another thread observe a torn state (present=True
but inventory still None). Building the replacement off to the side and
publishing it with one assignment closes that window without a lock: a
single attribute assignment is atomic under the GIL. See
test_concurrent_refresh_never_exposes_a_torn_state below for a live,
real-threads reproduction of the fixed behavior. The one accepted
trade-off: a replaced reference no longer propagates to sibling parallel
workers still holding the original object — each of those now completes
its own late detection independently, exactly as this hook is already
designed to do.

These tests cover the hook standalone (found / not found / already present
/ driver exceptions) and its wiring into _run_module, using the same
FakePlaywrightPage script_router + overlay_guard marker conventions established in
test_module_exit_cleanup.py.
"""
from __future__ import annotations

import pytest

from discovery import overlay_guard
from discovery.blueprint import RuntimeApiInfo, WebsiteBlueprint
from runner.execution_engine import ExecutionEngine, VariantResult

from tests.conftest import FakePlaywrightPage, FakeLogger


@pytest.fixture(autouse=True)
def _no_real_sleep(monkeypatch):
    # Module Exit Cleanup (confirm_ui_clean) polls with a real time.sleep()
    # between checks — neutralise it so these tests run in milliseconds,
    # same as test_module_exit_cleanup.py.
    monkeypatch.setattr(overlay_guard.time, "sleep", lambda s: None)


def _engine(driver=None, logger=None):
    eng = ExecutionEngine(driver or FakePlaywrightPage(), logger or FakeLogger())
    eng._logger = logger or eng._logger
    return eng


def _router(detect_result=None, alias_result=True, enumerate_result=None,
            detect_raises=None, enumerate_raises=None):
    """Dispatches on the same __UCIP_*__ markers detector.py/one3d_inventory.py
    embed in their JS payloads (still present once webgl_bridge.make_js_exec
    wraps the script as "() => { <payload> }" for evaluate() -- the marker
    substring match is unaffected by the wrapper), plus overlay_guard's
    markers set to their "nothing happening" defaults (no blocker, no panel
    opened) so _run_module's Module Exit Cleanup never trips on an unrelated
    interaction in these tests."""
    def router(script, arg=None):
        if "__UCIP_API_DETECT__" in script:
            if detect_raises:
                raise detect_raises
            return detect_result if detect_result is not None else []
        if "__UCIP_API_ALIAS__" in script:
            return alias_result
        if "__UCIP_API_ENUMERATE__" in script:
            if enumerate_raises:
                raise enumerate_raises
            return enumerate_result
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
        return None
    return router


_FOUND = [{"name": "ONE3D", "score": 5, "method_count": 2}]
_INVENTORY = {"methods": ["getColorData", "changeColor"], "properties": []}


# ── standalone _maybe_refresh_runtime_api ──────────────────────────────────
def test_noop_when_no_blueprint():
    driver = FakePlaywrightPage(script_router=_router(detect_result=_FOUND))
    engine = _engine(driver)
    engine.last_blueprint = None

    engine._maybe_refresh_runtime_api()

    assert driver.script_calls == []


def test_noop_when_already_present():
    driver = FakePlaywrightPage(script_router=_router(detect_result=_FOUND))
    engine = _engine(driver)
    engine.last_blueprint = WebsiteBlueprint(
        one3d=RuntimeApiInfo(present=True, global_name="ONE3D"))

    engine._maybe_refresh_runtime_api()

    assert driver.script_calls == []  # already found -- never re-probes


def test_noop_when_detect_finds_nothing():
    driver = FakePlaywrightPage(script_router=_router(detect_result=[]))
    engine = _engine(driver)
    blueprint = WebsiteBlueprint(one3d=RuntimeApiInfo(present=False))
    engine.last_blueprint = blueprint

    engine._maybe_refresh_runtime_api()

    assert blueprint.one3d.present is False
    assert blueprint.one3d.inventory is None


def test_populates_blueprint_in_place_when_detected():
    driver = FakePlaywrightPage(script_router=_router(
        detect_result=[{"name": "MyEngine", "score": 4, "method_count": 2}],
        enumerate_result=_INVENTORY,
    ))
    logger = FakeLogger()
    engine = _engine(driver, logger)
    blueprint = WebsiteBlueprint(one3d=RuntimeApiInfo(present=False))
    engine.last_blueprint = blueprint

    engine._maybe_refresh_runtime_api()

    info = blueprint.one3d
    assert info.present is True
    assert info.global_name == "MyEngine"
    assert info.alias == "MyEngine"
    assert info.detection == "heuristic_scan_late"
    assert info.inventory is not None
    assert "getColorData" in info.inventory.methods
    assert any("detected late" in m for m in logger.messages("INFO"))


def test_context_blueprint_reference_sees_the_late_update():
    # The exact reason this hook needs no plugin-side changes: whatever
    # context["blueprint"] holds and engine.last_blueprint are the same
    # object -- a plugin reading context["blueprint"].runtime_api live
    # sees this mutation immediately, with no snapshot/copy involved.
    driver = FakePlaywrightPage(script_router=_router(
        detect_result=_FOUND, enumerate_result=_INVENTORY))
    engine = _engine(driver)
    blueprint = WebsiteBlueprint(one3d=RuntimeApiInfo(present=False))
    engine.last_blueprint = blueprint
    context = {"blueprint": blueprint}

    engine._maybe_refresh_runtime_api()

    assert context["blueprint"].runtime_api.present is True
    assert context["blueprint"].runtime_api.global_name == "ONE3D"


def test_survives_detect_call_raising():
    driver = FakePlaywrightPage(script_router=_router(detect_raises=RuntimeError("session gone")))
    engine = _engine(driver)
    blueprint = WebsiteBlueprint(one3d=RuntimeApiInfo(present=False))
    engine.last_blueprint = blueprint

    engine._maybe_refresh_runtime_api()  # must not raise

    assert blueprint.one3d.present is False


def test_survives_enumerate_call_raising():
    # Detected, but the inventory round-trip fails -- present/global_name
    # must still be set from detection alone; inventory stays None rather
    # than the whole refresh being lost.
    driver = FakePlaywrightPage(script_router=_router(
        detect_result=_FOUND, enumerate_raises=RuntimeError("boom")))
    engine = _engine(driver)
    blueprint = WebsiteBlueprint(one3d=RuntimeApiInfo(present=False))
    engine.last_blueprint = blueprint

    engine._maybe_refresh_runtime_api()

    assert blueprint.one3d.present is True
    assert blueprint.one3d.global_name == "ONE3D"
    assert blueprint.one3d.inventory is None


# ── wiring into _run_module ─────────────────────────────────────────────────
def test_run_module_invokes_the_refresh_hook():
    driver = FakePlaywrightPage(script_router=_router(detect_result=[]))
    engine = _engine(driver)
    engine.last_blueprint = WebsiteBlueprint(one3d=RuntimeApiInfo(present=False))

    calls = []
    engine._maybe_refresh_runtime_api = lambda: calls.append(1)

    vr = VariantResult("ALPHA", browser_id=1)
    engine._run_module(vr, "colors", lambda: True, step=(1, 1))

    assert calls == [1]


def test_run_module_refresh_hook_finds_engine_mid_run():
    # End-to-end: a module-boundary re-probe finds the engine, and the
    # blueprint a later module reads reflects it immediately afterwards.
    driver = FakePlaywrightPage(script_router=_router(
        detect_result=_FOUND, enumerate_result=_INVENTORY))
    engine = _engine(driver)
    blueprint = WebsiteBlueprint(one3d=RuntimeApiInfo(present=False))
    engine.last_blueprint = blueprint

    vr = VariantResult("ALPHA", browser_id=1)
    engine._run_module(vr, "colors", lambda: True, step=(1, 1))

    assert blueprint.one3d.present is True
    assert blueprint.runtime_api.present is True  # preferred accessor, same object


def test_run_module_refresh_hook_is_noop_once_already_present():
    # A module boundary after the engine was already found (by discovery or
    # a previous refresh) must not re-probe at all.
    driver = FakePlaywrightPage(script_router=_router(detect_result=_FOUND))
    engine = _engine(driver)
    engine.last_blueprint = WebsiteBlueprint(
        one3d=RuntimeApiInfo(present=True, global_name="ONE3D"))

    vr = VariantResult("ALPHA", browser_id=1)
    engine._run_module(vr, "colors", lambda: True, step=(1, 1))

    assert not any("__UCIP_API_DETECT__" in s for s, _ in driver.script_calls)


# ── Race fix: atomic replace, not in-place mutation ─────────────────────────
def test_refresh_replaces_the_object_rather_than_mutating_it_in_place():
    """Design proof: after a successful late detection, blueprint.one3d must
    be a DIFFERENT RuntimeApiInfo object than the one that was there before
    — the fix works by building a fully-formed replacement off to the side
    and publishing it with one atomic assignment, never by mutating the
    original shared object's fields one at a time."""
    driver = FakePlaywrightPage(script_router=_router(
        detect_result=_FOUND, enumerate_result=_INVENTORY))
    engine = _engine(driver)
    original = RuntimeApiInfo(present=False)
    blueprint = WebsiteBlueprint(one3d=original)
    engine.last_blueprint = blueprint

    engine._maybe_refresh_runtime_api()

    assert blueprint.one3d is not original
    assert original.present is False   # the original object is untouched
    assert blueprint.one3d.present is True


def test_concurrent_refresh_never_exposes_a_torn_state():
    """Direct reproduction of the fixed race: two ExecutionEngine instances
    (matching two parallel workers via _reuse_scout_blueprint's exact
    shape — both blueprints starting from the SAME shared RuntimeApiInfo
    object) run the real _maybe_refresh_runtime_api() concurrently on real
    threads. A concurrent reader of the OTHER worker's blueprint must never
    observe present=True with inventory still None (the torn state the
    pre-fix, sequential-field-mutation design could expose) — it must see
    either the complete original object or a complete replacement, never
    something in between."""
    import threading

    shared_one3d = RuntimeApiInfo(present=False)
    bp_worker_a = WebsiteBlueprint(one3d=shared_one3d)
    bp_worker_b = WebsiteBlueprint(one3d=shared_one3d)
    assert bp_worker_a.one3d is bp_worker_b.one3d  # precondition: same object, as in production

    release_b = threading.Event()
    resume_a = threading.Event()
    observed = {}

    def router_a(script, arg=None):
        if "__UCIP_API_DETECT__" in script:
            return _FOUND
        if "__UCIP_API_ALIAS__" in script:
            return True
        if "__UCIP_API_ENUMERATE__" in script:
            # Simulate the real JS round trip taking a moment -- long
            # enough for worker B's own concurrent read to land while
            # worker A is still building its replacement (never yet
            # published).
            release_b.set()
            resume_a.wait(timeout=5)
            return _INVENTORY
        return None

    def worker_b_concurrent_read():
        release_b.wait(timeout=5)
        info = bp_worker_b.one3d   # worker B's own read of the shared reference
        observed["present"] = info.present
        observed["inventory"] = info.inventory
        resume_a.set()

    engine_a = _engine(FakePlaywrightPage(script_router=router_a))
    engine_a.last_blueprint = bp_worker_a

    t_b = threading.Thread(target=worker_b_concurrent_read, name="WorkerB-reader")
    t_b.start()
    engine_a._maybe_refresh_runtime_api()
    t_b.join(timeout=5)

    # Before the fix, this was reproducibly True: present flips to True
    # while inventory (set last, after a further JS round trip) was still
    # None -- a torn read of the shared object.
    torn = observed.get("present") is True and observed.get("inventory") is None
    assert not torn, f"observed a torn state: {observed}"
    # Worker B's read landed while worker A's own replacement was still
    # being built off to the side (not yet published) -- it must see the
    # complete, untouched original: present still False.
    assert observed.get("present") is False
    # After worker A completes, its own blueprint sees the full replacement.
    assert bp_worker_a.one3d.present is True
    assert "getColorData" in bp_worker_a.one3d.inventory.methods
