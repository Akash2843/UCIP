"""Unit tests — Phase 5 durable selector recipes (discovery/selector_recipe)."""
from discovery import selector_recipe
from discovery.blueprint import Component

from tests.conftest import FakePlaywrightPage, FakePlaywrightElement


# ── re_resolve ───────────────────────────────────────────────────────────────
def test_re_resolve_returns_tagged_count():
    captured = {}

    def router(script, arg=None):
        if "__UCIP_RECIPE_RESOLVE__" in script:
            captured["recipe"] = arg
            return 4
        return None

    recipe = {"attr": "data-mcap-feature-gallery", "tag": "DIV", "class": "thumb"}
    count = selector_recipe.re_resolve(FakePlaywrightPage(script_router=router).evaluate, recipe)
    assert count == 4
    assert captured["recipe"] == recipe


def test_re_resolve_never_raises_and_guards_bad_input():
    def boom(script, arg=None):
        raise RuntimeError("page gone")

    good = {"attr": "data-mcap-x"}
    assert selector_recipe.re_resolve(boom, good) == 0
    assert selector_recipe.re_resolve(lambda s, arg=None: 3, None) == 0
    assert selector_recipe.re_resolve(lambda s, arg=None: 3, {"tag": "DIV"}) == 0  # no attr
    assert selector_recipe.re_resolve(lambda s, arg=None: None, good) == 0


def test_resolve_js_is_chrome_excluded_and_placeholder_free():
    js = selector_recipe._RESOLVE_JS
    assert "__CHROME_SELECTOR__" not in js
    assert "data-mcap-chrome" in js


# ── ensure_component_tagged ──────────────────────────────────────────────────
def _healing_driver(css, healed_count=3):
    """query_selector_all returns [] until the resolve script has run."""
    state = {"healed": False}

    def router(script, arg=None):
        if "__UCIP_RECIPE_RESOLVE__" in script:
            state["healed"] = True
            return healed_count
        return None

    driver = FakePlaywrightPage(script_router=router)
    driver.query_selector_all = lambda sel: (
        [FakePlaywrightElement()] * healed_count if state["healed"] and sel == css else [])
    return driver, state


def test_ensure_tagged_heals_missing_tags_via_recipe():
    css = "[data-mcap-feature-gallery]"
    comp = Component(kind="feature_cluster", source="heuristic",
                     selectors={"css": css,
                                "recipe": {"attr": "data-mcap-feature-gallery",
                                           "tag": "DIV", "class": "thumb"}})
    driver, state = _healing_driver(css)
    assert selector_recipe.ensure_component_tagged(driver, comp) == 3
    assert state["healed"] is True


def test_ensure_tagged_skips_when_elements_already_present():
    css = "[data-mcap-feature-gallery]"
    comp = Component(kind="feature_cluster", source="heuristic",
                     selectors={"css": css, "recipe": {"attr": "x"}})
    driver = FakePlaywrightPage(elements={css: [FakePlaywrightElement(), FakePlaywrightElement()]})
    assert selector_recipe.ensure_component_tagged(driver, comp) == 2
    assert driver.script_calls == []          # no healing needed


def test_ensure_tagged_noop_without_recipe_or_for_normal_css():
    no_recipe = Component(kind="feature_cluster", source="heuristic",
                          selectors={"css": "[data-mcap-feature-x]"})
    assert selector_recipe.ensure_component_tagged(FakePlaywrightPage(), no_recipe) == 0

    normal = Component(kind="tabs", source="heuristic",
                       selectors={"css": "[role='tab']", "recipe": {"attr": "x"}})
    assert selector_recipe.ensure_component_tagged(FakePlaywrightPage(), normal) == 0


# ── re_resolve_components (cache-hit validation pass) ────────────────────────
def test_re_resolve_components_reports_failures():
    def router(script, arg=None):
        if "__UCIP_RECIPE_RESOLVE__" in script:
            return 5 if arg["attr"] == "data-mcap-feature-good" else 0
        return None

    good = Component(kind="feature_cluster", source="heuristic",
                     selectors={"recipe": {"attr": "data-mcap-feature-good"}})
    bad = Component(kind="feature_cluster", source="heuristic",
                    selectors={"recipe": {"attr": "data-mcap-feature-bad"}})
    plain = Component(kind="colors", source="pattern")   # no recipe → ignored

    resolved, failed = selector_recipe.re_resolve_components(
        FakePlaywrightPage(script_router=router), [good, bad, plain])
    assert resolved == 1
    assert failed == [bad]


# ── spot_check_pattern_components ────────────────────────────────────────────
def test_spot_check_passes_when_pattern_selectors_still_match():
    comps = [
        Component(kind="dom_baseline", source="pattern"),      # excluded
        Component(kind="doors", source="pattern",
                  selectors={"matched": ".door-btn"}),
        Component(kind="colors", source="pattern",
                  selectors={"expand_arrow": ".arrow"}),
    ]
    driver = FakePlaywrightPage(elements={".door-btn": [FakePlaywrightElement()],
                                          ".arrow": [FakePlaywrightElement()]})
    assert selector_recipe.spot_check_pattern_components(driver, comps) is True


def test_spot_check_fails_when_a_pattern_selector_vanished():
    comps = [Component(kind="doors", source="pattern",
                       selectors={"matched": ".door-btn"})]
    assert selector_recipe.spot_check_pattern_components(FakePlaywrightPage(), comps) is False


def test_spot_check_true_when_nothing_checkable():
    comps = [Component(kind="feature_cluster", source="heuristic",
                       selectors={"css": "[data-mcap-x]"}),
             Component(kind="dom_baseline", source="pattern")]
    assert selector_recipe.spot_check_pattern_components(FakePlaywrightPage(), comps) is True
    assert selector_recipe.spot_check_pattern_components(FakePlaywrightPage(), []) is True


def test_spot_check_respects_limit():
    calls = []
    driver = FakePlaywrightPage()
    driver.query_selector_all = lambda sel: calls.append(sel) or [FakePlaywrightElement()]
    comps = [Component(kind=f"k{i}", source="pattern",
                       selectors={"matched": f".s{i}"}) for i in range(6)]
    assert selector_recipe.spot_check_pattern_components(driver, comps, limit=3)
    assert len(calls) == 3
