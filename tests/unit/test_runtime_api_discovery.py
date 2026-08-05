"""Unit tests — Runtime API Discovery (Phase 3): universal detector,
generalized inventory, detector-based prober, and the API-method matcher."""
import json
import re

from discovery.api_variant_picker import _METHOD_PATTERN
from discovery.one3d_inventory import One3DInventory, RuntimeApiInventory, enumerate_api
from discovery.one3d_prober import probe
from discovery.runtime_api import detector

_GETTER_CALL_RE = re.compile(r'window\[(".*?")\]\[(".*?")\]\(\)')


# ── Universal detector ───────────────────────────────────────────────────────
def test_detect_parses_ranked_candidates():
    raw = [{"name": "MyConfigurator3D", "score": 9, "method_count": 40},
           {"name": "t", "score": 5, "method_count": 22}]
    out = detector.detect(lambda s, *a: raw)
    assert [c.name for c in out] == ["MyConfigurator3D", "t"]
    assert out[0].score == 9 and out[0].method_count == 40


def test_detect_never_raises_and_filters_junk():
    def _boom(script, *a):
        raise RuntimeError("no page")
    assert detector.detect(_boom) == []
    assert detector.detect(lambda s, *a: "junk") == []
    assert detector.detect(lambda s, *a: [{"score": 3}, {"name": "ok", "score": 4}]) \
        == [detector.ApiCandidate(name="ok", score=4, method_count=0)]


def test_detector_js_is_vendor_free():
    """The detection payload must contain zero vendor globals or alias
    lists — detection is vocabulary-heuristic only (audit L4)."""
    js = detector._DETECT_JS
    for forbidden in ("ONE3D", "one3d", "'t'", "toggleDoors", "nexa", "msil"):
        assert forbidden not in js, f"vendor token '{forbidden}' in detector JS"


def test_detect_js_uses_a_wall_clock_budget_not_an_object_count_cap():
    """Confirmed live: a real runtime API sat at index 1256 of 1303 total
    window globals on a heavily-instrumented commercial page — past the
    former MAX_GLOBALS=800 cap, making the scan structurally blind to it
    regardless of how long the caller waited (the object was never even
    reached). A page's third-party ad/analytics/CDN footprint can vary
    session-to-session, so any fixed count is a landmine a future page can
    just as easily hit again; a wall-clock budget adapts to however many
    globals a given page actually has instead."""
    js = detector._DETECT_JS
    assert "MAX_GLOBALS" not in js
    assert "performance.now()" in js
    assert "SCAN_BUDGET_MS" in js


def test_detect_js_scan_budget_is_a_few_hundred_ms():
    """Pins the specific budget value so a change to it is a deliberate,
    reviewed edit rather than an accidental drift."""
    import re
    m = re.search(r"const SCAN_BUDGET_MS = (\d+);", detector._DETECT_JS)
    assert m is not None
    assert m.group(1) == "400"


def test_ensure_legacy_alias_only_when_needed():
    calls = []
    detector.ensure_legacy_alias(lambda s: calls.append(s), "MyApi")
    assert len(calls) == 1 and '"MyApi"' in calls[0]

    calls.clear()
    detector.ensure_legacy_alias(lambda s: calls.append(s), "ONE3D")
    detector.ensure_legacy_alias(lambda s: calls.append(s), "")
    assert calls == []          # already canonical / nothing found


# ── Inventory (generalized) ──────────────────────────────────────────────────
def test_enumerate_api_builds_inventory_for_any_global():
    captured = {}

    def _exec(script):
        captured["script"] = script
        return {"methods": ["changeVariant", "getColorList"], "properties": ["version"]}

    inv = enumerate_api(_exec, global_name="MyApi")
    assert '"MyApi"' in captured["script"]
    assert inv.has("changeVariant") and inv.has("version")
    assert not inv.has("toggleDoors")
    assert inv.to_dict()["method_count"] == 2
    assert RuntimeApiInventory is One3DInventory   # vendor-neutral alias


def test_enumerate_api_absent_or_broken_returns_none():
    assert enumerate_api(lambda s, *a: None) is None

    def _boom(script, *a):
        raise RuntimeError("no page")
    assert enumerate_api(_boom) is None


# ── Prober (detector-based, inventory-gated) ─────────────────────────────────
def _prober_router(candidates=None, methods=(), variant_list=None,
                   color_list=None, cameras=None, getter_raises=False):
    state = {"getter_calls": []}

    def _exec(script):
        if "__UCIP_API_DETECT__" in script:
            return list(candidates or [])
        if "__UCIP_API_ALIAS__" in script:
            return True
        if "__UCIP_API_ENUMERATE__" in script:
            return {"methods": list(methods), "properties": []}
        if "__UCIP_API_GETTER__" in script:
            m = _GETTER_CALL_RE.search(script)
            global_name, method_name = json.loads(m.group(1)), json.loads(m.group(2))
            state["getter_calls"].append((global_name, method_name))
            if getter_raises:
                raise RuntimeError("getter blew up")
            low = method_name.lower()
            if "variant" in low:
                return variant_list
            if "color" in low or "colour" in low:
                return color_list
            if "camera" in low or "view" in low:
                return cameras
        return None

    _exec.state = state
    return _exec


def test_probe_absent_api():
    info = probe(_prober_router(candidates=[]))
    assert info.present is False
    assert info.global_name == "" and info.inventory is None


def test_probe_detects_any_global_and_gates_getters_on_inventory():
    router = _prober_router(
        candidates=[{"name": "Visualizer3D", "score": 7, "method_count": 30}],
        methods=["changeVariant", "getVariantList", "getColorList", "getCameraList"],
        variant_list=["V1", {"name": "V2"}, {"id": "V3"}],
        color_list=["red", "blue"],
        cameras={"front": 1, "rear": 2},
    )
    info = probe(router)
    assert info.present is True
    assert info.global_name == "Visualizer3D"
    assert info.alias == "Visualizer3D"
    assert info.detection == "heuristic_scan" and info.score == 7
    assert info.variant_list == ["V1", "V2", "V3"]
    assert len(info.color_list) == 2
    assert info.camera_count == 2
    # every getter call addressed the DETECTED global, not a literal
    assert all(args[0] == "Visualizer3D" for args in router.state["getter_calls"])


def test_probe_never_calls_getters_missing_from_inventory():
    """Audit L6: seed getters are inventory-gated — an API without
    getVariantList-shaped methods gets ZERO getter calls."""
    router = _prober_router(
        candidates=[{"name": "Api", "score": 4, "method_count": 8}],
        methods=["changeVariant", "toggleLights"],     # no list getters at all
    )
    info = probe(router)
    assert info.present is True
    assert info.variant_list == [] and info.color_list == []
    assert router.state["getter_calls"] == []


def test_probe_finds_getters_by_generic_pattern():
    """A differently-named API (fetch-style naming) still yields its
    variant list via the generic getter pattern, not an exact literal."""
    router = _prober_router(
        candidates=[{"name": "Api", "score": 4, "method_count": 8}],
        methods=["getAllVariants", "changeVariant"],
        variant_list=["A", "B"],
    )
    info = probe(router)
    assert info.variant_list == ["A", "B"]


def test_probe_getter_that_throws_is_not_fatal():
    router = _prober_router(
        candidates=[{"name": "Api", "score": 4, "method_count": 8}],
        methods=["getVariantList"],
        getter_raises=True,
    )
    info = probe(router)
    assert info.present is True
    assert info.variant_list == []      # absent data, never an exception


def test_probe_no_retry_when_no_canvas_present():
    """A DOM-only page (no <canvas>) must never pay the retry cost — same
    instant single-check behavior as before this existed."""
    calls = {"detect": 0, "canvas_check": 0, "slept": False}

    def _exec(script, *args):
        if "__UCIP_API_DETECT__" in script:
            calls["detect"] += 1
            return []
        if "__UCIP_API_CANVAS_HINT__" in script:
            calls["canvas_check"] += 1
            return False
        return None

    import discovery.one3d_prober as prober_module

    orig_sleep = prober_module.time.sleep
    prober_module.time.sleep = lambda s: calls.__setitem__("slept", True)
    try:
        info = probe(_exec)
    finally:
        prober_module.time.sleep = orig_sleep

    assert info.present is False
    assert calls["detect"] == 1        # exactly one attempt, no retry loop
    assert calls["canvas_check"] == 1
    assert calls["slept"] is False


def test_probe_retries_and_finds_a_slow_populating_api_when_canvas_present():
    """Confirmed live behavior: a real runtime API can take several seconds
    past its <canvas> first appearing to finish attaching its method
    surface. detect() returning empty on attempt 1 with a canvas present
    must not be the final answer."""
    state = {"detect_calls": 0}

    def _exec(script, *args):
        if "__UCIP_API_DETECT__" in script:
            state["detect_calls"] += 1
            if state["detect_calls"] < 3:
                return []
            return [{"name": "SlowEngine3D", "score": 5, "method_count": 12}]
        if "__UCIP_API_CANVAS_HINT__" in script:
            return True
        if "__UCIP_API_ALIAS__" in script:
            return True
        if "__UCIP_API_ENUMERATE__" in script:
            return {"methods": ["toggleDoors", "isDoorOpen"], "properties": []}
        if "__UCIP_API_GETTER__" in script:
            return None
        return None

    import discovery.one3d_prober as prober_module

    orig_sleep = prober_module.time.sleep
    prober_module.time.sleep = lambda s: None   # keep the test instant
    try:
        info = probe(_exec)
    finally:
        prober_module.time.sleep = orig_sleep

    assert info.present is True
    assert info.global_name == "SlowEngine3D"
    assert state["detect_calls"] == 3


def test_probe_gives_up_after_retry_budget_even_with_canvas():
    """A canvas that never yields a runtime API (e.g. a plain video/photo
    viewer, not a configurator engine) must not retry forever."""
    state = {"detect_calls": 0, "sleeps": 0}

    def _exec(script, *args):
        if "__UCIP_API_DETECT__" in script:
            state["detect_calls"] += 1
            return []
        if "__UCIP_API_CANVAS_HINT__" in script:
            return True
        return None

    import discovery.one3d_prober as prober_module

    real_monotonic = prober_module.time.monotonic
    real_sleep = prober_module.time.sleep
    fake_now = [0.0]

    def _fake_monotonic():
        return fake_now[0]

    def _fake_sleep(s):
        state["sleeps"] += 1
        fake_now[0] += s

    prober_module.time.monotonic = _fake_monotonic
    prober_module.time.sleep = _fake_sleep
    try:
        info = probe(_exec)
    finally:
        prober_module.time.monotonic = real_monotonic
        prober_module.time.sleep = real_sleep

    assert info.present is False
    assert state["sleeps"] >= 1
    # bounded: never more attempts than the retry budget allows
    assert state["detect_calls"] <= 1 + int(
        prober_module._RETRY_BUDGET_S / prober_module._RETRY_INTERVAL_S
    ) + 1


# ── High Priority #5 (2026-08): retry gated on actual WebGL relevance,
# not merely canvas presence ─────────────────────────────────────────────────
def _canvas_hint_router(detect_results, webgl_present):
    """Router for the WebGL-aware canvas hint: `webgl_present` controls
    what `_HAS_WEBGL_CANVAS_JS` reports back (True = at least one canvas
    has a getContext('webgl'/'webgl2') context; False = no canvas, or a
    canvas with no WebGL context at all -- both collapse to the same
    "don't retry" answer, matching probe()'s own contract)."""
    state = {"detect_calls": 0, "canvas_check_calls": 0}

    def _exec(script, *args):
        if "__UCIP_API_DETECT__" in script:
            state["detect_calls"] += 1
            idx = min(state["detect_calls"] - 1, len(detect_results) - 1)
            return detect_results[idx]
        if "__UCIP_API_CANVAS_HINT__" in script:
            state["canvas_check_calls"] += 1
            return webgl_present
        return None

    _exec.state = state
    return _exec


def test_probe_no_retry_when_no_canvas_at_all():
    """No <canvas> element anywhere -> immediate return, same as before
    this fix (existing behavior preserved)."""
    router = _canvas_hint_router(detect_results=[[]], webgl_present=False)

    import discovery.one3d_prober as prober_module
    orig_sleep = prober_module.time.sleep
    prober_module.time.sleep = lambda s: None
    try:
        info = probe(router)
    finally:
        prober_module.time.sleep = orig_sleep

    assert info.present is False
    assert router.state["detect_calls"] == 1     # exactly one attempt, no retry
    assert router.state["canvas_check_calls"] == 1


def test_probe_no_retry_when_canvas_present_but_not_webgl():
    """THE fix: a page with a canvas that has no WebGL context (a 2D
    chart, signature pad, or any other ordinary canvas use) must NOT
    consume the retry budget -- there is zero chance it is a 3D engine.
    Before this fix, the old any-canvas gate would retry here."""
    router = _canvas_hint_router(detect_results=[[]], webgl_present=False)

    import discovery.one3d_prober as prober_module
    orig_sleep = prober_module.time.sleep
    prober_module.time.sleep = lambda s: None
    try:
        info = probe(router)
    finally:
        prober_module.time.sleep = orig_sleep

    assert info.present is False
    assert router.state["detect_calls"] == 1     # no retry -- budget never entered
    assert router.state["canvas_check_calls"] == 1


def test_probe_still_retries_when_a_webgl_canvas_is_present():
    """A genuine WebGL canvas must still get the retry treatment exactly
    as before -- this fix must not regress the slow-attaching-engine case
    the retry exists for in the first place."""
    router = _canvas_hint_router(
        detect_results=[[], [], [{"name": "SlowEngine3D", "score": 5, "method_count": 12}]],
        webgl_present=True,
    )

    import discovery.one3d_prober as prober_module
    orig_sleep = prober_module.time.sleep
    prober_module.time.sleep = lambda s: None
    try:
        info = probe(router)
    finally:
        prober_module.time.sleep = orig_sleep

    assert info.present is True
    assert info.global_name == "SlowEngine3D"
    assert router.state["detect_calls"] == 3      # retried until found
    assert router.state["canvas_check_calls"] == 1


def test_probe_never_checks_canvas_hint_when_detector_succeeds_on_first_pass():
    """When the very first detect() call already finds a candidate, the
    canvas/WebGL hint check must never even run -- the retry path is
    reached only on a miss."""
    calls = {"canvas_check": 0}

    def _exec(script, *args):
        if "__UCIP_API_DETECT__" in script:
            return [{"name": "FastEngine3D", "score": 8, "method_count": 20}]
        if "__UCIP_API_CANVAS_HINT__" in script:
            calls["canvas_check"] += 1
            return True
        return None

    info = probe(_exec)

    assert info.present is True
    assert info.global_name == "FastEngine3D"
    assert calls["canvas_check"] == 0


def test_webgl_canvas_hint_js_actually_checks_getcontext_not_just_presence():
    """Locks the fix at the source level: the constant must be renamed
    (matching its new behavior) and its JS payload must probe an actual
    WebGL context per canvas, not just count <canvas> elements."""
    import discovery.one3d_prober as prober_module

    assert hasattr(prober_module, "_HAS_WEBGL_CANVAS_JS")
    assert not hasattr(prober_module, "_HAS_CANVAS_JS")
    js = prober_module._HAS_WEBGL_CANVAS_JS
    assert "getContext('webgl2')" in js
    assert "getContext('webgl')" in js
    assert "getContext('experimental-webgl')" in js


def test_prober_no_longer_depends_on_the_legacy_validator():
    """Audit W3 layering fix: discovery must not import validators."""
    import inspect
    import discovery.one3d_prober as prober_module
    src = inspect.getsource(prober_module)
    assert "validators" not in src


# ── API selection-method matching (unchanged contract) ──────────────────────
def test_method_pattern_matches_generic_select_verbs():
    for m in ("changeVariant", "selectTrim", "setGrade", "switchModel",
              "applyConfiguration", "variantSelect", "loadVariant"):
        assert _METHOD_PATTERN.search(m), m


def test_method_pattern_rejects_getters_and_unrelated():
    for m in ("getVariantList", "getCurrentVariant", "toggleDoors",
              "captureScreenshot", "variantData"):
        assert not _METHOD_PATTERN.search(m), m


def test_method_pattern_known_overmatch_locked():
    """Documented behavior (audit): 'loadAnimationModel' matches the
    verb-noun heuristic (load…model) and is therefore probed — harmless
    since verification gates actual use."""
    assert _METHOD_PATTERN.search("loadAnimationModel")
