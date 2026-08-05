"""
discovery/webgl/inspector.py — WebGLInspector, the single public facade for
this package.

Nothing outside discovery/webgl/ should import any of the other modules in
this package directly — this is the one class a future discovery phase,
plugin, verification channel, GUI panel, or (today, Phase 2) the standalone
debug tool (tools/webgl_inspect.py) should use.

Every per-concern read is wrapped in its own try/except here, in addition to
each module's own internal never-raise contract — defense in depth, so one
unexpectedly-failing concern (e.g. a pathological scene graph that trips an
unforeseen coercion bug) degrades only that one field to its default value
instead of losing the rest of the snapshot.
"""
from __future__ import annotations

from typing import Any, Optional

from discovery.webgl import animation as _animation
from discovery.webgl import bridge
from discovery.webgl import camera as _camera
from discovery.webgl import detector as _detector
from discovery.webgl import instrumentation as _instrumentation
from discovery.webgl import locator as _locator
from discovery.webgl import material as _material
from discovery.webgl import mesh as _mesh
from discovery.webgl import renderer as _renderer
from discovery.webgl import runtime as _runtime
from discovery.webgl import scene as _scene
from discovery.webgl import texture as _texture
from discovery.webgl.snapshot import (
    AnimationSummary, CameraInfo, MaterialSummary, MeshSummary,
    RendererInfo, RuntimeStatistics, SceneInfo, TextureSummary,
    WebGLDetectionResult, WebGLSnapshot,
)

_FPS_TIMEOUT_S = 1.5


class WebGLInspector:
    """Passive, read-only WebGL runtime discovery, plus opt-in Runtime
    Instrumentation (discovery/webgl/instrumentation.py) — install_
    instrumentation()/instrumentation_snapshot()/etc below. Instrumentation
    is never invoked by capture() or any other passive-discovery method;
    it is a separate, explicitly-opted-into capability, and is not wired
    into Validation, FOVE, GUI, or Reports (see docs/WEBGL_INTEGRATION_PLAN.md
    for what a future, separately-approved phase would add)."""

    def __init__(self, driver: Any, logger: Optional[Any] = None) -> None:
        self._driver = driver
        self._logger = logger
        self._js_exec = bridge.make_js_exec(driver)

    # ── Cheap pre-check ──────────────────────────────────────────────────
    def is_available(self) -> bool:
        """True if a live WebGL context exists anywhere on the page. Callers
        should skip the rest of this package's work when this is False."""
        return self._safe(lambda: _detector.detect(self._js_exec).present, False)

    # ── Per-concern reads (CLAUDE.md's named API surface) ───────────────
    def detection(self) -> WebGLDetectionResult:
        return self._safe(lambda: _detector.detect(self._js_exec), WebGLDetectionResult())

    def renderer_info(self, include_debug_info: bool = False) -> RendererInfo:
        """include_debug_info=True additionally attempts GPU vendor/
        renderer identification strings — off by default because Phase 2.5
        proved this specific read can cost 30+ real seconds, non-
        preemptibly, under headless+SwiftShader on a complex scene. See
        discovery/webgl/renderer.py's module docstring."""
        return self._safe(
            lambda: _renderer.read(self._js_exec, include_debug_info=include_debug_info),
            RendererInfo(),
        )

    def scene_info(self) -> SceneInfo:
        return self._safe(lambda: _scene.read(self._js_exec), SceneInfo())

    def camera_info(self) -> CameraInfo:
        return self._safe(lambda: _camera.read(self._js_exec), CameraInfo())

    def mesh_info(self) -> MeshSummary:
        return self._safe(lambda: _mesh.read(self._js_exec), MeshSummary())

    def material_info(self) -> MaterialSummary:
        return self._safe(lambda: _material.read(self._js_exec), MaterialSummary())

    def texture_info(self) -> TextureSummary:
        return self._safe(lambda: _texture.read(self._js_exec), TextureSummary())

    def animation_info(self) -> AnimationSummary:
        return self._safe(lambda: _animation.read(self._js_exec), AnimationSummary())

    def runtime_statistics(self, sample_fps: bool = True) -> RuntimeStatistics:
        js_exec_async = (
            (lambda script: bridge.call_async(self._driver, script, timeout_s=_FPS_TIMEOUT_S))
            if sample_fps else None
        )
        return self._safe(lambda: _runtime.read(self._js_exec, js_exec_async), RuntimeStatistics())

    # ── Runtime Instrumentation (opt-in; never called by capture()) ─────
    def install_instrumentation(self) -> bool:
        """Wraps WebGLRenderingContext/WebGL2RenderingContext prototype
        methods for observation only (draw calls, texture uploads, program
        links, buffer writes, uniform updates), plus context-lost/restored
        listeners and a continuous requestAnimationFrame frame counter. See
        discovery/webgl/instrumentation.py's module docstring for the full
        safety design. Idempotent — safe to call more than once. Never
        raises; returns False on failure."""
        return self._safe(lambda: _instrumentation.install(self._js_exec), False)

    def is_instrumentation_installed(self) -> bool:
        return self._safe(lambda: _instrumentation.is_installed(self._js_exec), False)

    def instrumentation_snapshot(self) -> _instrumentation.InstrumentationSnapshot:
        """Current cumulative counters since install_instrumentation() was
        called. Returns an all-inert snapshot (installed=False) if
        instrumentation was never installed this session."""
        return self._safe(
            lambda: _instrumentation.read_snapshot(self._js_exec),
            _instrumentation.InstrumentationSnapshot(),
        )

    def calibrate_instrumentation_baseline(self, sample_window_s: float = 0.5) -> _instrumentation.IdleBaseline:
        """Blocks for sample_window_s (real time.sleep) to measure the
        scene's own ambient/idle counter growth rate — see instrumentation.
        py's module docstring for why this matters before treating a raw
        counter delta as evidence of a specific action's effect. No-op
        (returns an uncalibrated IdleBaseline) if instrumentation was never
        installed."""
        return self._safe(
            lambda: _instrumentation.calibrate_idle_baseline(self._js_exec, sample_window_s=sample_window_s),
            _instrumentation.IdleBaseline(),
        )

    # ── Composite capture ────────────────────────────────────────────────
    def capture(self, sample_fps: bool = True, include_renderer_debug_info: bool = False) -> WebGLSnapshot:
        """One full, best-effort snapshot. Each field degrades
        independently — a WebGL-absent page returns a snapshot whose
        `detection.present` is False and every other field at its inert
        default, not an exception.

        Runs the shared runtime locator (discovery/webgl/locator.py)
        exactly once and reuses its result for scene/camera/meshes/
        materials/textures/animations and the renderer's bonus counters —
        unlike calling scene_info()/camera_info()/etc individually (each of
        which runs its own fresh locator search), this is the optimized,
        single-search path and is what routine/automatic callers should
        use.

        include_renderer_debug_info=True additionally attempts GPU vendor/
        renderer identification strings — off by default; see
        renderer_info()'s docstring. Leave this False for any routine/
        automatic capture; only set True for a deliberate, human-initiated
        diagnostic run willing to wait potentially 30+ real seconds on a
        complex scene under headless+SwiftShader."""
        detection = self.detection()
        if not detection.present:
            return WebGLSnapshot(detection=detection)

        loc = self._safe(lambda: _locator.discover(self._js_exec), _locator.LocatorResult.empty())
        renderer = self._safe(
            lambda: _renderer.read(
                self._js_exec, include_debug_info=include_renderer_debug_info, _locator_result=loc
            ),
            RendererInfo(),
        )
        return WebGLSnapshot(
            detection=detection,
            renderer=renderer,
            scene=loc.scene,
            camera=loc.camera,
            meshes=loc.meshes,
            materials=loc.materials,
            textures=loc.textures,
            animations=loc.animations,
            runtime=self.runtime_statistics(sample_fps=sample_fps),
        )

    # ── Internal ─────────────────────────────────────────────────────────
    def _safe(self, fn, default):
        try:
            return fn()
        except Exception as exc:
            if self._logger is not None:
                try:
                    self._logger.warning(f"WebGLInspector: probe failed, degrading to default: {exc}")
                except Exception:
                    pass
            return default
