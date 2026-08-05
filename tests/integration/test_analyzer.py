"""Integration tests — discovery/analyzer.py, the "Understand First"
orchestrator (Website Discovery + Learning Mode end-to-end over a fake
driver)."""
import json
import re

from config.settings import Settings
from discovery import analyzer

from tests.conftest import FakePlaywrightPage

_GETTER_CALL_RE = re.compile(r'window\[(".*?")\]\[(".*?")\]\(\)')


def _router(one3d_present=False, variant_list=None, dom_total=1200):
    """Routes every JS payload analyzer's pipeline emits, by unique marker."""
    def _route(script, arg=None):
        if "readyState" in script:
            return "complete"
        if "getElementsByTagName" in script:
            return 42                      # react-settle node count (stable)
        if "__UCIP_API_DETECT__" in script:   # runtime-API heuristic scan
            return ([{"name": "Visualizer3D", "score": 6, "method_count": 20}]
                    if one3d_present else [])
        if "__UCIP_API_ALIAS__" in script:
            return True
        if "__UCIP_API_ENUMERATE__" in script:
            return {"methods": ["changeVariant", "getVariantList"], "properties": []}
        if "__UCIP_API_GETTER__" in script:
            m = _GETTER_CALL_RE.search(script)
            method_name = json.loads(m.group(2)) if m else ""
            return variant_list if "variant" in method_name.lower() else None
        if "topTags" in script:            # learning-mode DOM signature
            return {"total": dom_total, "topTags": ["div:800", "span:100"]}
        if "toDataURL" in script:          # canvas-stability signature
            return []
        if "__REACT_DEVTOOLS_GLOBAL_HOOK__" in script:  # framework detect
            return {"frameworks": ["Angular"], "shadow_dom_hosts": 1,
                    "lazy_loaded_images": 0, "canvases": 1,
                    "webgl_canvases": 1, "iframes": 0}
        if "tagChrome" in script:          # region segmentation
            return {"landmark_count": 1, "structural_chrome_count": 0,
                    "configurator_region": "div#one3d"}
        if "const VOCAB" in script:        # generic feature scan
            return []
        if "radio_groups" in script:       # dom scan
            return {}
        return None
    return _route


def test_analyze_full_pipeline_with_variant_callback(fake_logger):
    driver = FakePlaywrightPage(script_router=_router())
    bp = analyzer.analyze(driver, fake_logger, timeout=1,
                          discover_variants=lambda: ["A", "B"], use_cache=False)

    assert bp.variants == ["A", "B"]
    assert bp.url == driver.url and bp.title == driver.title()
    assert bp.framework.frameworks == ["Angular"]
    assert bp.region.configurator_region == "div#one3d"
    assert bp.one3d.present is False
    kinds = bp.kinds()
    assert "dom_baseline" in kinds
    # Phase 2: compare is adapter-declared at execution time, never part of
    # the classified blueprint on an unknown page.
    assert "compare" not in kinds
    # Variants found only by the callback (classify saw no variant pattern)
    # must be injected as a heuristic "variants" component so the plan
    # gets a selection step — audit-documented v2 behavior.
    injected = bp.components_of("variants")
    assert len(injected) == 1
    assert injected[0].source == "heuristic"
    assert injected[0].count == 2
    # Phase 4: variants found via the verified discovery callback carry
    # behavioral confidence.
    assert injected[0].confidence == 1.0
    assert injected[0].verification_method == "behavioral_verification"

    # Phase 4: the lifecycle is recorded as timed phase records.
    assert [r.name for r in bp.phase_records] == [
        "stabilize", "website_fingerprinting", "region_segmentation",
        "runtime_api_detection", "semantic_discovery", "variant_discovery",
        "component_enrichment", "learning_persistence",
    ]
    assert all(r.status == "ok" for r in bp.phase_records)
    assert "phases" in bp.to_dict()


def test_analyze_variant_callback_failure_is_survived(fake_logger):
    def _boom():
        raise RuntimeError("panel never opened")

    bp = analyzer.analyze(FakePlaywrightPage(script_router=_router()), fake_logger,
                          timeout=1, discover_variants=_boom, use_cache=False)
    assert bp.variants == []
    assert not bp.has_kind("variants")
    assert any("Variant discovery failed" in m for m in fake_logger.messages("WARNING"))
    # Phase 4: the failure is recorded on the lifecycle, other phases ran.
    by_name = {r.name: r for r in bp.phase_records}
    assert by_name["variant_discovery"].status == "failed"
    assert "panel never opened" in by_name["variant_discovery"].error
    assert by_name["semantic_discovery"].status == "ok"


def test_analyze_one3d_list_fallback_only_without_callback(fake_logger):
    """The raw ONE3D variant_list may seed variants ONLY when no
    discover_variants callback exists — never overriding what the real
    (verification-backed) callback decided."""
    router = _router(one3d_present=True, variant_list=["V1", "V2"])

    no_callback = analyzer.analyze(FakePlaywrightPage(script_router=router),
                                   fake_logger, timeout=1, use_cache=False)
    assert no_callback.variants == ["V1", "V2"]
    assert no_callback.one3d.present is True
    assert no_callback.runtime_api.global_name == "Visualizer3D"   # shim + new field

    with_callback = analyzer.analyze(FakePlaywrightPage(script_router=router),
                                     fake_logger, timeout=1,
                                     discover_variants=lambda: [], use_cache=False)
    assert with_callback.variants == []   # callback's verified "nothing" wins


def test_analyze_learning_mode_cache_roundtrip(fake_logger, tmp_path, monkeypatch):
    """Learning Mode integration: first run discovers and saves; a second
    run with identical DOM+framework signatures reuses the cached component
    map; a DOM shape change invalidates it (fresh discovery again)."""
    monkeypatch.setattr(Settings, "cache_dir", property(lambda self: tmp_path))

    first = analyzer.analyze(FakePlaywrightPage(script_router=_router()),
                             fake_logger, timeout=1, use_cache=True)
    assert len(list(tmp_path.glob("*.json"))) == 1

    second = analyzer.analyze(FakePlaywrightPage(script_router=_router()),
                              fake_logger, timeout=1, use_cache=True)
    assert any("Learning Mode: reusing cached component map" in m
               for m in fake_logger.messages("INFO"))
    assert [c.kind for c in second.components] == [c.kind for c in first.components]

    fake_logger.records.clear()
    changed = analyzer.analyze(
        FakePlaywrightPage(script_router=_router(dom_total=4000)),  # different bucket
        fake_logger, timeout=1, use_cache=True)
    assert not any("reusing cached" in m for m in fake_logger.messages("INFO"))
    assert any("Running full DOM component discovery" in m
               for m in fake_logger.messages("INFO"))
    assert changed.components  # rediscovered, not empty


# ── Universal Discovery Increment 2b: discovery_only threading ──────────────
def test_analyze_defaults_discovery_only_true_and_threads_to_classify(fake_logger, monkeypatch):
    """analyze()'s own default (True) must reach component_classifier.
    classify() unchanged — the structural half of the "no confirmation
    clicks during a discovery-only session" guarantee."""
    from discovery import analyzer as analyzer_module

    captured = {}
    real_classify = analyzer_module.component_classifier.classify

    def _spy_classify(driver, one3d, logger=None, discovery_only=True):
        captured["discovery_only"] = discovery_only
        captured["logger"] = logger
        return real_classify(driver, one3d, logger=logger, discovery_only=discovery_only)

    monkeypatch.setattr(analyzer_module.component_classifier, "classify", _spy_classify)

    analyzer.analyze(FakePlaywrightPage(script_router=_router()), fake_logger,
                     timeout=1, use_cache=False)
    assert captured["discovery_only"] is True
    assert captured["logger"] is fake_logger


def test_analyze_discovery_only_false_threads_through_to_classify(fake_logger, monkeypatch):
    from discovery import analyzer as analyzer_module

    captured = {}
    real_classify = analyzer_module.component_classifier.classify

    def _spy_classify(driver, one3d, logger=None, discovery_only=True):
        captured["discovery_only"] = discovery_only
        return real_classify(driver, one3d, logger=logger, discovery_only=discovery_only)

    monkeypatch.setattr(analyzer_module.component_classifier, "classify", _spy_classify)

    analyzer.analyze(FakePlaywrightPage(script_router=_router()), fake_logger,
                     timeout=1, use_cache=False, discovery_only=False)
    assert captured["discovery_only"] is False
