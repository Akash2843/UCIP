"""Unit tests — discovery/slider_confirmation.py (Universal Discovery
Slider Interaction Milestone). Uses a local fake element (a Playwright-
shaped ElementHandle stand-in with .evaluate/.press/.get_attribute) rather
than extending the shared conftest fakes, since no other test needs this
exact shape yet."""
from playwright.sync_api import Error as PlaywrightError

from discovery import slider_confirmation as sc

from tests.conftest import FakePlaywrightPage, FakeLogger


class _FakeSliderElement:
    """Minimal Playwright ElementHandle stand-in: evaluate() (for
    el.tagName/el.value reads), get_attribute(), press()."""

    def __init__(self, tag_name="input", attrs=None, interactable=True,
                press_effect=None):
        self.tag_name = tag_name
        self.attrs = dict(attrs or {})
        self.press_calls = []
        self._interactable = interactable
        self._press_effect = press_effect

    def get_attribute(self, name):
        return self.attrs.get(name)

    def evaluate(self, script):
        if "el.tagName" in script:
            return self.tag_name.upper()
        if "el.value" in script:
            return self.attrs.get("value")
        return None

    def press(self, key):
        self.press_calls.append(key)
        if not self._interactable:
            raise PlaywrightError("element is not enabled")
        if self._press_effect:
            self._press_effect(key, self.attrs)


# ── read_value() ─────────────────────────────────────────────────────────────
def test_read_value_prefers_aria_valuenow_over_native_value():
    el = _FakeSliderElement(tag_name="input", attrs={"aria-valuenow": "7", "value": "3"})
    assert sc.read_value(el) == 7.0


def test_read_value_falls_back_to_native_value_for_input():
    el = _FakeSliderElement(tag_name="input", attrs={"value": "42"})
    assert sc.read_value(el) == 42.0


def test_read_value_role_slider_uses_aria_valuenow():
    el = _FakeSliderElement(tag_name="div", attrs={"aria-valuenow": "5"})
    assert sc.read_value(el) == 5.0


def test_read_value_none_when_nothing_readable():
    el = _FakeSliderElement(tag_name="div", attrs={})
    assert sc.read_value(el) is None


def test_read_value_non_input_with_no_aria_valuenow_is_none():
    """A [role='slider'] div has no native .value at all — only
    aria-valuenow can ever ground it."""
    el = _FakeSliderElement(tag_name="div", attrs={"value": "9"})
    assert sc.read_value(el) is None


def test_read_value_non_numeric_returns_raw_string():
    el = _FakeSliderElement(tag_name="input", attrs={"aria-valuenow": "medium"})
    assert sc.read_value(el) == "medium"


def test_read_value_never_raises():
    class _Boom:
        def get_attribute(self, name):
            raise RuntimeError("stale element")
    assert sc.read_value(_Boom()) is None


# ── interact() ───────────────────────────────────────────────────────────────
def _bump(delta_for_right=1):
    def _effect(key, attrs):
        cur = float(attrs.get("value", attrs.get("aria-valuenow", 0)))
        delta = delta_for_right if key == "ArrowRight" else -delta_for_right
        if "value" in attrs:
            attrs["value"] = str(cur + delta)
        else:
            attrs["aria-valuenow"] = str(cur + delta)
    return _effect


def test_interact_confirms_on_arrow_right():
    el = _FakeSliderElement(tag_name="input", attrs={"value": "5"},
                            press_effect=_bump())
    assert sc.interact(FakePlaywrightPage(), el, before=5.0) is True
    assert el.press_calls == ["ArrowRight"]


def test_interact_falls_back_to_arrow_left_when_already_at_max():
    """ArrowRight is a no-op (boundary) -- ArrowLeft must still be tried."""
    def _max_boundary(key, attrs):
        if key == "ArrowLeft":
            attrs["value"] = "4"
        # ArrowRight: no-op, already at max
    el = _FakeSliderElement(tag_name="input", attrs={"value": "5"},
                            press_effect=_max_boundary)
    assert sc.interact(FakePlaywrightPage(), el, before=5.0) is True
    assert el.press_calls == ["ArrowRight", "ArrowLeft"]


def test_interact_false_when_neither_direction_changes():
    el = _FakeSliderElement(tag_name="input", attrs={"value": "5"},
                            press_effect=None)   # no-op both ways
    assert sc.interact(FakePlaywrightPage(), el, before=5.0) is False
    assert el.press_calls == ["ArrowRight", "ArrowLeft"]


def test_interact_js_fallback_used_for_native_input_when_not_interactable():
    driver = FakePlaywrightPage()
    calls = []
    driver.evaluate = lambda script, arg=None: (calls.append(arg) or True)
    el = _FakeSliderElement(tag_name="input", attrs={"value": "5"}, interactable=False)
    # read_value is called by the caller in confirm(), not interact() itself;
    # interact() only compares against `before` — the JS fallback here can't
    # actually mutate attrs (it's driver.evaluate, not press()), so this
    # only proves the fallback was ATTEMPTED, not that a real nudge engine
    # ran (that JS payload is exercised live, not via this fake).
    sc.interact(driver, el, before=5.0)
    assert calls, "JS fallback must be attempted for a native <input> when press() fails"


def test_interact_never_uses_js_fallback_for_role_slider():
    """A custom [role='slider'] widget's aria-valuenow is a REFLECTION of
    its own JS state -- forcing it via the JS fallback would fabricate a
    false confirmation, so the fallback must never even be attempted."""
    driver = FakePlaywrightPage()
    calls = []
    driver.evaluate = lambda script, arg=None: (calls.append(arg) or True)
    el = _FakeSliderElement(tag_name="div", attrs={"aria-valuenow": "5"}, interactable=False)
    result = sc.interact(driver, el, before=5.0)
    assert result is False
    assert calls == [], "JS fallback must never be attempted for [role='slider']"


def test_interact_never_raises():
    class _Boom:
        tag_name = "input"
        def evaluate(self, script):
            return "INPUT"
        def press(self, key):
            raise RuntimeError("boom")
    assert sc.interact(FakePlaywrightPage(), _Boom(), before=5.0) is False


# ── confirm() ────────────────────────────────────────────────────────────────
_CSS = "input[type='range'], [role='slider']"


class _SliderWorld:
    def __init__(self, before_value="5", changes=True, tag="input",
                url="https://example.com/configurator", navigates=False):
        self.url = url
        self.driver = FakePlaywrightPage(url=url)
        self.attr_key = "value" if tag == "input" else "aria-valuenow"
        self.el = _FakeSliderElement(tag_name=tag, attrs={self.attr_key: before_value})
        self.driver.query_selector_all = lambda sel: ([self.el] if sel == _CSS else [])

        def _on_key(key, attrs):
            if navigates:
                self.driver.url = "https://example.com/other-page"
                return
            if not changes:
                return
            cur = float(attrs.get(self.attr_key, 0))
            delta = 1 if key == "ArrowRight" else -1
            attrs[self.attr_key] = str(cur + delta)

        self.el._press_effect = _on_key


def test_confirm_true_for_native_input():
    world = _SliderWorld(tag="input", changes=True)
    assert sc.confirm(world.driver, FakeLogger(), _CSS) is True


def test_confirm_true_for_role_slider():
    world = _SliderWorld(tag="div", changes=True)   # aria-valuenow ground truth
    assert sc.confirm(world.driver, FakeLogger(), _CSS) is True


def test_confirm_false_when_no_element_present():
    driver = FakePlaywrightPage()
    driver.query_selector_all = lambda sel: []
    assert sc.confirm(driver, FakeLogger(), _CSS) is False


def test_confirm_false_when_no_readable_value():
    world = _SliderWorld(tag="div", before_value=None, changes=True)
    world.el.attrs = {}   # no aria-valuenow, no value
    assert sc.confirm(world.driver, FakeLogger(), _CSS) is False


def test_confirm_false_when_value_never_changes():
    world = _SliderWorld(tag="input", changes=False)
    assert sc.confirm(world.driver, FakeLogger(), _CSS) is False


def test_confirm_rejects_navigation_even_if_value_looks_changed():
    world = _SliderWorld(tag="input", navigates=True)
    assert sc.confirm(world.driver, FakeLogger(), _CSS) is False


def test_confirm_never_raises():
    driver = FakePlaywrightPage()
    def boom(sel):
        raise RuntimeError("page died")
    driver.query_selector_all = boom
    assert sc.confirm(driver, FakeLogger(), _CSS) is False
