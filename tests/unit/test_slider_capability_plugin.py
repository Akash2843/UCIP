"""Unit tests — plugins/validators/slider_capability.py (Universal
Discovery Slider Interaction Milestone). SliderCapabilityPlugin only
ever validates a component ALREADY promoted from "sliders" to
"sliders_generic" by discovery.slider_confirmation — these tests
exercise that validation in isolation."""
from discovery.blueprint import Component
from plugins.validators.slider_capability import SliderCapabilityPlugin

from tests.conftest import FakeLogger, FakePlaywrightPage


class _FakeSliderElement:
    """Speaks the same subset of Playwright's ElementHandle API
    discovery.slider_confirmation.read_value()/interact() actually call:
    get_attribute() for aria-valuenow, evaluate() for tagName/.value
    (Selenium's get_attribute("value") special-cased the live property;
    Playwright's doesn't, hence the evaluate() reads), and press() with
    plain key-name strings ("ArrowRight"/"ArrowLeft"), not Selenium's
    Keys enum."""

    def __init__(self, value="5", broken=False):
        self.attrs = {"value": value}
        self.press_calls = []
        self._broken = broken

    def get_attribute(self, name):
        return self.attrs.get(name)

    def evaluate(self, script):
        if "tagName" in script:
            return "INPUT"
        if "value" in script:
            return self.attrs.get("value")
        return None

    def press(self, key):
        self.press_calls.append(key)
        if self._broken:
            raise RuntimeError("interaction error")
        cur = float(self.attrs["value"])
        delta = 1 if key == "ArrowRight" else -1
        self.attrs["value"] = str(cur + delta)


_CSS = "input[type='range'], [role='slider']"


def _component(css=_CSS):
    return Component(kind="sliders_generic", source="heuristic", count=1,
                     confidence=0.85, verification_method="behavioral_verification",
                     selectors={"css": css}, label="sliders")


def _driver_with(elements):
    d = FakePlaywrightPage()
    d.query_selector_all = lambda sel: (list(elements) if sel == _CSS else [])
    return d


def test_run_single_slider_pass_when_confirmed():
    el = _FakeSliderElement(value="5")
    checks = SliderCapabilityPlugin().run(_driver_with([el]), FakeLogger(), _component())
    assert checks == [{"name": "sliders option 1/1", "status": "PASS"}]
    assert el.press_calls == ["ArrowRight"]


def test_run_reports_fail_when_value_never_changes():
    el = _FakeSliderElement(value="5")
    el.press = lambda key: el.press_calls.append(key)   # no-op, never mutates value
    checks = SliderCapabilityPlugin().run(_driver_with([el]), FakeLogger(), _component())
    assert checks[0]["status"] == "FAIL"
    assert "did not change" in checks[0]["reason"]
    assert el.press_calls == ["ArrowRight", "ArrowLeft"]


def test_run_reports_skip_when_no_readable_value():
    el = _FakeSliderElement()
    el.attrs = {}
    checks = SliderCapabilityPlugin().run(_driver_with([el]), FakeLogger(), _component())
    assert checks[0]["status"] == "SKIP"
    assert "no readable ground-truth value" in checks[0]["reason"]


def test_run_multiple_sliders_each_checked_independently():
    working = _FakeSliderElement(value="10")
    stuck = _FakeSliderElement(value="20")
    stuck.press = lambda key: stuck.press_calls.append(key)
    checks = SliderCapabilityPlugin().run(
        _driver_with([working, stuck]), FakeLogger(), _component())
    assert [c["status"] for c in checks] == ["PASS", "FAIL"]
    assert checks[0]["name"] == "sliders option 1/2"
    assert checks[1]["name"] == "sliders option 2/2"


def test_run_skips_when_control_not_present():
    driver = FakePlaywrightPage()
    driver.query_selector_all = lambda sel: []
    checks = SliderCapabilityPlugin().run(driver, FakeLogger(), _component())
    assert checks == [{"name": "sliders", "status": "SKIP", "reason": "control not present"}]


def test_run_skips_when_no_selector():
    comp = Component(kind="sliders_generic", source="heuristic", selectors={}, label="sliders")
    checks = SliderCapabilityPlugin().run(FakePlaywrightPage(), FakeLogger(), comp)
    assert checks[0]["status"] == "SKIP"
    assert checks[0]["reason"] == "no selector to verify"


def test_max_items_cap_bounds_a_large_cluster():
    elements = [_FakeSliderElement(value=str(i)) for i in range(15)]
    checks = SliderCapabilityPlugin().run(
        _driver_with(elements), FakeLogger(), _component())
    assert len(checks) == SliderCapabilityPlugin._MAX_ITEMS == 10


def test_press_exception_degrades_to_fail_not_crash():
    """discovery.slider_confirmation.interact() already swallows
    exceptions internally (its own never-raises contract) — a press()
    that always raises means neither direction dispatches, which
    interact() correctly reports as False (not confirmed), surfacing
    here as FAIL, not a crash and not the plugin's own SKIP path."""
    ok = _FakeSliderElement(value="1")
    broken = _FakeSliderElement(value="2", broken=True)
    checks = SliderCapabilityPlugin().run(
        _driver_with([ok, broken]), FakeLogger(), _component())
    assert checks[0]["status"] == "PASS"
    assert checks[1]["status"] == "FAIL"
    assert broken.press_calls == ["ArrowRight", "ArrowLeft"]


def test_unexpected_error_outside_slider_confirmation_degrades_to_skip(monkeypatch):
    """The plugin's own try/except is defensive-in-depth for anything
    NOT already caught inside slider_confirmation's own read_value()/
    interact() (both already never raise) — exercised directly here via
    a forced failure between those two calls."""
    from plugins.validators import slider_capability as mod

    def _boom(el):
        raise RuntimeError("stale element reference")

    monkeypatch.setattr(mod.slider_confirmation, "read_value", _boom)
    checks = SliderCapabilityPlugin().run(
        _driver_with([_FakeSliderElement()]), FakeLogger(), _component())
    assert checks[0]["status"] == "SKIP"
    assert "interaction error" in checks[0]["reason"]


# ── precheck ─────────────────────────────────────────────────────────────────
def test_precheck_fails_without_selector():
    comp = Component(kind="sliders_generic", source="heuristic", selectors={})
    result = SliderCapabilityPlugin().precheck(FakePlaywrightPage(), comp)
    assert result.ok is False


def test_precheck_fails_when_control_absent():
    driver = FakePlaywrightPage()
    driver.query_selector_all = lambda sel: []
    result = SliderCapabilityPlugin().precheck(driver, _component())
    assert result.ok is False
    assert result.reason == "control not present"


def test_precheck_ok_when_control_present():
    result = SliderCapabilityPlugin().precheck(
        _driver_with([_FakeSliderElement()]), _component())
    assert result.ok is True


def test_plugin_registered_for_sliders_generic():
    from plugins.registry import PluginRegistry
    matches = PluginRegistry.plugins_for("sliders_generic")
    assert matches and matches[0].name == "slider_capability"
