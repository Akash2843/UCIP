"""Unit tests -- perf/engine.py's PerformanceEngine and MeasuredFunction.

PerformanceEngine is the sequential Performance Monitor harness: it times
each MeasuredFunction.action(), takes exactly one browser snapshot
(perf.snapshot.read_browser_snapshot) and one runtime-state snapshot
(perf.runtime_state.capture_runtime_state) per function, slices network
events accumulated since the previous function, runs all 8 collectors, and
reports progress -- all without ever deciding what a MeasuredFunction's
action() actually does.

FakePlaywrightPage (tests/conftest.py) has no .on() support -- the real
Playwright Page.on() mechanism has no existing fake in this repo -- so
_NetworkCapablePage below is a small local subclass that adds the minimal
event-registration/firing surface PerformanceEngine._wire_network_capture()
needs, while reusing FakePlaywrightPage's existing evaluate()/script_router
machinery unchanged. The script_router distinguishes perf/snapshot.py's
batched browser snapshot from perf/runtime_state.py's batched runtime-state
snapshot the same way engine.py's caller must be able to: perf/snapshot.py's
script installs the "__ucipPerfHook" frame-counter hook and no other script
in this module's call graph mentions that name.
"""
from perf.engine import MeasuredFunction, PerformanceEngine
from perf.schema import SCHEMA_VERSION

from tests.conftest import FakePlaywrightPage


# ── Fakes ────────────────────────────────────────────────────────────────────
class _FakeRequest:
    """Minimal Playwright Request stand-in for page.on("request"/
    "requestfailed") handlers -- exposes only the attributes
    PerformanceEngine._wire_network_capture() reads."""

    def __init__(self, method="GET", url="https://example.com/asset.js", resource_type="script"):
        self.method = method
        self.url = url
        self.resource_type = resource_type


class _NetworkCapablePage(FakePlaywrightPage):
    """FakePlaywrightPage + the minimal .on()/.fire() surface tests need to
    simulate Playwright's native request/requestfailed events, which
    PerformanceEngine wires up in its constructor."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._handlers = {}

    def on(self, event, handler):
        self._handlers.setdefault(event, []).append(handler)

    def fire(self, event, request):
        for handler in self._handlers.get(event, []):
            handler(request)


_DEFAULT_BROWSER_SNAPSHOT = {
    "fps": {"fps": 60.0, "frames_total": 120, "elapsed_ms": 2000.0},
    "memory": {"used_js_heap_size": 1000, "total_js_heap_size": 2000, "js_heap_size_limit": 4000},
    "dom": {"node_count": 42},
    "runtime": {"url": "https://example.com", "ready_state": "complete", "visibility_state": "visible"},
    "renderer": None,
    "device": {
        "hardware_concurrency": 8,
        "device_memory": 8,
        "user_agent": "fake-agent/1.0",
        "device_pixel_ratio": 1,
        "max_touch_points": 0,
        "connection_type": None,
        "connection_downlink": None,
        "gpu": None,
    },
}

_DEFAULT_RUNTIME_STATE = {
    "color": {"selected_name": "Red", "active_attr": "red"},
    "environment": "day",
    "doors": False,
    "windows": False,
    "orvm": False,
    "lights": False,
    "wheels": False,
    "hotspots": False,
    "interior_active": False,
    "accessories": None,
}


def _default_script_router(script, arg=None):
    # perf/snapshot.py's batched browser-snapshot script installs the
    # "__ucipPerfHook" frame-counter hook; perf/runtime_state.py's batched
    # runtime-state script does not -- this is the same distinctive
    # substring the task description points at to tell the two evaluate()
    # call sites apart.
    if "__ucipPerfHook" in script:
        return _DEFAULT_BROWSER_SNAPSHOT
    return _DEFAULT_RUNTIME_STATE


def _page():
    return _NetworkCapablePage(script_router=_default_script_router)


# ── (1) One record per function, valid duration/schema_version ─────────────
def test_run_produces_one_record_per_function_with_valid_duration_and_schema_version():
    driver = _page()
    calls = []
    functions = [
        MeasuredFunction(variant="V1", module="color", function="select_red",
                          action=lambda: calls.append("red")),
        MeasuredFunction(variant="V1", module="color", function="select_blue",
                          action=lambda: calls.append("blue")),
    ]
    engine = PerformanceEngine(driver, "https://example.com/configurator")

    result = engine.run(functions)

    assert result.schema_version == SCHEMA_VERSION
    assert result.url == "https://example.com/configurator"
    assert len(result.records) == 2
    assert calls == ["red", "blue"]

    for expected_function, record in zip(("select_red", "select_blue"), result.records):
        assert record.schema_version == SCHEMA_VERSION
        assert record.variant == "V1"
        assert record.module == "color"
        assert record.function == expected_function
        assert record.duration_ms >= 0
        assert record.error is None


# ── (2) A raising action() does not stop the remaining functions ───────────
def test_run_continues_past_a_failing_action_and_records_its_error():
    driver = _page()
    order = []

    def _fn1():
        order.append("fn1")

    def _fn2_raises():
        order.append("fn2")
        raise ValueError("boom")

    def _fn3():
        order.append("fn3")

    functions = [
        MeasuredFunction(variant="V1", module="mod", function="fn1", action=_fn1),
        MeasuredFunction(variant="V1", module="mod", function="fn2", action=_fn2_raises),
        MeasuredFunction(variant="V1", module="mod", function="fn3", action=_fn3),
    ]
    engine = PerformanceEngine(driver, "https://example.com")

    result = engine.run(functions)

    # fn2's exception did not stop fn3 from being called at all.
    assert order == ["fn1", "fn2", "fn3"]
    assert len(result.records) == 3

    assert result.records[0].error is None
    assert result.records[1].error == "boom"
    # The record immediately after the failing one is unaffected: no error,
    # and still measured with a real (non-negative) duration.
    assert result.records[2].error is None
    assert result.records[2].duration_ms >= 0


# ── (3) Progress callback: once per function, monotonic, ends at 100.0 ─────
def test_progress_callback_invoked_once_per_function_monotonically_ending_at_100():
    driver = _page()
    progress_calls = []
    functions = [
        MeasuredFunction(variant="V1", module="mod", function=f"fn{i}", action=lambda: None)
        for i in range(3)
    ]
    engine = PerformanceEngine(
        driver,
        "https://example.com",
        progress=lambda variant, module, pct: progress_calls.append(pct),
    )

    engine.run(functions)

    assert len(progress_calls) == 3
    for earlier, later in zip(progress_calls, progress_calls[1:]):
        assert earlier < later
    assert progress_calls[-1] == 100.0


# ── (4) Network events are attributed to the function that triggered them ──
def test_network_events_attributed_to_triggering_function_not_the_next_one():
    driver = _page()

    def _fn1_triggers_request():
        driver.fire("request", _FakeRequest(url="https://example.com/asset1.js"))

    def _fn2_triggers_request():
        driver.fire("request", _FakeRequest(url="https://example.com/asset2.js"))

    functions = [
        MeasuredFunction(variant="V1", module="mod", function="fn1", action=_fn1_triggers_request),
        MeasuredFunction(variant="V1", module="mod", function="fn2", action=_fn2_triggers_request),
    ]
    engine = PerformanceEngine(driver, "https://example.com")

    result = engine.run(functions)

    # fn1's own request is reflected in fn1's record...
    assert result.records[0].network["request_count"] == 1
    # ...and is NOT carried over/double-counted into fn2's record, which
    # only sees the one request fired during its own window.
    assert result.records[1].network["request_count"] == 1


def test_network_events_not_leaked_into_a_function_that_triggers_no_request():
    driver = _page()

    def _fn1_triggers_request():
        driver.fire("request", _FakeRequest(url="https://example.com/only-fn1.js"))

    functions = [
        MeasuredFunction(variant="V1", module="mod", function="fn1", action=_fn1_triggers_request),
        MeasuredFunction(variant="V1", module="mod", function="fn2", action=lambda: None),
    ]
    engine = PerformanceEngine(driver, "https://example.com")

    result = engine.run(functions)

    assert result.records[0].network["request_count"] == 1
    assert result.records[1].network["request_count"] == 0
    assert result.records[1].network["by_resource_type"] == {}


# ── (5) PerfSessionResult.device from the first function's device reading ──
def test_session_result_device_populated_from_first_function_device_reading():
    driver = _page()
    functions = [
        MeasuredFunction(variant="V1", module="mod", function="fn1", action=lambda: None),
        MeasuredFunction(variant="V1", module="mod", function="fn2", action=lambda: None),
    ]
    engine = PerformanceEngine(driver, "https://example.com")

    result = engine.run(functions)

    assert result.device == _DEFAULT_BROWSER_SNAPSHOT["device"]
    assert result.records[0].device == _DEFAULT_BROWSER_SNAPSHOT["device"]
