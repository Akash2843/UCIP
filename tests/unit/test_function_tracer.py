"""Unit tests — diagnostics/function_tracer.py.

The JS spy itself can only truly execute in a browser; these tests drive
the Python harvester against a stateful fake page world that implements
the tracer protocol (install/clear/harvest/status/uninstall markers) the
way the injected JS does — the same FakePlaywrightPage script-router
convention every other engine test in this repo uses. The world's fake UI
button invokes a fake engine method on click, and that call is recorded
iff the spy is installed — simulating the real click → ONE3D.toggleDoors()
capture flow end to end at the protocol level.
"""
from __future__ import annotations

import time

from diagnostics import function_tracer

from tests.conftest import FakePlaywrightPage


class _EngineWorld:
    """Fake page: an engine global with methods, a spy state, and a UI
    button wired to call an engine method — exactly what the injected JS
    manages on a real page."""

    def __init__(self, has_api=True, wrapped=42):
        self.has_api = has_api
        self.wrapped = wrapped
        self.installed = False
        self.install_calls = 0
        self.log = []

    def engine_call(self, name, *args):
        """What the page's own UI handler does internally: invoke the
        engine method. Recorded only when the spy is installed."""
        if self.installed:
            self.log.append({"name": name, "args": [str(a) for a in args],
                             "t": 1.0, "ts": int(time.time() * 1000)})

    def router(self, script, arg=None):
        if "__UCIP_TRACER_INSTALL__" in script:
            if not self.has_api:
                return -1
            self.install_calls += 1
            if self.installed:
                return self.wrapped        # idempotent, same count back
            self.installed = True
            self.log = []
            return self.wrapped
        if "__UCIP_TRACER_CLEAR__" in script:
            self.log = []
            return True
        if "__UCIP_TRACER_HARVEST__" in script:
            out = list(self.log)
            if arg and arg[0]:
                self.log = []
            return out
        if "__UCIP_TRACER_STATUS__" in script:
            return {"installed": self.installed, "target": "ONE3D",
                    "wrapped": self.wrapped if self.installed else 0,
                    "dropped": 0, "log_len": len(self.log)}
        if "__UCIP_TRACER_UNINSTALL__" in script:
            was = self.installed
            self.installed = False
            self.log = []
            return was
        return None


class _DoorButton:
    """The UI control: clicking it makes the page call the engine."""

    def __init__(self, world):
        self._world = world

    def click(self):
        self._world.engine_call("toggleDoors", True)


def _driver(world):
    return FakePlaywrightPage(script_router=world.router)


# ── The headline flow: click a UI button, capture the engine call ────────────
def test_ui_click_is_captured_as_engine_method_call():
    world = _EngineWorld()
    driver = _driver(world)
    button = _DoorButton(world)

    calls = function_tracer.trace(
        driver,
        action=lambda: button.click(),
    )

    door_calls = function_tracer.calls_named(calls, "toggleDoors")
    assert len(door_calls) == 1
    assert door_calls[0]["args"] == ["True"]


def test_trace_clears_stale_calls_before_the_action():
    """Calls that happened BEFORE the traced action must never be
    attributed to it."""
    world = _EngineWorld()
    driver = _driver(world)
    function_tracer.install(driver)
    world.engine_call("resize")            # stale pre-action noise

    calls = function_tracer.trace(
        driver, action=lambda: world.engine_call("toggleDoors", False))

    assert function_tracer.calls_named(calls, "resize") == []
    assert len(function_tracer.calls_named(calls, "toggleDoors")) == 1


def test_no_spy_means_no_capture_but_action_still_runs():
    world = _EngineWorld(has_api=False)    # install returns -1
    driver = _driver(world)
    ran = []

    calls = function_tracer.trace(driver, action=lambda: ran.append(1))

    assert ran == [1]                      # diagnostic never blocks real work
    assert calls == []


def test_action_exception_propagates_not_swallowed():
    world = _EngineWorld()
    driver = _driver(world)

    def boom():
        raise RuntimeError("click blew up")

    try:
        function_tracer.trace(driver, action=boom)
        assert False, "action exception must propagate"
    except RuntimeError:
        pass


# ── Protocol pieces ──────────────────────────────────────────────────────────
def test_install_reports_wrapped_count_and_is_idempotent():
    world = _EngineWorld(wrapped=155)
    driver = _driver(world)
    assert function_tracer.install(driver) == 155
    assert function_tracer.install(driver) == 155   # same count, no re-wrap


def test_install_reports_missing_api_as_minus_one():
    assert function_tracer.install(_driver(_EngineWorld(has_api=False))) == -1


def test_harvest_with_clear_after_empties_the_log():
    world = _EngineWorld()
    driver = _driver(world)
    function_tracer.install(driver)
    world.engine_call("changeColor", "RED_01")

    first = function_tracer.harvest(driver, clear_after=True)
    assert len(first) == 1
    assert function_tracer.harvest(driver) == []


def test_status_and_uninstall_lifecycle():
    world = _EngineWorld()
    driver = _driver(world)
    assert function_tracer.status(driver)["installed"] is False
    function_tracer.install(driver)
    assert function_tracer.status(driver)["installed"] is True
    assert function_tracer.uninstall(driver) is True
    assert function_tracer.status(driver)["installed"] is False
    world.engine_call("toggleDoors")       # spy gone — nothing recorded
    assert function_tracer.harvest(driver) == []


def test_every_entry_point_never_raises_on_a_broken_driver():
    class _Broken:
        def evaluate(self, script, arg=None):
            raise RuntimeError("session died")

    d = _Broken()
    assert function_tracer.install(d) is None
    assert function_tracer.clear(d) is False
    assert function_tracer.harvest(d) == []
    assert function_tracer.status(d) == {"installed": False}
    assert function_tracer.uninstall(d) is False


# ── format_calls (ledger attachment shaping) ─────────────────────────────────
def test_format_calls_produces_compact_signatures():
    calls = [{"name": "toggleDoors", "args": ["true"]},
             {"name": "playFTF", "args": ['{"fx":"fade"}', "null", "[function]"]}]
    assert function_tracer.format_calls(calls) == [
        "toggleDoors(true)",
        'playFTF({"fx":"fade"}, null, [function])',
    ]


def test_format_calls_bounds_count_and_width():
    calls = [{"name": f"m{i}", "args": ["x" * 500]} for i in range(50)]
    out = function_tracer.format_calls(calls, limit=10, width=40)
    assert len(out) == 10
    assert all(len(s) <= 40 for s in out)


def test_format_calls_never_raises_on_garbage():
    assert function_tracer.format_calls(None) == []
    assert function_tracer.format_calls([None, 42, {"args": ["a"]}]) == ["?(a)"]


# ── JS payload sanity (string-level, no browser needed) ──────────────────────
def test_wrapper_js_never_wraps_object_prototype_builtins():
    for builtin in ("hasOwnProperty", "toString", "valueOf", "isPrototypeOf"):
        assert builtin in function_tracer._INSTALL_JS   # in the SKIP set


def test_js_uses_the_documented_global_log_name():
    assert "window.__FOVE_CALL_LOG" in function_tracer._INSTALL_JS
    assert "window.__FOVE_CALL_LOG" in function_tracer._HARVEST_JS
    assert function_tracer.CALL_LOG_GLOBAL == "__FOVE_CALL_LOG"
