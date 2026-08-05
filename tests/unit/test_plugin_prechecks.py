"""Unit tests — Phase 9 plugin.precheck() overrides (Phase 1 item 1 of the
Oracle/Verdict architecture work).

Each plugin covered here previously inherited ValidationPlugin.precheck()'s
always-compatible default; these tests cover the real, plugin-specific
prechecks added on top of it. Follows tests/conftest.py's FakeDriver/
FakeElement convention (no real browser) and test_scheduling_and_
capabilities.py's direct-construction style for precheck() calls.
"""
from __future__ import annotations

import plugins  # noqa: F401 — registers all shipped plugins

from discovery.blueprint import Component, RuntimeApiInfo, WebsiteBlueprint
from pages.color_page import ColorPage
from pages.doors_page import DoorsPage
from pages.environment_page import EnvironmentPage
from pages.interior_page import InteriorPage
from plugins.validators.colors import ColorsPlugin
from plugins.validators.environment import EnvironmentPlugin
from plugins.validators.generic_component import GenericComponentPlugin
from plugins.validators.interior import InteriorPlugin
from plugins.validators.one3d_api import One3DApiPlugin
from plugins.validators.toggles import TogglePlugin
from plugins.validators.variants import VariantsPlugin

from tests.conftest import FakeDriver, FakeElement, FakePlaywrightElement, FakePlaywrightPage


class _RaisingDriver:
    """Every find_elements/query_selector_all call raises — proves
    precheck() never lets a live-DOM query exception escape into the
    caller. Both methods are kept (find_elements for plugins not yet
    migrated off Selenium, query_selector_all for ColorsPlugin, already
    migrated) until every consumer of this shared helper is converted."""

    def find_elements(self, by, sel):
        raise RuntimeError("boom")

    def query_selector_all(self, sel):
        raise RuntimeError("boom")


# ── ColorsPlugin ──────────────────────────────────────────────────────────
def test_colors_precheck_true_when_radio_present():
    driver = FakePlaywrightPage(elements={ColorPage._COLOR_RADIO: [FakePlaywrightElement()]})
    comp = Component(kind="colors", source="pattern")
    assert ColorsPlugin().precheck(driver, comp).ok is True


def test_colors_precheck_true_when_only_expand_arrow_present():
    # Collapsed panel: radios not yet in the DOM, only the arrow is —
    # must NOT false-skip a perfectly working, just-collapsed component.
    driver = FakePlaywrightPage(elements={ColorPage._EXPAND_ARROW: [FakePlaywrightElement()]})
    comp = Component(kind="colors", source="pattern")
    assert ColorsPlugin().precheck(driver, comp).ok is True


def test_colors_precheck_false_when_nothing_present():
    driver = FakePlaywrightPage()
    comp = Component(kind="colors", source="pattern")
    result = ColorsPlugin().precheck(driver, comp)
    assert result.ok is False
    assert "no color control" in result.reason


def test_colors_precheck_respects_discovery_override():
    driver = FakePlaywrightPage(elements={"div.my-custom-radio": [FakePlaywrightElement()]})
    comp = Component(kind="colors", source="pattern",
                      selectors={"color_radio": "div.my-custom-radio"})
    assert ColorsPlugin().precheck(driver, comp).ok is True


def test_colors_precheck_never_raises():
    comp = Component(kind="colors", source="pattern")
    result = ColorsPlugin().precheck(_RaisingDriver(), comp)
    assert result.ok is False


# ── EnvironmentPlugin ────────────────────────────────────────────────────
def test_environment_precheck_true_when_panel_btn_present():
    driver = FakePlaywrightPage(elements={EnvironmentPage._PANEL_BTN_CSS: [FakePlaywrightElement()]})
    comp = Component(kind="environment", source="pattern")
    assert EnvironmentPlugin().precheck(driver, comp).ok is True


def test_environment_precheck_false_when_panel_btn_absent():
    driver = FakePlaywrightPage()
    comp = Component(kind="environment", source="pattern")
    result = EnvironmentPlugin().precheck(driver, comp)
    assert result.ok is False
    assert "panel button not present" in result.reason


def test_environment_precheck_respects_discovery_override():
    driver = FakePlaywrightPage(elements={"button.custom-bg": [FakePlaywrightElement()]})
    comp = Component(kind="environment", source="pattern",
                      selectors={"panel_btn": "button.custom-bg"})
    assert EnvironmentPlugin().precheck(driver, comp).ok is True


# ── InteriorPlugin ───────────────────────────────────────────────────────
def test_interior_precheck_true_when_tab_present_and_interactive():
    driver = FakePlaywrightPage(elements={InteriorPage._INTERIOR_TAB_CSS: [FakePlaywrightElement()]})
    comp = Component(kind="interior", source="pattern")
    assert InteriorPlugin().precheck(driver, comp).ok is True


def test_interior_precheck_false_when_tab_absent():
    driver = FakePlaywrightPage()
    comp = Component(kind="interior", source="pattern")
    result = InteriorPlugin().precheck(driver, comp)
    assert result.ok is False
    assert "not present/interactive" in result.reason


def test_interior_precheck_false_when_tab_hidden():
    driver = FakePlaywrightPage(elements={
        InteriorPage._INTERIOR_TAB_CSS: [FakePlaywrightElement(displayed=False)],
    })
    comp = Component(kind="interior", source="pattern")
    assert InteriorPlugin().precheck(driver, comp).ok is False


# ── GenericComponentPlugin ───────────────────────────────────────────────
def test_generic_component_precheck_true_when_css_present():
    comp = Component(kind="tabs", source="heuristic", selectors={"css": ".tabs"})
    assert GenericComponentPlugin().precheck(FakeDriver(), comp).ok is True


def test_generic_component_precheck_false_when_no_css():
    comp = Component(kind="tabs", source="heuristic", selectors={})
    result = GenericComponentPlugin().precheck(FakeDriver(), comp)
    assert result.ok is False
    assert "no selector to verify" in result.reason


# ── VariantsPlugin ───────────────────────────────────────────────────────
def test_variants_precheck_true_when_vp_in_context():
    comp = Component(kind="variants", source="adapter")
    result = VariantsPlugin().precheck(FakeDriver(), comp, context={"vp": object()})
    assert result.ok is True


def test_variants_precheck_false_when_no_vp():
    comp = Component(kind="variants", source="adapter")
    result = VariantsPlugin().precheck(FakeDriver(), comp, context={})
    assert result.ok is False
    assert "no variant picker" in result.reason
    assert VariantsPlugin().precheck(FakeDriver(), comp, context=None).ok is False


# ── One3DApiPlugin (legacy one3d_api kind) ───────────────────────────────
def test_one3d_api_precheck_true_when_present():
    bp = WebsiteBlueprint(one3d=RuntimeApiInfo(present=True))
    comp = Component(kind="one3d_api", source="runtime")
    result = One3DApiPlugin().precheck(FakeDriver(), comp, context={"blueprint": bp})
    assert result.ok is True


def test_one3d_api_precheck_false_when_not_present():
    bp = WebsiteBlueprint(one3d=RuntimeApiInfo(present=False))
    comp = Component(kind="one3d_api", source="runtime")
    result = One3DApiPlugin().precheck(FakeDriver(), comp, context={"blueprint": bp})
    assert result.ok is False
    assert "no ONE3D API discovered" in result.reason


def test_one3d_api_precheck_false_when_no_blueprint():
    comp = Component(kind="one3d_api", source="runtime")
    assert One3DApiPlugin().precheck(FakeDriver(), comp, context={}).ok is False


# ── TogglePlugin — dedicated-page kinds (doors/windows/orvm/lights/...) ──
def test_toggle_precheck_true_when_a_discovered_candidate_is_live():
    driver = FakePlaywrightPage(elements={"a.candidate2": [FakePlaywrightElement()]})
    comp = Component(kind="doors", source="pattern",
                      selectors={"selectors": ["a.candidate1", "a.candidate2"]})
    assert TogglePlugin().precheck(driver, comp).ok is True


def test_toggle_precheck_false_when_no_candidate_live():
    driver = FakePlaywrightPage()
    comp = Component(kind="doors", source="pattern",
                      selectors={"selectors": ["a.candidate1", "a.candidate2"]})
    result = TogglePlugin().precheck(driver, comp)
    assert result.ok is False
    assert "no live doors toggle control" in result.reason


def test_toggle_precheck_uses_matched_fallback_for_single_candidate_kinds():
    # lights/wheels/hotspots have no overridable _SELECTORS class constant —
    # discovery's "matched" key is the only signal available.
    driver = FakePlaywrightPage(elements={"button.interaction__lights-btn": [FakePlaywrightElement()]})
    comp = Component(kind="lights", source="pattern",
                      selectors={"matched": "button.interaction__lights-btn"})
    assert TogglePlugin().precheck(driver, comp).ok is True

    driver_gone = FakePlaywrightPage()
    result = TogglePlugin().precheck(driver_gone, comp)
    assert result.ok is False


def test_toggle_precheck_falls_back_to_page_defaults_for_overridable_kinds():
    live_selector = DoorsPage._SELECTORS[0]
    driver = FakePlaywrightPage(elements={live_selector: [FakePlaywrightElement()]})
    comp = Component(kind="doors", source="adapter", selectors={})
    assert TogglePlugin().precheck(driver, comp).ok is True


def test_toggle_precheck_defers_when_nothing_to_check_for_non_overridable_kind():
    # lights with no discovery data at all and no class default to fall
    # back to — must not guess; defer to run() rather than false-skip.
    comp = Component(kind="lights", source="adapter", selectors={})
    assert TogglePlugin().precheck(FakePlaywrightPage(), comp).ok is True


def test_toggle_precheck_toggle_generic_true_and_false():
    driver = FakePlaywrightPage(elements={"button.gizmo": [FakePlaywrightElement()]})
    comp = Component(kind="toggle_generic", source="heuristic",
                      selectors={"css": "button.gizmo"})
    assert TogglePlugin().precheck(driver, comp).ok is True

    comp_missing = Component(kind="toggle_generic", source="heuristic",
                              selectors={"css": "button.gone"})
    result = TogglePlugin().precheck(FakePlaywrightPage(), comp_missing)
    assert result.ok is False

    comp_no_selector = Component(kind="toggle_generic", source="heuristic", selectors={})
    result_no_sel = TogglePlugin().precheck(FakePlaywrightPage(), comp_no_selector)
    assert result_no_sel.ok is False
    assert "no selector discovered" in result_no_sel.reason


def test_toggle_precheck_never_raises():
    comp = Component(kind="doors", source="pattern",
                      selectors={"selectors": ["a.candidate1"]})
    result = TogglePlugin().precheck(_RaisingDriver(), comp)
    assert result.ok is False
