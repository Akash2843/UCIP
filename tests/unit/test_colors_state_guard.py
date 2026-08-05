"""Unit tests — ColorsPlugin's null/undefined active-color state guard.

Covers the exact scenario that motivated this: a console-injected null
(or a dropped 3D-engine state) that a plain expected-vs-actual name
mismatch would otherwise treat as an ordinary per-color FAIL rather than
"verification itself is no longer trustworthy." Two independent paths are
tested: the DOM-only fallback (two proxies must agree) and the discovered
runtime-API engine signal (authoritative when discovery found it — and,
critically, able to catch corruption even when both DOM proxies still look
healthy, which is the gap the engine signal exists to close).

Uses tests/conftest.py's FakeDriver/FakeLogger convention plus a minimal
duck-typed _FakePage standing in for pages.color_page.ColorPage, so this
exercises ColorsPlugin's own orchestration/branching logic without needing
a real Selenium/WebDriverWait environment underneath ColorPage.
"""
from __future__ import annotations

import plugins  # noqa: F401 — registers all shipped plugins

from discovery.blueprint import RuntimeApiInfo, WebsiteBlueprint
from discovery.one3d_inventory import One3DInventory
from plugins.validators.colors import ColorsPlugin

from tests.conftest import FakeDriver, FakeLogger, FakePlaywrightPage


class _FakePage:
    """Duck-typed stand-in for ColorPage — only the public surface
    ColorsPlugin._validate_with_state_guard actually calls."""

    def __init__(self, colors, active_attr="", display_text=""):
        self._colors = list(colors)
        self._active_attr = active_attr
        self._display_text = display_text
        self._COLOR_DWELL_SECONDS = 0.0
        self.expanded = False
        self.collapsed = False
        self.validated = []

    def expand_panel(self, variant=""):
        self.expanded = True
        return True

    def discover_colors(self, variant=""):
        return list(self._colors)

    def select_color(self, color, variant=""):
        return True

    def get_active_color_from_dom(self):
        return self._active_attr

    def get_selected_color_name(self):
        return self._display_text

    def validate_color(self, color, variant=""):
        self.validated.append(color)
        return True

    def collapse_panel(self):
        self.collapsed = True


class _FakePageExpandFails(_FakePage):
    """expand_panel() fails after precheck already confirmed a real color
    control exists — the exact scenario a real site reproduced (arrow
    found and clicked, but no color elements appeared within the wait).
    Inherits every other method from _FakePage unchanged."""

    def expand_panel(self, variant=""):
        self.expanded = False
        return False


def _blueprint_with_engine_api(methods=("getColorData",), global_name="ONE3D"):
    info = RuntimeApiInfo(
        present=True,
        global_name=global_name,
        inventory=One3DInventory(methods=set(methods)),
    )
    return WebsiteBlueprint(one3d=info)


# ── DOM-only fallback (no runtime API discovered) ──────────────────────────
def test_dom_fallback_passes_through_when_both_signals_healthy():
    page = _FakePage(colors=["Red", "Blue"], active_attr="Red", display_text="Red")
    driver, logger = FakeDriver(), FakeLogger()

    results = ColorsPlugin()._validate_with_state_guard(driver, logger, page, "V1", None)

    assert results == {"Red": True, "Blue": True}
    assert page.validated == ["Red", "Blue"]
    assert page.collapsed is True


def test_dom_fallback_breaks_loop_when_both_signals_lost():
    page = _FakePage(colors=["Red", "Blue"], active_attr="null", display_text="")
    driver, logger = FakeDriver(), FakeLogger()

    results = ColorsPlugin()._validate_with_state_guard(driver, logger, page, "V1", None)

    assert results == {"Red": False, "color_state_integrity": False}
    assert page.validated == []  # aborted before validate_color for "Blue"
    assert page.collapsed is True
    assert any("Red" in m for m in logger.messages("FAIL"))


def test_dom_fallback_does_not_flag_one_stale_signal_alone():
    # Display text lags behind but the checked-radio attribute is healthy —
    # requiring agreement from both avoids a false corruption flag here.
    page = _FakePage(colors=["Red"], active_attr="Red", display_text="")
    driver, logger = FakeDriver(), FakeLogger()

    results = ColorsPlugin()._validate_with_state_guard(driver, logger, page, "V1", None)

    assert results == {"Red": True}


# ── Expand-panel failure (silent-pass finding, Tier 2 real-world campaign) ─
def test_expand_panel_failure_reports_explicit_fail_not_empty_result():
    """THE fix: an empty {} here previously normalised to zero checks and
    defaulted to PASS — a genuine interaction failure (precheck already
    confirmed a real color control exists) must report FAIL, not silently
    nothing."""
    page = _FakePageExpandFails(colors=[])
    driver, logger = FakeDriver(), FakeLogger()

    results = ColorsPlugin()._validate_with_state_guard(driver, logger, page, "V1", None)

    assert isinstance(results, list) and len(results) == 1
    assert results[0]["status"] == "FAIL"
    assert results[0]["name"] == "color_panel_expand"
    assert "reason" in results[0]
    assert page.validated == []
    assert page.collapsed is False  # never reached — expand failed first


# ── Engine runtime-API signal (authoritative when discovered) ─────────────
def test_engine_signal_catches_corruption_dom_proxies_miss():
    # The exact gap this closes: DOM proxies still read a plausible value,
    # but the engine's own getColorData() reports null/undefined.
    page = _FakePage(colors=["Red", "Blue"], active_attr="Red", display_text="Red")
    driver = FakePlaywrightPage(script_router=lambda script, arg=None: None)
    logger = FakeLogger()
    blueprint = _blueprint_with_engine_api()

    results = ColorsPlugin()._validate_with_state_guard(driver, logger, page, "V1", blueprint)

    assert results == {"Red": False, "color_state_integrity": False}
    assert page.validated == []
    assert any("getColorData" in m for m in logger.messages("FAIL"))


def test_engine_signal_healthy_runs_full_list():
    page = _FakePage(colors=["Red", "Blue"], active_attr="Red", display_text="Red")
    driver = FakePlaywrightPage(script_router=lambda script, arg=None: {"name": "Red", "hex": "#ff0000"})
    logger = FakeLogger()
    blueprint = _blueprint_with_engine_api()

    results = ColorsPlugin()._validate_with_state_guard(driver, logger, page, "V1", blueprint)

    assert results == {"Red": True, "Blue": True}
    assert page.validated == ["Red", "Blue"]


def test_engine_signal_ignored_when_getter_not_in_discovered_inventory():
    # getColorData was never proven to exist on this site -- must fall back
    # to the DOM-only path rather than guessing at an undiscovered method.
    page = _FakePage(colors=["Red"], active_attr="Red", display_text="Red")
    driver = FakeDriver(script_router=lambda script, *args: (_ for _ in ()).throw(
        AssertionError("engine getter must not be called when undiscovered")
    ))
    logger = FakeLogger()
    blueprint = _blueprint_with_engine_api(methods=("getVariantList",))

    results = ColorsPlugin()._validate_with_state_guard(driver, logger, page, "V1", blueprint)

    assert results == {"Red": True}


# ── _read_engine_color_state ────────────────────────────────────────────────
def test_read_engine_color_state_unavailable_without_blueprint():
    driver = FakeDriver()
    available, value = ColorsPlugin._read_engine_color_state(driver, None)
    assert (available, value) == (False, None)


def test_read_engine_color_state_unavailable_when_not_present():
    driver = FakeDriver()
    blueprint = WebsiteBlueprint(one3d=RuntimeApiInfo(present=False))
    available, value = ColorsPlugin._read_engine_color_state(driver, blueprint)
    assert (available, value) == (False, None)


def test_read_engine_color_state_calls_discovered_global_and_method():
    seen = {}

    def router(script, arg=None):
        seen["args"] = arg
        return {"colorId": "grandeur-grey"}

    driver = FakePlaywrightPage(script_router=router)
    blueprint = _blueprint_with_engine_api(global_name="MyEngine")

    available, value = ColorsPlugin._read_engine_color_state(driver, blueprint)

    assert available is True
    assert value == {"colorId": "grandeur-grey"}
    # Playwright's evaluate(script, arg) takes ONE arg, where Selenium's
    # execute_script(script, *args) took a tuple — so the recorded value is
    # the packed [global_name, method_name] list, not a 2-tuple.
    assert seen["args"] == ["MyEngine", "getColorData"]


def test_read_engine_color_state_driver_exception_is_unavailable_not_corrupted():
    def router(script, arg=None):
        raise RuntimeError("session gone")

    driver = FakePlaywrightPage(script_router=router)
    blueprint = _blueprint_with_engine_api()

    available, value = ColorsPlugin._read_engine_color_state(driver, blueprint)
    assert (available, value) == (False, None)


# ── _is_lost_value ───────────────────────────────────────────────────────────
def test_is_lost_value_none_and_sentinel_strings():
    assert ColorsPlugin._is_lost_value(None) is True
    assert ColorsPlugin._is_lost_value("") is True
    assert ColorsPlugin._is_lost_value("null") is True
    assert ColorsPlugin._is_lost_value("Undefined") is True
    assert ColorsPlugin._is_lost_value("  NaN  ") is True


def test_is_lost_value_empty_collections():
    assert ColorsPlugin._is_lost_value([]) is True
    assert ColorsPlugin._is_lost_value({}) is True


def test_is_lost_value_real_payload_is_not_lost():
    assert ColorsPlugin._is_lost_value("Pearl Arctic White") is False
    assert ColorsPlugin._is_lost_value({"colorId": "red"}) is False
    assert ColorsPlugin._is_lost_value(["red", "blue"]) is False
