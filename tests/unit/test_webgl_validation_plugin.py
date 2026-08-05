"""Unit tests — plugins/validators/webgl.py::WebGLRuntimePlugin.

Exercises the plugin's own PASS/WARNING/FAIL/SKIP mapping logic in
isolation, against WebGLSnapshot objects built directly (the exact
dataclasses discovery/webgl/inspector.py::WebGLInspector.capture() already
returns) rather than a live Selenium driver — the underlying discovery
layer itself is already covered by tests/unit/test_webgl_inspector.py.
"""
from __future__ import annotations

from discovery.blueprint import Component
from discovery.webgl.snapshot import (
    AnimationSummary, CameraInfo, MaterialSummary, MeshSummary, RendererInfo,
    RuntimeStatistics, SceneInfo, TextureSummary, WebGLDetectionResult,
    WebGLSnapshot,
)
from plugins.validators import webgl as webgl_plugin


class _FakeInspector:
    def __init__(self, snapshot, available=True):
        self._snapshot = snapshot
        self._available = available

    def is_available(self):
        return self._available

    def capture(self, sample_fps=True, include_renderer_debug_info=False):
        return self._snapshot


def _component():
    return Component(kind="webgl_runtime", source="runtime", count=1, label="WEBGL_RUNTIME")


def _by_name(checks):
    return {c["name"]: c for c in checks}


def _healthy_snapshot(**overrides):
    base = dict(
        detection=WebGLDetectionResult(present=True, webgl_canvas_count=1, engine="threejs"),
        renderer=RendererInfo(available=True, context_type="webgl2",
                               draw_calls=42, stats_source="threejs_renderer_info"),
        scene=SceneInfo(available=True, node_count=10, engine="threejs"),
        camera=CameraInfo(),
        meshes=MeshSummary(available=True, count=5),
        materials=MaterialSummary(),
        textures=TextureSummary(),
        animations=AnimationSummary(),
        runtime=RuntimeStatistics(context_lost=False),
    )
    base.update(overrides)
    return WebGLSnapshot(**base)


# ── precheck ──────────────────────────────────────────────────────────────
def test_precheck_fails_when_no_webgl_context(monkeypatch):
    monkeypatch.setattr(
        webgl_plugin, "WebGLInspector",
        lambda driver, *a, **k: _FakeInspector(WebGLSnapshot(), available=False))
    plugin = webgl_plugin.WebGLRuntimePlugin()
    result = plugin.precheck(driver=object(), component=_component())
    assert result.ok is False
    assert "no live WebGL" in result.reason


def test_precheck_ok_when_webgl_context_present(monkeypatch):
    monkeypatch.setattr(
        webgl_plugin, "WebGLInspector",
        lambda driver, *a, **k: _FakeInspector(WebGLSnapshot(), available=True))
    plugin = webgl_plugin.WebGLRuntimePlugin()
    assert plugin.precheck(driver=object(), component=_component()).ok is True


# ── run(): context vanished between precheck and run ────────────────────────
def test_run_reports_fail_when_context_vanished(monkeypatch):
    snapshot = WebGLSnapshot(detection=WebGLDetectionResult(present=False))
    monkeypatch.setattr(webgl_plugin, "WebGLInspector",
                         lambda driver, *a, **k: _FakeInspector(snapshot))
    plugin = webgl_plugin.WebGLRuntimePlugin()
    checks = plugin.run(driver=object(), logger=None, component=_component())
    assert len(checks) == 1
    assert checks[0]["name"] == "webgl_context"
    assert checks[0]["status"] == "FAIL"


# ── run(): healthy snapshot ──────────────────────────────────────────────────
def test_run_all_pass_on_healthy_snapshot(monkeypatch):
    monkeypatch.setattr(webgl_plugin, "WebGLInspector",
                         lambda driver, *a, **k: _FakeInspector(_healthy_snapshot()))
    plugin = webgl_plugin.WebGLRuntimePlugin()
    checks = _by_name(plugin.run(driver=object(), logger=None, component=_component()))
    assert checks["webgl_context"]["status"] == "PASS"
    assert checks["context_not_lost"]["status"] == "PASS"
    assert checks["renderer_reachable"]["status"] == "PASS"
    assert checks["scene_graph_reachable"]["status"] == "PASS"
    assert checks["meshes_present"]["status"] == "PASS"
    assert checks["draw_calls_observed"]["status"] == "PASS"


# ── run(): context-lost tri-state ────────────────────────────────────────────
def test_run_fails_on_lost_context(monkeypatch):
    snapshot = _healthy_snapshot(runtime=RuntimeStatistics(context_lost=True))
    monkeypatch.setattr(webgl_plugin, "WebGLInspector",
                         lambda driver, *a, **k: _FakeInspector(snapshot))
    plugin = webgl_plugin.WebGLRuntimePlugin()
    checks = _by_name(plugin.run(driver=object(), logger=None, component=_component()))
    assert checks["context_not_lost"]["status"] == "FAIL"


def test_run_skips_context_lost_when_unreadable(monkeypatch):
    snapshot = _healthy_snapshot(runtime=RuntimeStatistics(context_lost=None))
    monkeypatch.setattr(webgl_plugin, "WebGLInspector",
                         lambda driver, *a, **k: _FakeInspector(snapshot))
    plugin = webgl_plugin.WebGLRuntimePlugin()
    checks = _by_name(plugin.run(driver=object(), logger=None, component=_component()))
    assert checks["context_not_lost"]["status"] == "SKIP"


# ── run(): scene/meshes only judged when scene itself is reachable ──────────
def test_run_skips_scene_and_meshes_when_scene_unreachable(monkeypatch):
    snapshot = _healthy_snapshot(
        scene=SceneInfo(available=False, reason="no reachable scene graph"),
        meshes=MeshSummary(available=True, count=99),  # must be ignored: scene gates this
    )
    monkeypatch.setattr(webgl_plugin, "WebGLInspector",
                         lambda driver, *a, **k: _FakeInspector(snapshot))
    plugin = webgl_plugin.WebGLRuntimePlugin()
    checks = _by_name(plugin.run(driver=object(), logger=None, component=_component()))
    assert checks["scene_graph_reachable"]["status"] == "SKIP"
    assert checks["meshes_present"]["status"] == "SKIP"


def test_run_warns_on_zero_meshes_when_scene_reachable(monkeypatch):
    snapshot = _healthy_snapshot(meshes=MeshSummary(available=True, count=0))
    monkeypatch.setattr(webgl_plugin, "WebGLInspector",
                         lambda driver, *a, **k: _FakeInspector(snapshot))
    plugin = webgl_plugin.WebGLRuntimePlugin()
    checks = _by_name(plugin.run(driver=object(), logger=None, component=_component()))
    assert checks["meshes_present"]["status"] == "WARNING"


def test_run_skips_meshes_when_mesh_read_itself_unavailable(monkeypatch):
    snapshot = _healthy_snapshot(
        meshes=MeshSummary(available=False, reason="mesh walk failed"))
    monkeypatch.setattr(webgl_plugin, "WebGLInspector",
                         lambda driver, *a, **k: _FakeInspector(snapshot))
    plugin = webgl_plugin.WebGLRuntimePlugin()
    checks = _by_name(plugin.run(driver=object(), logger=None, component=_component()))
    assert checks["scene_graph_reachable"]["status"] == "PASS"
    assert checks["meshes_present"]["status"] == "SKIP"
    assert checks["meshes_present"]["reason"] == "mesh walk failed"


# ── run(): renderer reachability ─────────────────────────────────────────────
def test_run_warns_on_renderer_unreachable(monkeypatch):
    snapshot = _healthy_snapshot(renderer=RendererInfo(available=False))
    monkeypatch.setattr(webgl_plugin, "WebGLInspector",
                         lambda driver, *a, **k: _FakeInspector(snapshot))
    plugin = webgl_plugin.WebGLRuntimePlugin()
    checks = _by_name(plugin.run(driver=object(), logger=None, component=_component()))
    assert checks["renderer_reachable"]["status"] == "WARNING"


# ── run(): draw calls ─────────────────────────────────────────────────────────
def test_run_skips_draw_calls_when_unavailable(monkeypatch):
    snapshot = _healthy_snapshot(
        renderer=RendererInfo(available=True, draw_calls=None, stats_source="unavailable"))
    monkeypatch.setattr(webgl_plugin, "WebGLInspector",
                         lambda driver, *a, **k: _FakeInspector(snapshot))
    plugin = webgl_plugin.WebGLRuntimePlugin()
    checks = _by_name(plugin.run(driver=object(), logger=None, component=_component()))
    assert checks["draw_calls_observed"]["status"] == "SKIP"


def test_run_warns_on_zero_draw_calls(monkeypatch):
    snapshot = _healthy_snapshot(
        renderer=RendererInfo(available=True, draw_calls=0, stats_source="threejs_renderer_info"))
    monkeypatch.setattr(webgl_plugin, "WebGLInspector",
                         lambda driver, *a, **k: _FakeInspector(snapshot))
    plugin = webgl_plugin.WebGLRuntimePlugin()
    checks = _by_name(plugin.run(driver=object(), logger=None, component=_component()))
    assert checks["draw_calls_observed"]["status"] == "WARNING"


# ── never installs Runtime Instrumentation ───────────────────────────────────
def test_run_never_touches_instrumentation(monkeypatch):
    """The WebGL Validation Layer uses only passive discovery (capture()) —
    Runtime Instrumentation (discovery/webgl/instrumentation.py) remains a
    separate, opt-in capability this plugin must never install as a side
    effect of validation."""
    calls = []

    class _TrackedInspector(_FakeInspector):
        def __getattribute__(self, name):
            if name in ("install_instrumentation", "instrumentation_snapshot",
                        "calibrate_instrumentation_baseline"):
                calls.append(name)
            return object.__getattribute__(self, name)

    monkeypatch.setattr(
        webgl_plugin, "WebGLInspector",
        lambda driver, *a, **k: _TrackedInspector(_healthy_snapshot()))
    plugin = webgl_plugin.WebGLRuntimePlugin()
    plugin.run(driver=object(), logger=None, component=_component())
    assert calls == []


# ── registration ──────────────────────────────────────────────────────────────
def test_plugin_registered_for_webgl_runtime_kind():
    import plugins  # noqa: F401  (triggers registration)
    from plugins.registry import PluginRegistry
    assert "webgl_runtime" in PluginRegistry.all_kinds()
    handlers = PluginRegistry.plugins_for("webgl_runtime")
    assert any(isinstance(p, webgl_plugin.WebGLRuntimePlugin) for p in handlers)
