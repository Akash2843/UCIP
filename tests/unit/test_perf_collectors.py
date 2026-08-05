"""Unit tests -- perf/snapshot.py's read_browser_snapshot() and all 8
concrete Collectors in perf/collectors/ (UCIP Performance Monitor V1).

read_browser_snapshot() is the ONLY call site allowed to touch
driver.evaluate() for browser telemetry (perf/snapshot.py's own hard
architecture rule: "never allow multiple page.evaluate() calls per
snapshot"). These tests pin that invariant directly (exact call count == 1)
and confirm it degrades to None -- never raises -- when evaluate() itself
raises playwright.sync_api.Error or hands back something that isn't a dict.

Every one of the six browser-snapshot-slice collectors (fps_frame, memory,
dom, runtime, renderer, device) must never call .evaluate() or
query_selector itself -- they only read a pre-fetched
SnapshotContext.browser_snapshot, so those tests construct SnapshotContext
directly and never touch a driver/page fake at all.
"""
from playwright.sync_api import Error as PlaywrightError

from perf.snapshot import read_browser_snapshot
from perf.collectors import SnapshotContext
from perf.collectors.function_duration import FunctionDurationCollector
from perf.collectors.fps_frame import FpsFrameCollector
from perf.collectors.memory import MemoryCollector
from perf.collectors.dom import DomCollector
from perf.collectors.runtime import RuntimeCollector
from perf.collectors.renderer import RendererCollector
from perf.collectors.device import DeviceInfoCollector
from perf.collectors.network import NetworkCollector

from tests.conftest import FakePlaywrightPage


# ── perf/snapshot.py: read_browser_snapshot() ───────────────────────────────

def test_read_browser_snapshot_calls_evaluate_exactly_once():
    snapshot_payload = {"fps": {"fps": 60.0}, "memory": None, "dom": {"node_count": 5},
                         "runtime": {"url": "https://example.com"}, "renderer": None,
                         "device": {"hardware_concurrency": 8}}
    driver = FakePlaywrightPage(script_router=lambda script, arg=None: snapshot_payload)

    result = read_browser_snapshot(driver)

    assert len(driver.script_calls) == 1
    assert result == snapshot_payload


def test_read_browser_snapshot_returns_none_when_evaluate_raises_playwright_error():
    def _raise(script, arg=None):
        raise PlaywrightError("evaluate failed")

    driver = FakePlaywrightPage(script_router=_raise)

    result = read_browser_snapshot(driver)

    assert result is None
    # The failing call still counts as ONE evaluate() invocation -- the
    # invariant is "at most/exactly one call site", not "zero on failure".
    assert len(driver.script_calls) == 1


def test_read_browser_snapshot_returns_none_when_evaluate_returns_non_dict():
    driver = FakePlaywrightPage(script_router=lambda script, arg=None: "not-a-dict")

    result = read_browser_snapshot(driver)

    assert result is None
    assert len(driver.script_calls) == 1


def test_read_browser_snapshot_returns_none_when_evaluate_returns_none():
    driver = FakePlaywrightPage(script_router=lambda script, arg=None: None)

    result = read_browser_snapshot(driver)

    assert result is None
    assert len(driver.script_calls) == 1


# ── Browser-snapshot-slice collectors: None passthrough + own-key passthrough ──

_POPULATED_SNAPSHOT = {
    "fps": {"fps": 59.4, "frames_total": 1200, "elapsed_ms": 20000.0},
    "memory": {"used_js_heap_size": 111, "total_js_heap_size": 222, "js_heap_size_limit": 333},
    "dom": {"node_count": 4321},
    "runtime": {"url": "https://example.com", "ready_state": "complete", "visibility_state": "visible"},
    "renderer": {"triangles": 500, "calls": 12, "textures": 3, "geometries": 2},
    "device": {"hardware_concurrency": 8, "device_memory": 8, "user_agent": "ua", "gpu": None},
}


def test_fps_frame_collector_returns_none_when_browser_snapshot_is_none():
    context = SnapshotContext(elapsed_ms=12.0, browser_snapshot=None)

    assert FpsFrameCollector().collect(context) is None


def test_fps_frame_collector_returns_its_own_key_from_populated_snapshot():
    context = SnapshotContext(elapsed_ms=12.0, browser_snapshot=_POPULATED_SNAPSHOT)

    assert FpsFrameCollector().collect(context) == _POPULATED_SNAPSHOT["fps"]


def test_memory_collector_returns_none_when_browser_snapshot_is_none():
    context = SnapshotContext(elapsed_ms=12.0, browser_snapshot=None)

    assert MemoryCollector().collect(context) is None


def test_memory_collector_returns_its_own_key_from_populated_snapshot():
    context = SnapshotContext(elapsed_ms=12.0, browser_snapshot=_POPULATED_SNAPSHOT)

    assert MemoryCollector().collect(context) == _POPULATED_SNAPSHOT["memory"]


def test_dom_collector_returns_none_when_browser_snapshot_is_none():
    context = SnapshotContext(elapsed_ms=12.0, browser_snapshot=None)

    assert DomCollector().collect(context) is None


def test_dom_collector_returns_its_own_key_from_populated_snapshot():
    context = SnapshotContext(elapsed_ms=12.0, browser_snapshot=_POPULATED_SNAPSHOT)

    assert DomCollector().collect(context) == _POPULATED_SNAPSHOT["dom"]


def test_runtime_collector_returns_none_when_browser_snapshot_is_none():
    context = SnapshotContext(elapsed_ms=12.0, browser_snapshot=None)

    assert RuntimeCollector().collect(context) is None


def test_runtime_collector_returns_its_own_key_from_populated_snapshot():
    context = SnapshotContext(elapsed_ms=12.0, browser_snapshot=_POPULATED_SNAPSHOT)

    assert RuntimeCollector().collect(context) == _POPULATED_SNAPSHOT["runtime"]


def test_renderer_collector_returns_none_when_browser_snapshot_is_none():
    context = SnapshotContext(elapsed_ms=12.0, browser_snapshot=None)

    assert RendererCollector().collect(context) is None


def test_renderer_collector_returns_its_own_key_from_populated_snapshot():
    context = SnapshotContext(elapsed_ms=12.0, browser_snapshot=_POPULATED_SNAPSHOT)

    assert RendererCollector().collect(context) == _POPULATED_SNAPSHOT["renderer"]


def test_device_info_collector_returns_none_when_browser_snapshot_is_none():
    context = SnapshotContext(elapsed_ms=12.0, browser_snapshot=None)

    assert DeviceInfoCollector().collect(context) is None


def test_device_info_collector_returns_its_own_key_from_populated_snapshot():
    context = SnapshotContext(elapsed_ms=12.0, browser_snapshot=_POPULATED_SNAPSHOT)

    assert DeviceInfoCollector().collect(context) == _POPULATED_SNAPSHOT["device"]


# ── FunctionDurationCollector: pure elapsed_ms echo, indifferent to snapshot ──

def test_function_duration_collector_returns_elapsed_ms_when_browser_snapshot_is_none():
    context = SnapshotContext(elapsed_ms=87.5, browser_snapshot=None)

    assert FunctionDurationCollector().collect(context) == {"duration_ms": 87.5}


def test_function_duration_collector_returns_elapsed_ms_when_browser_snapshot_is_populated():
    context = SnapshotContext(elapsed_ms=87.5, browser_snapshot=_POPULATED_SNAPSHOT)

    assert FunctionDurationCollector().collect(context) == {"duration_ms": 87.5}


# ── NetworkCollector: aggregates context.network_events, never touches ──────
# browser_snapshot or the driver at all.

def test_network_collector_returns_zeroed_result_for_empty_network_events():
    context = SnapshotContext(elapsed_ms=1.0, network_events=[])

    result = NetworkCollector().collect(context)

    assert result == {"request_count": 0, "failed_count": 0, "by_resource_type": {}}


def test_network_collector_aggregates_mixed_success_and_failure_across_resource_types():
    events = [
        {"method": "GET", "url": "https://example.com/a.js", "resource_type": "script", "failed": False},
        {"method": "GET", "url": "https://example.com/b.js", "resource_type": "script", "failed": True},
        {"method": "GET", "url": "https://example.com/c.png", "resource_type": "image", "failed": False},
        {"method": "GET", "url": "https://example.com/d.png", "resource_type": "image", "failed": False},
        {"method": "GET", "url": "https://example.com/e.png", "resource_type": "image", "failed": True},
    ]
    context = SnapshotContext(elapsed_ms=1.0, network_events=events)

    result = NetworkCollector().collect(context)

    assert result == {
        "request_count": 5,
        "failed_count": 2,
        "by_resource_type": {"script": 2, "image": 3},
    }
