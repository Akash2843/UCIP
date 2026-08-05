"""
plugins/validators/webgl.py — WebGL Validation Layer.

Handles the "webgl_runtime" component kind component_classifier.py injects
whenever a live WebGL context is confirmed present on the page (evidence-
gated the same way runtime_api is — never assumed). Turns the WebGL Runtime
Layer's passive discovery (discovery/webgl/inspector.py::WebGLInspector)
into PASS/WARNING/FAIL/SKIP checks in the same shape every other plugin
already returns, so it needs zero reporter/GUI changes to show up in a
variant's modules.

Read-only, same as every WebGL Runtime Layer phase so far: uses only
WebGLInspector.capture() (passive discovery), never install_instrumentation()
(discovery/webgl/instrumentation.py). Wiring these checks into the FOVE
self-consistency oracle (discovery/verification.py's CHANNEL_WEIGHTS) is a
separate, not-yet-approved phase — this plugin stands on its own, exactly
like runtime_api's checks stood on their own before functional_outcome
reconciliation existed.

False Pass Prevention: a check reports SKIP, with a specific reason,
whenever the underlying data was never discovered — never a fabricated
PASS. Scene/mesh/draw-call checks are only judged when their prerequisite
was itself reachable (an unreachable scene graph says nothing about
whether it "should" have meshes); this mirrors discovery/webgl/locator.py's
own three-way available/reason/data contract rather than inventing a new
one. Nothing here encodes an assumption about how many meshes, materials,
or draw calls a "correct" scene should have — no OEM-specific threshold.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from discovery.blueprint import Component
from discovery.webgl.inspector import WebGLInspector
from plugins.base import PreconditionResult, ValidationPlugin
from plugins.registry import register_plugin


@register_plugin
class WebGLRuntimePlugin(ValidationPlugin):
    kinds = ["webgl_runtime"]
    name = "webgl_runtime"
    priority = 92  # alongside runtime_api (90)/compare (95) — near end of the per-variant loop

    def precheck(self, driver, component: Component,
                 context: Optional[Dict[str, Any]] = None) -> PreconditionResult:
        # Re-confirms live, same "checked twice — once to plan, once to run"
        # discipline component_classifier.py's own module docstring
        # documents for every other pattern-discovered kind.
        if not WebGLInspector(driver).is_available():
            return PreconditionResult(False, "no live WebGL context found on this page")
        return PreconditionResult(True)

    def run(self, driver, logger, component: Component, variant: str = "",
            context: Optional[Dict[str, Any]] = None) -> Any:
        snapshot = WebGLInspector(driver, logger).capture(sample_fps=False)
        checks: List[Dict[str, Any]] = []

        if not snapshot.detection.present:
            return [{"name": "webgl_context", "status": "FAIL",
                     "reason": "a WebGL context was discovered earlier but is no "
                               "longer present on this page"}]
        checks.append({
            "name": "webgl_context", "status": "PASS",
            "actual": f"{snapshot.detection.webgl_canvas_count} canvas(es), "
                      f"engine={snapshot.detection.engine}",
        })

        lost = snapshot.runtime.context_lost
        if lost is True:
            checks.append({"name": "context_not_lost", "status": "FAIL",
                            "reason": "gl.isContextLost() reported true"})
        elif lost is False:
            checks.append({"name": "context_not_lost", "status": "PASS"})
        else:
            checks.append({"name": "context_not_lost", "status": "SKIP",
                            "reason": "context-lost state could not be read"})

        if snapshot.renderer.available:
            checks.append({"name": "renderer_reachable", "status": "PASS",
                            "actual": f"context_type={snapshot.renderer.context_type}"})
        else:
            checks.append({"name": "renderer_reachable", "status": "WARNING",
                            "reason": "a WebGL context exists but its rendering "
                                      "context details could not be read"})

        if snapshot.scene.available:
            checks.append({"name": "scene_graph_reachable", "status": "PASS",
                            "actual": f"{snapshot.scene.node_count} node(s), "
                                      f"engine={snapshot.scene.engine}"})
            if snapshot.meshes.available:
                if snapshot.meshes.count > 0:
                    checks.append({"name": "meshes_present", "status": "PASS",
                                    "actual": f"{snapshot.meshes.count} mesh(es)"})
                else:
                    checks.append({"name": "meshes_present", "status": "WARNING",
                                    "reason": "scene graph is reachable but reports "
                                              "zero meshes"})
            else:
                checks.append({"name": "meshes_present", "status": "SKIP",
                                "reason": snapshot.meshes.reason})
        else:
            checks.append({"name": "scene_graph_reachable", "status": "SKIP",
                            "reason": snapshot.scene.reason})
            checks.append({"name": "meshes_present", "status": "SKIP",
                            "reason": "scene graph not reachable"})

        if snapshot.renderer.draw_calls is not None:
            if snapshot.renderer.draw_calls > 0:
                checks.append({"name": "draw_calls_observed", "status": "PASS",
                                "actual": str(snapshot.renderer.draw_calls)})
            else:
                checks.append({"name": "draw_calls_observed", "status": "WARNING",
                                "reason": "renderer reported zero draw calls on its "
                                          "most recent frame"})
        else:
            checks.append({"name": "draw_calls_observed", "status": "SKIP",
                            "reason": f"draw call count unavailable "
                                      f"(source={snapshot.renderer.stats_source})"})

        return checks
