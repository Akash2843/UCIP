"""Unit tests — discovery/webgl/ (WebGL Runtime Inspection Layer, Phase 2:
passive observation only).

Mirrors tests/unit/test_discovery_probes.py's discipline exactly: the JS
payloads themselves run in a real browser and are not executed here; what
these tests lock down is the Python contract around them — result
coercion, never-raise guarantees, and honest degradation to an
"unavailable"/default dataclass when a probe finds nothing or the driver
raises.
"""
from discovery.webgl import (
    animation, bridge, camera, detector, inspector, instrumentation,
    locator, material, mesh, renderer, runtime, scene, texture,
)
from discovery.webgl.snapshot import (
    AnimationSummary, CameraInfo, MaterialSummary, MeshSummary,
    RendererInfo, SceneInfo, TextureSummary,
    WebGLDetectionResult, WebGLSnapshot,
)


def _locator_raw(**overrides):
    """A full, well-formed locator.discover() raw JS response shape, with
    overridable sub-sections — mirrors the real _LOCATE_AND_EXTRACT_JS
    return shape exactly."""
    base = {
        "strategy": "window_graph",
        "scene": {"available": False, "reason": "no reachable scene graph", "engine": "",
                   "node_count": 0, "light_count": 0, "light_types": [], "camera_count_in_scene": 0},
        "camera": {"available": False, "reason": "no reachable camera", "engine": "",
                   "cameras": [], "active": None},
        "meshes": {"available": False, "reason": "no reachable scene graph", "count": 0,
                   "names": [], "total_vertices": None},
        "materials": {"available": False, "reason": "no reachable scene graph", "count": 0, "types": []},
        "textures": {"available": False, "reason": "no reachable renderer or scene graph",
                     "count": 0, "source": "unavailable"},
        "animations": {"available": False, "reason": "no reachable animation mixer", "clips": []},
        "renderer_stats": {"draw_calls": None, "triangles": None, "geometries": None,
                            "textures_used": None, "programs": None, "stats_source": "unavailable"},
    }
    base.update(overrides)
    return base


def _boom(script):
    raise RuntimeError("no page")


# ── detector ─────────────────────────────────────────────────────────────────
def test_detector_coerces_raw_dict():
    raw = {"canvas_count": 2, "webgl_canvas_count": 1, "context_type": "webgl2",
           "engine": "threejs", "engine_confidence": 0.9}
    info = detector.detect(lambda s: raw)
    assert info.present is True
    assert info.canvas_count == 2
    assert info.engine == "threejs"


def test_detector_never_raises():
    assert detector.detect(_boom) == WebGLDetectionResult()
    assert detector.detect(lambda s: "not a dict") == WebGLDetectionResult()
    assert detector.detect(lambda s: None) == WebGLDetectionResult()


def test_detector_absent_reports_not_present():
    raw = {"canvas_count": 0, "webgl_canvas_count": 0, "context_type": None,
           "engine": "unknown", "engine_confidence": 0.0}
    info = detector.detect(lambda s: raw)
    assert info.present is False


# ── renderer ─────────────────────────────────────────────────────────────────
def test_renderer_coerces_raw_dict_and_merges_locator_result():
    """draw_calls/triangles/etc now come from a LocatorResult (either
    passed in by the caller, e.g. WebGLInspector.capture()'s optimization,
    or computed internally) rather than renderer.py's own JS — see
    locator.py's module docstring for why."""
    fast_raw = {"available": True, "context_type": "webgl2",
                "antialias": True, "alpha": False,
                "preserve_drawing_buffer": False, "max_texture_size": 16384,
                "max_vertex_attribs": 16, "drawing_buffer_width": 1920,
                "drawing_buffer_height": 1080, "extensions": ["EXT_a", "EXT_b"]}
    loc = locator.LocatorResult(
        renderer_draw_calls=42, renderer_triangles=5000, renderer_geometries=3,
        renderer_textures_used=5, renderer_programs=2, renderer_stats_source="threejs_renderer_info",
    )
    info = renderer.read(lambda s: fast_raw, _locator_result=loc)
    assert info.available is True
    assert info.draw_calls == 42
    assert info.stats_source == "threejs_renderer_info"


def test_renderer_without_locator_result_runs_locator_internally():
    """When no _locator_result is supplied (standalone call), renderer.read()
    runs the shared locator itself — confirmed via a router distinguishing
    the fast script from the locator's own JS by a unique marker string."""
    def _router(script):
        if "renderer_stats" in script:  # the locator payload's own literal key
            return _locator_raw(renderer_stats={"draw_calls": 7, "triangles": None,
                                 "geometries": None, "textures_used": None,
                                 "programs": None, "stats_source": "threejs_renderer_info"})
        return {"available": True, "context_type": "webgl2", "extensions": []}

    info = renderer.read(_router)
    assert info.draw_calls == 7
    assert info.stats_source == "threejs_renderer_info"
    assert renderer.get_draw_calls(_router) == 7


def test_renderer_default_never_calls_debug_info_script():
    """Phase 2.5: UNMASKED_VENDOR/RENDERER proved non-preemptibly slow
    (30+ real seconds under headless+SwiftShader on a complex scene) — the
    fix is to never issue that call unless explicitly requested. Confirms
    the debug-info script is never sent by default (isolated from the
    separate internal locator call via a pre-built _locator_result), and
    vendor/renderer_string stay empty regardless of what a (hypothetically
    stale/cached) response might contain."""
    calls = []

    def _router(script):
        calls.append(script)
        return {"available": True, "context_type": "webgl2", "extensions": []}

    info = renderer.read(_router, _locator_result=locator.LocatorResult.empty())
    assert len(calls) == 1
    assert "UNMASKED_VENDOR_WEBGL" not in calls[0]
    assert info.vendor == ""
    assert info.renderer_string == ""


def test_renderer_include_debug_info_true_issues_second_isolated_call():
    calls = []

    def _router(script):
        calls.append(script)
        if "UNMASKED_VENDOR_WEBGL" in script:
            return {"vendor": "Google Inc. (Google)", "renderer_string": "ANGLE (SwiftShader)"}
        return {"available": True, "context_type": "webgl2", "extensions": []}

    info = renderer.read(_router, include_debug_info=True, _locator_result=locator.LocatorResult.empty())
    assert len(calls) == 2
    assert info.vendor == "Google Inc. (Google)"
    assert info.renderer_string == "ANGLE (SwiftShader)"


def test_renderer_debug_info_call_failure_does_not_lose_fast_fields():
    """A slow/failing debug-info call (e.g. the driver-level TimeoutException
    Phase 2.5 observed) must never take the already-successful fast fields
    down with it — that was exactly the Phase 2 bug this fix corrects."""
    def _router(script):
        if "UNMASKED_VENDOR_WEBGL" in script:
            raise TimeoutError("script timeout")
        return {"available": True, "context_type": "webgl2", "max_texture_size": 16384,
                "extensions": ["EXT_a"]}

    info = renderer.read(_router, include_debug_info=True, _locator_result=locator.LocatorResult.empty())
    assert info.available is True
    assert info.max_texture_size == 16384
    assert info.vendor == ""
    assert info.renderer_string == ""


def test_renderer_never_raises_and_degrades():
    assert renderer.read(_boom) == RendererInfo()
    assert renderer.read(lambda s: None) == RendererInfo()
    assert renderer.get_draw_calls(_boom) is None


# ── locator ──────────────────────────────────────────────────────────────────
# scene.py/camera.py/mesh.py/material.py/texture.py/animation.py are now
# thin delegations to locator.discover() (see locator.py's module docstring
# for why: Phase 2's per-module top-level-window-only scans never found a
# live instance on the real target site). These tests cover locator.py's
# own coercion contract directly; the per-module tests below just confirm
# each module extracts its own correct slice.
def test_locator_coerces_full_raw_dict():
    raw = _locator_raw(
        strategy="dom_fiber",
        scene={"available": True, "reason": "", "engine": "threejs", "node_count": 284,
               "light_count": 14, "light_types": ["DirectionalLight", "AmbientLight"],
               "camera_count_in_scene": 1},
        camera={"available": True, "reason": "", "engine": "threejs", "cameras": ["CAM_FLOOR_MAT"],
                "active": {"name": "CAM_FLOOR_MAT", "position": [1.0, 2.0, 3.0],
                           "rotation": [0.0, 0.1, 0.0], "fov": 45.0}},
        meshes={"available": True, "reason": "", "count": 173, "names": ["door_L", "door_R"],
                "total_vertices": 480000},
        materials={"available": True, "reason": "", "count": 112, "types": ["MeshStandardMaterial"]},
        textures={"available": True, "reason": "", "count": 98, "source": "threejs_renderer_info"},
        animations={"available": True, "reason": "", "clips": [
            {"name": "door_open", "playing": True, "progress": 0.4}]},
        renderer_stats={"draw_calls": 426, "triangles": 1200000, "geometries": 173,
                        "textures_used": 98, "programs": 40, "stats_source": "threejs_renderer_info"},
    )
    result = locator.discover(lambda s: raw)
    assert result.strategy == "dom_fiber"
    assert result.scene.node_count == 284
    assert result.scene.light_count == 14
    assert result.camera.active.name == "CAM_FLOOR_MAT"
    assert result.meshes.count == 173
    assert result.materials.count == 112
    assert result.textures.count == 98
    assert result.animations.clips[0].playing is True
    assert result.renderer_draw_calls == 426
    assert result.renderer_stats_source == "threejs_renderer_info"


def test_locator_never_raises_and_degrades_to_empty():
    assert locator.discover(_boom) == locator.LocatorResult.empty()
    assert locator.discover(lambda s: "not a dict") == locator.LocatorResult.empty()
    assert locator.discover(lambda s: None) == locator.LocatorResult.empty()


def test_locator_handles_malformed_subsections_safely():
    raw = _locator_raw(scene="not-a-dict", camera=123, meshes=None)
    result = locator.discover(lambda s: raw)
    assert result.scene == SceneInfo()
    assert result.camera == CameraInfo()
    assert result.meshes == MeshSummary()


# ── scene ────────────────────────────────────────────────────────────────────
def test_scene_extracts_its_slice_from_locator():
    raw = _locator_raw(scene={"available": True, "reason": "", "engine": "threejs", "node_count": 120,
                               "light_count": 3, "light_types": ["DirectionalLight", "AmbientLight"],
                               "camera_count_in_scene": 1})
    info = scene.read(lambda s: raw)
    assert info.available is True
    assert info.node_count == 120
    assert "DirectionalLight" in info.light_types


def test_scene_never_raises_and_degrades_honestly():
    info = scene.read(_boom)
    assert info == SceneInfo()
    assert info.available is False
    assert info.reason  # non-empty — never silently blank


# ── camera ───────────────────────────────────────────────────────────────────
def test_camera_extracts_its_slice_with_active():
    raw = _locator_raw(camera={"available": True, "reason": "", "engine": "threejs",
                                "cameras": ["cam1", "cam2"],
                                "active": {"name": "cam1", "position": [1.0, 2.0, 3.0],
                                           "rotation": [0.0, 0.1, 0.0], "fov": 45.0}})
    info = camera.read(lambda s: raw)
    assert info.available is True
    assert info.camera_names == ["cam1", "cam2"]
    assert info.active is not None
    assert info.active.position == (1.0, 2.0, 3.0)
    assert info.active.fov == 45.0


def test_camera_never_raises_and_degrades():
    assert camera.read(_boom) == CameraInfo()
    assert camera.get_active_camera(lambda s: None) == CameraInfo()


def test_camera_malformed_active_block_ignored_safely():
    raw = _locator_raw(camera={"available": True, "reason": "", "engine": "threejs",
                                "cameras": ["cam1"],
                                "active": {"name": "cam1", "position": "not-a-list"}})
    info = camera.read(lambda s: raw)
    assert info.active.position is None  # malformed shape coerces to None, never raises


# ── mesh / material / texture ───────────────────────────────────────────────
def test_mesh_extracts_its_slice_and_get_count():
    raw = _locator_raw(meshes={"available": True, "reason": "", "count": 12,
                                "names": ["door_L", "door_R"], "total_vertices": 48000})
    info = mesh.read(lambda s: raw)
    assert info.count == 12
    assert mesh.get_mesh_count(lambda s: raw) == 12


def test_mesh_never_raises():
    assert mesh.read(_boom) == MeshSummary()


def test_material_extracts_its_slice_and_get_count():
    raw = _locator_raw(materials={"available": True, "reason": "", "count": 4,
                                   "types": ["MeshStandardMaterial"]})
    info = material.read(lambda s: raw)
    assert info.count == 4
    assert material.get_material_count(lambda s: raw) == 4


def test_material_never_raises():
    assert material.read(_boom) == MaterialSummary()


def test_texture_extracts_its_slice_and_get_count():
    raw = _locator_raw(textures={"available": True, "reason": "", "count": 7,
                                  "source": "threejs_renderer_info"})
    info = texture.read(lambda s: raw)
    assert info.count == 7
    assert texture.get_texture_count(lambda s: raw) == 7


def test_texture_never_raises():
    assert texture.read(_boom) == TextureSummary()


# ── animation ────────────────────────────────────────────────────────────────
def test_animation_extracts_its_slice():
    raw = _locator_raw(animations={"available": True, "reason": "", "clips": [
        {"name": "door_open", "playing": True, "progress": 0.4},
        {"name": "idle", "playing": False, "progress": None},
    ]})
    info = animation.read(lambda s: raw)
    assert info.available is True
    assert len(info.clips) == 2
    assert info.clips[0].playing is True


def test_animation_never_raises_and_usually_unavailable():
    info = animation.read(_boom)
    assert info == AnimationSummary()
    assert info.available is False


# ── runtime ──────────────────────────────────────────────────────────────────
def test_runtime_sync_only_no_fps():
    raw = {"js_heap_used_bytes": 1000, "js_heap_total_bytes": 2000, "context_lost": False}
    stats = runtime.read(lambda s: raw)
    assert stats.js_heap_used_bytes == 1000
    assert stats.memory_source.startswith("performance.memory")
    assert stats.fps_estimate is None
    assert stats.fps_source == "unavailable"


def test_runtime_with_fps_sample():
    sync_raw = {"js_heap_used_bytes": None, "js_heap_total_bytes": None, "context_lost": True}
    async_raw = {"fps_estimate": 59.7, "frames_sampled": 8}
    stats = runtime.read(lambda s: sync_raw, lambda s: async_raw)
    assert stats.context_lost is True
    assert stats.fps_estimate == 59.7
    assert stats.fps_source == "raf_sample"
    assert stats.memory_source == "unavailable"


def test_runtime_never_raises_on_either_channel():
    stats = runtime.read(_boom, _boom)
    assert stats.fps_estimate is None
    assert stats.js_heap_used_bytes is None


# ── bridge ───────────────────────────────────────────────────────────────────
class _FakeDriver:
    def __init__(self, script_result=None, async_result=None, raise_on_evaluate=False):
        self._script_result = script_result
        self._async_result = async_result
        self._raise_on_evaluate = raise_on_evaluate

    def evaluate(self, script, arg=None):
        if self._raise_on_evaluate:
            raise RuntimeError("script timeout")
        # bridge.call_async() reuses the same evaluate() path as
        # make_js_exec() (Playwright's evaluate() natively awaits a
        # returned Promise, so there is no separate "async script" mode
        # to distinguish here) — the async-flavoured result is returned
        # whenever one was configured, regardless of which bridge
        # function is under test.
        return self._async_result if self._async_result is not None else self._script_result


def test_bridge_make_js_exec_wraps_evaluate():
    driver = _FakeDriver(script_result={"ok": True})
    js_exec = bridge.make_js_exec(driver)
    assert js_exec("return 1;") == {"ok": True}


def test_bridge_call_async_never_raises():
    driver = _FakeDriver(raise_on_evaluate=True)
    assert bridge.call_async(driver, "script") is None


def test_bridge_call_async_returns_value():
    driver = _FakeDriver(async_result={"fps_estimate": 60.0, "frames_sampled": 8})
    result = bridge.call_async(driver, "script", timeout_s=2.0)
    assert result == {"fps_estimate": 60.0, "frames_sampled": 8}


# ── inspector (facade) ──────────────────────────────────────────────────────
def test_inspector_is_available_false_when_no_canvas():
    driver = _FakeDriver(script_result={
        "canvas_count": 0, "webgl_canvas_count": 0, "context_type": None,
        "engine": "unknown", "engine_confidence": 0.0,
    })
    insp = inspector.WebGLInspector(driver)
    assert insp.is_available() is False


def test_inspector_capture_short_circuits_when_absent():
    driver = _FakeDriver(script_result={
        "canvas_count": 0, "webgl_canvas_count": 0, "context_type": None,
        "engine": "unknown", "engine_confidence": 0.0,
    })
    insp = inspector.WebGLInspector(driver)
    snap = insp.capture()
    assert isinstance(snap, WebGLSnapshot)
    assert snap.detection.present is False
    assert snap.renderer == RendererInfo()  # never probed further


def test_inspector_capture_full_snapshot_when_present():
    # Every evaluate() call from every module shares this driver, so we
    # return one dict shape that satisfies whichever module happens to read
    # it (flat detection/renderer/runtime keys plus the nested locator
    # shape) — the coercion contract for each module already has its own
    # dedicated unit test above; this test only locks down that the facade
    # wires everything together into one WebGLSnapshot without raising, and
    # that capture() calls the locator exactly once (not once per facet).
    shared = _locator_raw(
        scene={"available": True, "reason": "", "engine": "threejs", "node_count": 284,
               "light_count": 14, "light_types": [], "camera_count_in_scene": 1},
    )
    shared.update({
        "canvas_count": 1, "webgl_canvas_count": 1,
        "context_type": "webgl2", "engine": "threejs", "engine_confidence": 0.9,
        "js_heap_used_bytes": None, "js_heap_total_bytes": None, "context_lost": None,
        "extensions": [], "vendor": "", "renderer_string": "",
        "antialias": False, "alpha": False, "preserve_drawing_buffer": False,
        "max_texture_size": 0, "max_vertex_attribs": 0, "drawing_buffer_width": 0,
        "drawing_buffer_height": 0, "available": True,
    })
    call_count = {"n": 0}

    class _CountingDriver(_FakeDriver):
        def evaluate(self, script, arg=None):
            call_count["n"] += 1
            return shared

    insp = inspector.WebGLInspector(_CountingDriver())
    snap = insp.capture(sample_fps=False)
    assert isinstance(snap, WebGLSnapshot)
    assert snap.detection.present is True
    assert snap.scene.node_count == 284
    d = snap.to_dict()
    assert "renderer" in d and "scene" in d and "runtime" in d
    # detection + locator + renderer-fast + runtime-sync = 4 script calls,
    # not 9 (one per facet, Phase 2's original shape) — locator runs once.
    assert call_count["n"] == 4


def test_inspector_never_raises_even_if_driver_throws():
    class _Boom:
        def evaluate(self, script, arg=None):
            raise RuntimeError("mid-navigation")

    insp = inspector.WebGLInspector(_Boom())
    assert insp.is_available() is False
    snap = insp.capture()
    assert snap.detection == WebGLDetectionResult()


# ── instrumentation ──────────────────────────────────────────────────────────
def test_instrumentation_install_coerces_ok_and_already_installed():
    assert instrumentation.install(lambda s: {"ok": True, "already_installed": False}) is True
    assert instrumentation.install(lambda s: {"ok": True, "already_installed": True}) is True
    assert instrumentation.install(lambda s: {"ok": False}) is False


def test_instrumentation_install_never_raises():
    assert instrumentation.install(_boom) is False
    assert instrumentation.install(lambda s: None) is False


def test_instrumentation_snapshot_coerces_raw_dict():
    raw = {
        "installed": True, "installed_at_ms": 1000.0, "uptime_ms": 2500.0,
        "counters": {"draw_calls": 1276, "texture_uploads": 40, "program_links": 41,
                     "buffer_writes": 27, "uniform_updates": 9000},
        "frame_count": 150, "context_lost_count": 0, "context_restored_count": 0,
        "last_context_lost_at_ms": None, "last_context_restored_at_ms": None,
    }
    snap = instrumentation.read_snapshot(lambda s: raw)
    assert snap.installed is True
    assert snap.counters.draw_calls == 1276
    assert snap.counters.uniform_updates == 9000
    assert snap.frame_count == 150


def test_instrumentation_snapshot_never_raises_and_degrades_to_inert():
    snap = instrumentation.read_snapshot(_boom)
    assert snap == instrumentation.InstrumentationSnapshot()
    assert snap.installed is False
    snap2 = instrumentation.read_snapshot(lambda s: "not a dict")
    assert snap2.installed is False


def test_instrumentation_is_installed_reflects_snapshot():
    assert instrumentation.is_installed(lambda s: {"installed": True, "counters": {}}) is True
    assert instrumentation.is_installed(lambda s: {"installed": False, "counters": {}}) is False
    assert instrumentation.is_installed(_boom) is False


def test_instrumentation_calibrate_idle_baseline_computes_rates():
    # Two snapshots 500ms apart (uptime_ms), 50 draw calls issued in between
    # by the page's own idle render loop -> 100 draw_calls/sec idle rate.
    calls = [
        {"installed": True, "uptime_ms": 1000.0,
         "counters": {"draw_calls": 100, "texture_uploads": 0, "program_links": 0,
                      "buffer_writes": 0, "uniform_updates": 0}, "frame_count": 60},
        {"installed": True, "uptime_ms": 1500.0,
         "counters": {"draw_calls": 150, "texture_uploads": 0, "program_links": 0,
                      "buffer_writes": 0, "uniform_updates": 0}, "frame_count": 90},
    ]
    call_iter = iter(calls)

    def _router(script):
        return next(call_iter)

    sleeps = []
    baseline = instrumentation.calibrate_idle_baseline(
        _router, sample_window_s=0.5, sleep_fn=lambda s: sleeps.append(s)
    )
    assert sleeps == [0.5]
    assert baseline.calibrated is True
    assert baseline.draw_calls_per_sec == 100.0
    assert baseline.frames_per_sec == 60.0


def test_instrumentation_calibrate_idle_baseline_noop_when_not_installed():
    baseline = instrumentation.calibrate_idle_baseline(
        lambda s: {"installed": False, "counters": {}}, sleep_fn=lambda s: None
    )
    assert baseline == instrumentation.IdleBaseline()
    assert baseline.calibrated is False


def test_instrumentation_calibrate_idle_baseline_never_raises():
    baseline = instrumentation.calibrate_idle_baseline(_boom, sleep_fn=lambda s: None)
    assert baseline == instrumentation.IdleBaseline()


def test_instrumentation_diff_computes_raw_delta():
    before = instrumentation.InstrumentationSnapshot(
        uptime_ms=1000.0, frame_count=60,
        counters=instrumentation.InstrumentationCounters(draw_calls=100, uniform_updates=500),
    )
    after = instrumentation.InstrumentationSnapshot(
        uptime_ms=3000.0, frame_count=180,
        counters=instrumentation.InstrumentationCounters(draw_calls=350, uniform_updates=1800),
    )
    delta = instrumentation.diff(before, after)
    assert delta.elapsed_ms == 2000.0
    assert delta.frames_elapsed == 120
    assert delta.raw.draw_calls == 250
    assert delta.raw.uniform_updates == 1300
    assert delta.baseline_adjusted is None


def test_instrumentation_diff_applies_baseline_adjustment():
    before = instrumentation.InstrumentationSnapshot(
        uptime_ms=1000.0, counters=instrumentation.InstrumentationCounters(draw_calls=100),
    )
    after = instrumentation.InstrumentationSnapshot(
        uptime_ms=3000.0, counters=instrumentation.InstrumentationCounters(draw_calls=300),
    )
    # idle rate 50 draw_calls/sec * 2s elapsed = 100 idle-attributable calls;
    # raw delta 200 - 100 = 100 attributable to something else.
    baseline = instrumentation.IdleBaseline(calibrated=True, draw_calls_per_sec=50.0)
    delta = instrumentation.diff(before, after, baseline=baseline)
    assert delta.raw.draw_calls == 200
    assert delta.baseline_adjusted["draw_calls"] == 100.0


def test_instrumentation_diff_baseline_adjustment_floors_at_zero():
    before = instrumentation.InstrumentationSnapshot(
        uptime_ms=1000.0, counters=instrumentation.InstrumentationCounters(draw_calls=100),
    )
    after = instrumentation.InstrumentationSnapshot(
        uptime_ms=2000.0, counters=instrumentation.InstrumentationCounters(draw_calls=110),
    )
    # idle rate far exceeds the raw delta -> must floor at 0, never go negative.
    baseline = instrumentation.IdleBaseline(calibrated=True, draw_calls_per_sec=1000.0)
    delta = instrumentation.diff(before, after, baseline=baseline)
    assert delta.baseline_adjusted["draw_calls"] == 0.0


# ── inspector: instrumentation wiring ───────────────────────────────────────
def test_inspector_install_instrumentation_wires_through():
    driver = _FakeDriver(script_result={"ok": True, "already_installed": False})
    insp = inspector.WebGLInspector(driver)
    assert insp.install_instrumentation() is True


def test_inspector_instrumentation_snapshot_wires_through():
    driver = _FakeDriver(script_result={
        "installed": True, "uptime_ms": 500.0,
        "counters": {"draw_calls": 10, "texture_uploads": 0, "program_links": 0,
                     "buffer_writes": 0, "uniform_updates": 0},
        "frame_count": 30, "context_lost_count": 0, "context_restored_count": 0,
    })
    insp = inspector.WebGLInspector(driver)
    snap = insp.instrumentation_snapshot()
    assert snap.installed is True
    assert snap.counters.draw_calls == 10


def test_inspector_instrumentation_never_raises_even_if_driver_throws():
    class _Boom:
        def evaluate(self, script, arg=None):
            raise RuntimeError("mid-navigation")

    insp = inspector.WebGLInspector(_Boom())
    assert insp.install_instrumentation() is False
    assert insp.is_instrumentation_installed() is False
    assert insp.instrumentation_snapshot() == instrumentation.InstrumentationSnapshot()
    assert insp.calibrate_instrumentation_baseline() == instrumentation.IdleBaseline()


def test_inspector_capture_never_calls_instrumentation_scripts():
    """capture() must remain byte-identical to its pre-instrumentation
    behavior — instrumentation is strictly opt-in, never invoked by passive
    discovery. Confirmed by asserting none of the scripts capture() sends
    contain instrumentation's own unique markers."""
    calls = []
    shared = _locator_raw()
    shared.update({
        "canvas_count": 0, "webgl_canvas_count": 0, "context_type": None,
        "engine": "unknown", "engine_confidence": 0.0,
    })

    class _RecordingDriver(_FakeDriver):
        def evaluate(self, script, arg=None):
            calls.append(script)
            return shared

    insp = inspector.WebGLInspector(_RecordingDriver())
    insp.capture()
    for script in calls:
        assert "__ucipWebglInstrumentation" not in script
