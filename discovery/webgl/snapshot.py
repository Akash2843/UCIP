"""
discovery/webgl/snapshot.py — data model for the WebGL Runtime Inspection
Layer (Phase 2: passive observation only).

Every dataclass here follows the same convention already established by
discovery/framework_detector.py (FrameworkInfo), discovery/blueprint.py
(Component, RuntimeApiInfo) and discovery/region_segmenter.py (RegionMap):
a plain dataclass, a default-constructible "nothing observed" state, and a
to_dict() for reports/GUI. Nothing here is wired into WebsiteBlueprint yet
(Phase 2 is deliberately standalone — see docs/WEBGL_INTEGRATION_PLAN.md).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class WebGLDetectionResult:
    present: bool = False
    canvas_count: int = 0
    webgl_canvas_count: int = 0
    context_type: Optional[str] = None          # "webgl" | "webgl2" | None
    engine: str = "unknown"                      # "threejs" | "babylonjs" | "generic_webgl" | "unknown"
    engine_confidence: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "present": self.present,
            "canvas_count": self.canvas_count,
            "webgl_canvas_count": self.webgl_canvas_count,
            "context_type": self.context_type,
            "engine": self.engine,
            "engine_confidence": self.engine_confidence,
        }


@dataclass
class RendererInfo:
    available: bool = False
    context_type: Optional[str] = None
    vendor: str = ""
    renderer_string: str = ""
    antialias: bool = False
    alpha: bool = False
    preserve_drawing_buffer: bool = False
    max_texture_size: int = 0
    max_vertex_attribs: int = 0
    drawing_buffer_width: int = 0
    drawing_buffer_height: int = 0
    extension_count: int = 0
    extensions: List[str] = field(default_factory=list)
    # vendor/renderer_string stay "" unless the caller opted into
    # renderer.py::read(..., include_debug_info=True) — see that module's
    # docstring for why (Phase 2.5: this specific pair of GL reads is
    # non-preemptibly slow, sometimes 30+ real seconds, under
    # headless+SwiftShader on a complex scene).
    # Best-effort, only populated when a reachable engine renderer exposes
    # its own internal diagnostic counters (e.g. Three.js's renderer.info) —
    # this is the engine's own bookkeeping, read, never written.
    draw_calls: Optional[int] = None
    triangles: Optional[int] = None
    geometries: Optional[int] = None
    textures_used: Optional[int] = None
    programs: Optional[int] = None
    stats_source: str = "unavailable"            # "unavailable" | "threejs_renderer_info"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "available": self.available,
            "context_type": self.context_type,
            "vendor": self.vendor,
            "renderer_string": self.renderer_string,
            "antialias": self.antialias,
            "alpha": self.alpha,
            "preserve_drawing_buffer": self.preserve_drawing_buffer,
            "max_texture_size": self.max_texture_size,
            "max_vertex_attribs": self.max_vertex_attribs,
            "drawing_buffer_width": self.drawing_buffer_width,
            "drawing_buffer_height": self.drawing_buffer_height,
            "extension_count": len(self.extensions),
            "extensions": self.extensions,
            "draw_calls": self.draw_calls,
            "triangles": self.triangles,
            "geometries": self.geometries,
            "textures_used": self.textures_used,
            "programs": self.programs,
            "stats_source": self.stats_source,
        }


@dataclass
class SceneInfo:
    available: bool = False
    reason: str = "no reachable scene graph"
    engine: str = ""
    node_count: int = 0
    light_count: int = 0
    light_types: List[str] = field(default_factory=list)
    camera_count_in_scene: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "available": self.available,
            "reason": self.reason,
            "engine": self.engine,
            "node_count": self.node_count,
            "light_count": self.light_count,
            "light_types": self.light_types,
            "camera_count_in_scene": self.camera_count_in_scene,
        }


@dataclass
class ActiveCameraInfo:
    name: str = ""
    position: Optional[Tuple[float, float, float]] = None
    rotation: Optional[Tuple[float, float, float]] = None
    fov: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "position": list(self.position) if self.position else None,
            "rotation": list(self.rotation) if self.rotation else None,
            "fov": self.fov,
        }


@dataclass
class CameraInfo:
    available: bool = False
    reason: str = "no reachable camera"
    engine: str = ""
    camera_names: List[str] = field(default_factory=list)
    active: Optional[ActiveCameraInfo] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "available": self.available,
            "reason": self.reason,
            "engine": self.engine,
            "camera_count": len(self.camera_names),
            "camera_names": self.camera_names,
            "active_camera": self.active.to_dict() if self.active else None,
        }


@dataclass
class MeshSummary:
    available: bool = False
    reason: str = "no reachable scene graph"
    count: int = 0
    names: List[str] = field(default_factory=list)     # truncated, best-effort
    total_vertices: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "available": self.available,
            "reason": self.reason,
            "count": self.count,
            "names": self.names,
            "total_vertices": self.total_vertices,
        }


@dataclass
class MaterialSummary:
    available: bool = False
    reason: str = "no reachable scene graph"
    count: int = 0
    types: List[str] = field(default_factory=list)      # distinct material type names observed

    def to_dict(self) -> Dict[str, Any]:
        return {
            "available": self.available,
            "reason": self.reason,
            "count": self.count,
            "types": self.types,
        }


@dataclass
class TextureSummary:
    available: bool = False
    reason: str = "no reachable renderer or scene graph"
    count: int = 0
    source: str = "unavailable"                          # "threejs_renderer_info" | "scene_walk" | "unavailable"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "available": self.available,
            "reason": self.reason,
            "count": self.count,
            "source": self.source,
        }


@dataclass
class AnimationClipInfo:
    name: str = ""
    playing: bool = False
    progress: Optional[float] = None   # 0.0-1.0, None if not derivable

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "playing": self.playing, "progress": self.progress}


@dataclass
class AnimationSummary:
    available: bool = False
    reason: str = "no reachable animation mixer"
    clips: List[AnimationClipInfo] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "available": self.available,
            "reason": self.reason,
            "clip_count": len(self.clips),
            "playing_count": sum(1 for c in self.clips if c.playing),
            "clips": [c.to_dict() for c in self.clips],
        }


@dataclass
class RuntimeStatistics:
    fps_estimate: Optional[float] = None
    frames_sampled: int = 0
    fps_source: str = "unavailable"        # "raf_sample" | "unavailable"
    js_heap_used_bytes: Optional[int] = None
    js_heap_total_bytes: Optional[int] = None
    memory_source: str = "unavailable"     # "performance.memory (JS heap, not GPU)" | "unavailable"
    context_lost: Optional[bool] = None    # gl.isContextLost() at capture time, None if no context found

    def to_dict(self) -> Dict[str, Any]:
        return {
            "fps_estimate": self.fps_estimate,
            "frames_sampled": self.frames_sampled,
            "fps_source": self.fps_source,
            "js_heap_used_bytes": self.js_heap_used_bytes,
            "js_heap_total_bytes": self.js_heap_total_bytes,
            "memory_source": self.memory_source,
            "context_lost": self.context_lost,
        }


@dataclass
class WebGLSnapshot:
    detection: WebGLDetectionResult = field(default_factory=WebGLDetectionResult)
    renderer: RendererInfo = field(default_factory=RendererInfo)
    scene: SceneInfo = field(default_factory=SceneInfo)
    camera: CameraInfo = field(default_factory=CameraInfo)
    meshes: MeshSummary = field(default_factory=MeshSummary)
    materials: MaterialSummary = field(default_factory=MaterialSummary)
    textures: TextureSummary = field(default_factory=TextureSummary)
    animations: AnimationSummary = field(default_factory=AnimationSummary)
    runtime: RuntimeStatistics = field(default_factory=RuntimeStatistics)
    captured_at: datetime = field(default_factory=datetime.now)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "captured_at": self.captured_at.isoformat(),
            "detection": self.detection.to_dict(),
            "renderer": self.renderer.to_dict(),
            "scene": self.scene.to_dict(),
            "camera": self.camera.to_dict(),
            "meshes": self.meshes.to_dict(),
            "materials": self.materials.to_dict(),
            "textures": self.textures.to_dict(),
            "animations": self.animations.to_dict(),
            "runtime": self.runtime.to_dict(),
        }
