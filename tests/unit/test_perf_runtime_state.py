"""Unit tests — perf/runtime_state.py capture_runtime_state().

Regression coverage for the two hard architecture rules this module exists
to uphold:

  1. Exactly ONE driver.evaluate() call per capture_runtime_state() call —
     "never allow multiple page.evaluate() calls per snapshot." This is the
     single most important invariant here and gets its own dedicated,
     fail-without-fix-proved test.
  2. `variant` is always echoed back from the caller-supplied argument,
     never scraped from the DOM — the reference site exposes no reliable
     "active variant" DOM signal (see the module docstring in
     perf/runtime_state.py). This must hold even when the evaluate()
     result is silent about variant, when evaluate() raises, and when
     evaluate() returns a non-dict.

Uses the same FakePlaywrightPage/script_router pattern as
test_color_page.py and test_environment_page.py.
"""
from playwright.sync_api import Error as PlaywrightError

from perf.runtime_state import capture_runtime_state

from tests.conftest import FakePlaywrightPage

_REPRESENTATIVE_SNAPSHOT = {
    "color": {"selected_name": "Grandeur Grey", "active_attr": "grandeur-grey"},
    "environment": "day",
    "doors": True,
    "windows": False,
    "orvm": True,
    "lights": None,
    "wheels": True,
    "hotspots": False,
    "interior_active": True,
    "accessories": ["roof-rail", "mud-flap"],
}


def test_evaluate_called_exactly_once_per_capture():
    driver = FakePlaywrightPage(
        script_router=lambda script, arg=None: dict(_REPRESENTATIVE_SNAPSHOT)
    )

    capture_runtime_state(driver, variant="Sigma MT")

    assert len(driver.script_calls) == 1


def test_returned_state_includes_representative_snapshot_fields():
    driver = FakePlaywrightPage(
        script_router=lambda script, arg=None: dict(_REPRESENTATIVE_SNAPSHOT)
    )

    state = capture_runtime_state(driver, variant="Sigma MT")

    assert state["color"] == _REPRESENTATIVE_SNAPSHOT["color"]
    assert state["environment"] == "day"
    assert state["doors"] is True
    assert state["windows"] is False
    assert state["orvm"] is True
    assert state["lights"] is None
    assert state["wheels"] is True
    assert state["hotspots"] is False
    assert state["interior_active"] is True
    assert state["accessories"] == ["roof-rail", "mud-flap"]


def test_variant_is_echoed_verbatim_even_when_evaluate_result_is_silent_about_it():
    # The router's returned dict deliberately contains no "variant" key at
    # all -- proves the value in the returned state comes from the
    # `variant` parameter, never from anything DOM-derived/evaluate()-derived.
    driver = FakePlaywrightPage(
        script_router=lambda script, arg=None: dict(_REPRESENTATIVE_SNAPSHOT)
    )

    state = capture_runtime_state(driver, variant="Delta AT")

    assert state["variant"] == "Delta AT"


def test_variant_still_populated_when_evaluate_raises_playwright_error():
    def boom(script, arg=None):
        raise PlaywrightError("page navigated away mid-evaluate")

    driver = FakePlaywrightPage(script_router=boom)

    state = capture_runtime_state(driver, variant="Zeta MT")

    assert state["variant"] == "Zeta MT"
    assert isinstance(state, dict)


def test_variant_still_populated_when_evaluate_returns_non_dict():
    driver = FakePlaywrightPage(script_router=lambda script, arg=None: None)

    state = capture_runtime_state(driver, variant="Alpha AT")

    assert state["variant"] == "Alpha AT"
    assert isinstance(state, dict)


def test_default_variant_argument_is_empty_string_when_omitted():
    driver = FakePlaywrightPage(
        script_router=lambda script, arg=None: dict(_REPRESENTATIVE_SNAPSHOT)
    )

    state = capture_runtime_state(driver)

    assert state["variant"] == ""
