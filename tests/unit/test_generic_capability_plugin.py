"""Unit tests — plugins/validators/generic_capability.py (Universal
Discovery Increment 2b). GenericCapabilityPlugin only ever validates a
component ALREADY promoted from "feature_cluster" to colors_generic/
environment_generic/interior_generic by discovery.
generic_capability_confirmation — these tests exercise that validation
in isolation, with a fast VerificationEngine substituted in exactly as
tests/unit/test_generic_capability_confirmation.py does."""
import pytest

from discovery.blueprint import Component
from discovery.verification import VerificationEngine as _RealEngine
from plugins.validators.generic_capability import GenericCapabilityPlugin

from tests.conftest import FakeLogger, FakePlaywrightPage, FakePlaywrightElement


@pytest.fixture(autouse=True)
def _fast(fast_verification):
    yield


class _ItemsWorld:
    """`n` clickable candidate elements sharing one css selector; clicking
    any element except `fail_index` advances shared page state (so the
    multi-channel engine confirms it) — `fail_index`'s click changes
    nothing, reproducing a candidate item that doesn't actually work.

    click_log records every click by index, verify clicks and the
    best-effort restore-to-first-option click alike — real Playwright
    hands back a fresh ElementHandle from each query_selector_all() call
    for the same underlying node, so there's no element-identity signal
    available (here or in production) to tell a verify click on item 0
    apart from a later restore click on item 0; both are simply "index 0
    was clicked" and are asserted that way."""

    def __init__(self, n=3, fail_index=None):
        self.css = "[data-mcap-feature-colors]"
        self.elements = [self._make_element(i) for i in range(n)]
        self.state = "start"
        self.click_log = []

    def _make_element(self, idx):
        el = FakePlaywrightElement(text=f"item{idx}")

        def _click():
            self.click_log.append(idx)
            if idx != self._fail_index:
                self.state = f"state-{len(self.click_log)}"
        el.click = _click
        return el

    def router(self, script, arg=None):
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            return {"url": "https://example.com/configurator", "text": self.state,
                    "aria": "x", "canvas": None, "dom_shape": "1#1",
                    "resources": 10, "mutations": 0}
        return None

    def driver(self):
        d = FakePlaywrightPage(script_router=self.router)
        d.query_selector_all = lambda sel: (list(self.elements) if sel == self.css else [])
        return d


def _make_world(n=3, fail_index=None):
    w = _ItemsWorld(n=n)
    w._fail_index = fail_index
    return w


def _component(css="[data-mcap-feature-colors]"):
    return Component(kind="colors_generic", source="heuristic", count=3,
                     confidence=0.85, verification_method="behavioral_verification",
                     selectors={"css": css}, label="feature:colors",
                     semantic_kind="colors")


def test_all_items_pass_when_each_click_confirms():
    world = _make_world(n=3, fail_index=None)
    checks = GenericCapabilityPlugin().run(world.driver(), FakeLogger(), _component())
    assert [c["status"] for c in checks] == ["PASS", "PASS", "PASS"]
    assert world.click_log == [0, 1, 2, 0]         # 3 verify clicks + best-effort restore to option 1


def test_one_item_fails_when_its_click_changes_nothing():
    world = _make_world(n=3, fail_index=1)
    checks = GenericCapabilityPlugin().run(world.driver(), FakeLogger(), _component())
    assert [c["status"] for c in checks] == ["PASS", "FAIL", "PASS"]
    assert "no independently observable change" in checks[1]["reason"]


def test_single_item_no_restore_click_needed():
    world = _make_world(n=1, fail_index=None)
    checks = GenericCapabilityPlugin().run(world.driver(), FakeLogger(), _component())
    assert [c["status"] for c in checks] == ["PASS"]
    assert world.click_log == [0]                  # nothing to restore with only one option


def test_run_skips_when_control_not_present():
    driver = FakePlaywrightPage()
    driver.query_selector_all = lambda sel: []
    checks = GenericCapabilityPlugin().run(driver, FakeLogger(), _component())
    assert checks == [{"name": "feature:colors", "status": "SKIP",
                       "reason": "control not present"}]


def test_run_skips_when_no_selector():
    comp = Component(kind="colors_generic", source="heuristic", selectors={},
                     label="feature:colors")
    checks = GenericCapabilityPlugin().run(FakePlaywrightPage(), FakeLogger(), comp)
    assert checks[0]["status"] == "SKIP"
    assert checks[0]["reason"] == "no selector to verify"


def test_max_items_cap_bounds_a_large_cluster():
    world = _make_world(n=15, fail_index=None)
    checks = GenericCapabilityPlugin().run(world.driver(), FakeLogger(), _component())
    assert len(checks) == GenericCapabilityPlugin._MAX_ITEMS == 10
    assert world.click_log == list(range(10)) + [0]  # 10 verify clicks + best-effort restore


def test_verification_error_on_one_item_degrades_to_skip_not_crash(monkeypatch):
    world = _make_world(n=2, fail_index=None)
    real_verify = _RealEngine.verify
    call_count = {"n": 0}

    def _flaky_verify(self, action, target_values=None):
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise RuntimeError("verification blew up")
        return real_verify(self, action, target_values=target_values)

    monkeypatch.setattr(_RealEngine, "verify", _flaky_verify)
    checks = GenericCapabilityPlugin().run(world.driver(), FakeLogger(), _component())
    assert checks[0]["status"] == "SKIP"
    assert "verification error" in checks[0]["reason"]
    assert checks[1]["status"] == "PASS"           # the second item still runs normally


# ── precheck ─────────────────────────────────────────────────────────────────
def test_precheck_fails_without_selector():
    comp = Component(kind="colors_generic", source="heuristic", selectors={})
    result = GenericCapabilityPlugin().precheck(FakePlaywrightPage(), comp)
    assert result.ok is False


def test_precheck_fails_when_control_absent():
    comp = _component(css="[data-mcap-feature-colors]")
    driver = FakePlaywrightPage()
    driver.query_selector_all = lambda sel: []
    result = GenericCapabilityPlugin().precheck(driver, comp)
    assert result.ok is False
    assert result.reason == "control not present"


def test_precheck_ok_when_control_present():
    world = _make_world(n=2, fail_index=None)
    result = GenericCapabilityPlugin().precheck(world.driver(), _component())
    assert result.ok is True


def test_precheck_retags_data_mcap_selector(monkeypatch):
    from discovery import selector_recipe
    calls = []
    monkeypatch.setattr(selector_recipe, "ensure_component_tagged",
                        lambda driver, component: calls.append(component.kind) or 1)
    world = _make_world(n=1, fail_index=None)
    GenericCapabilityPlugin().precheck(world.driver(), _component())
    assert calls == ["colors_generic"]


def test_plugin_registered_for_all_six_kinds():
    from plugins.registry import PluginRegistry
    for kind in ("colors_generic", "environment_generic", "interior_generic",
                "views_generic", "tabs_generic", "galleries_generic"):
        matches = PluginRegistry.plugins_for(kind)
        assert matches and matches[0].name == "generic_capability", (
            f"no generic_capability match for {kind}"
        )
