"""
discovery/webgl — WebGL Runtime Inspection Layer.

Passive discovery (detector/renderer/scene/camera/mesh/material/texture/
animation/runtime/locator) is read-only: it never wraps a WebGL prototype
method, never installs a persistent hook, and never changes page or
framework behavior. Runtime Instrumentation (instrumentation.py) is the one
opt-in exception, cooperative-wraps WebGL context methods for observation
only, and is never called by capture() or component_classifier.py's probe.

WebGL Validation Layer: component_classifier.py calls detector.detect()
directly (the only cross-package call from outside discovery/webgl/) to
evidence-gate injecting a "webgl_runtime" Component, and
plugins/validators/webgl.py::WebGLRuntimePlugin turns WebGLInspector.
capture() into PASS/WARNING/FAIL/SKIP checks for it. discovery/verification.py
DOES read a live webgl_scene value unconditionally as one of its FOVE
evidence channels (NUMERIC_CHANNELS['webgl_scene'], VerificationEngine.
_ensure_webgl_checked()) — this was wired in after this docstring was
originally written; see docs/PROJECT_STATUS_FINAL.md for the current,
authoritative status and docs/WEBGL_INTEGRATION_PLAN.md for what remains
unbuilt (a dedicated blueprint.webgl field, discovery-pipeline phase, and
config flag — the FOVE wiring itself is not among those gaps).

Public entry point: `discovery.webgl.inspector.WebGLInspector`.
"""
