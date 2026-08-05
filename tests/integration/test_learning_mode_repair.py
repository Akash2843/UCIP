"""Integration tests — Phase 5 Learning Mode repair: cache hits are
live-validated (re-tag + spot check), poisoned entries fall through to
fresh discovery (audit D7), artifacts persist, drift is detected, and the
self-healing paths work end-to-end through the plugin layer."""
import pytest

from config.settings import Settings
from discovery import analyzer, blueprint_cache
from discovery.blueprint import Component
from discovery.webgl import bridge as webgl_bridge

from tests.conftest import FakePlaywrightPage, FakePlaywrightElement, FakeLogger
from tests.integration.test_analyzer import _router


@pytest.fixture
def cache_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(Settings, "cache_dir", property(lambda self: tmp_path))
    return tmp_path


def _seed_cache(cache_dir, driver, components, artifacts=None):
    """Store a cache entry whose signatures match what the live router
    will produce, so only the Phase 5 live-validation can reject it."""
    dom_sig = blueprint_cache.compute_dom_signature(webgl_bridge.make_js_exec(driver))
    from discovery import framework_detector
    fw = framework_detector.detect(webgl_bridge.make_js_exec(driver))
    fw_sig = blueprint_cache.compute_framework_signature(fw)
    blueprint_cache.save(cache_dir, driver.url, dom_sig, fw_sig,
                         components, artifacts=artifacts)


def test_poisoned_cache_entry_falls_through_to_fresh_discovery(cache_dir, fake_logger):
    """THE D7 fix: a cached component whose data-mcap recipe no longer
    resolves on the live page must invalidate the entry — before Phase 5
    it was reused and produced guaranteed false results."""
    def router(script, arg=None):
        if "__UCIP_RECIPE_RESOLVE__" in script:
            return 0                       # recipe matches nothing anymore
        return _router()(script, arg)

    driver = FakePlaywrightPage(script_router=router)
    stale = Component(kind="feature_cluster", source="heuristic", count=4,
                      selectors={"css": "[data-mcap-feature-gallery]",
                                 "recipe": {"attr": "data-mcap-feature-gallery",
                                            "tag": "DIV", "class": "old-thumb"}})
    _seed_cache(cache_dir, driver, [stale])

    bp = analyzer.analyze(driver, fake_logger, timeout=1, use_cache=True)

    assert any("invalidated by live validation" in m
               for m in fake_logger.messages("WARNING"))
    assert any("Running full DOM component discovery" in m
               for m in fake_logger.messages("INFO"))
    # Fresh discovery on this fake page yields only the baseline —
    # the stale gallery cluster is gone, not zombie-reused.
    assert not bp.has_kind("feature_cluster")


def test_validated_cache_hit_re_tags_recipes(cache_dir, fake_logger):
    def router(script, arg=None):
        if "__UCIP_RECIPE_RESOLVE__" in script:
            return 4                       # recipe re-resolves fine
        return _router()(script, arg)

    driver = FakePlaywrightPage(script_router=router)
    cached = Component(kind="feature_cluster", source="heuristic", count=4,
                       selectors={"css": "[data-mcap-feature-gallery]",
                                  "recipe": {"attr": "data-mcap-feature-gallery",
                                             "tag": "DIV", "class": "thumb"}})
    _seed_cache(cache_dir, driver, [cached])

    bp = analyzer.analyze(driver, fake_logger, timeout=1, use_cache=True)
    assert bp.has_kind("feature_cluster")
    assert any("1 re-tagged from recipes" in m for m in fake_logger.messages("INFO"))


def test_stale_pattern_spot_check_invalidates_cache(cache_dir, fake_logger):
    driver = FakePlaywrightPage(script_router=_router())   # no ".door-btn" on page
    stale = Component(kind="doors", source="pattern", count=1,
                      selectors={"matched": ".door-btn"})
    _seed_cache(cache_dir, driver, [stale])

    analyzer.analyze(driver, fake_logger, timeout=1, use_cache=True)
    assert any("pattern spot check failed" in m
               for m in fake_logger.messages("WARNING"))


def test_fresh_run_persists_full_artifacts(cache_dir, fake_logger):
    driver = FakePlaywrightPage(script_router=_router())
    analyzer.analyze(driver, fake_logger, timeout=1,
                     discover_variants=lambda: ["A", "B"], use_cache=True)

    entry = blueprint_cache.load(cache_dir, driver.url, 24)
    assert entry is not None
    assert entry.artifacts["variant_names"] == ["A", "B"]
    assert entry.artifacts["framework"]["frameworks"] == ["Angular"]
    assert entry.artifacts["region"]["configurator_region"] == "div#one3d"
    assert "runtime_api" in entry.artifacts


def test_cache_hit_detects_variant_drift(cache_dir, fake_logger):
    driver = FakePlaywrightPage(script_router=_router())
    _seed_cache(cache_dir, driver, [],
                artifacts={"variant_names": ["Old One", "Old Two"]})

    analyzer.analyze(driver, fake_logger, timeout=1,
                     discover_variants=lambda: ["A", "B"], use_cache=True)
    assert any("variant drift" in m for m in fake_logger.messages("INFO"))


def test_learning_disabled_skips_persistence_phase(fake_logger):
    bp = analyzer.analyze(FakePlaywrightPage(script_router=_router()), fake_logger,
                          timeout=1, use_cache=False)
    persist = next(r for r in bp.phase_records if r.name == "learning_persistence")
    assert persist.status == "ok"
    assert persist.summary == "learning mode disabled"


# ── Self-healing through the plugin layer ────────────────────────────────────
def test_generic_component_plugin_heals_wiped_tags(fake_logger):
    """A re-render (or cache restore) wiped the data-mcap tags — the
    generic plugin re-tags from the recipe and validates instead of
    reporting a false failure."""
    from plugins.validators.generic_component import GenericComponentPlugin

    css = "[data-mcap-feature-gallery]"
    state = {"healed": False}

    def router(script, arg=None):
        if "__UCIP_RECIPE_RESOLVE__" in script:
            state["healed"] = True
            return 4
        return None

    driver = FakePlaywrightPage(script_router=router)
    driver.query_selector_all = lambda sel: (
        [FakePlaywrightElement()] * 4 if state["healed"] and sel == css else [])

    comp = Component(kind="feature_cluster", source="heuristic",
                     label="feature:gallery",
                     selectors={"css": css,
                                "recipe": {"attr": "data-mcap-feature-gallery",
                                           "tag": "DIV", "class": "thumb"}})
    checks = GenericComponentPlugin().run(driver, FakeLogger(), comp)
    assert checks[0]["status"] == "PASS"
    assert state["healed"] is True
