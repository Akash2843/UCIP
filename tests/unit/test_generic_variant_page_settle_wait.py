"""Unit tests -- discovery/generic_variant_page.py's additive post-click
settle confirmation (Phase 8 Medium: Fixed sleeps in generic variant
picker, 2026-08).

_click_tagged()/_click_radio()/_select_option() each used an unconditional
fixed time.sleep(1.5) after the click as their ONLY settle mechanism --
correct for pages/variant_page.py (tuned against one known, live-tested
site family) but a real risk for GenericVariantPage specifically, since
this is the fallback tier used only on an UNKNOWN, differently-built
configurator with no site to have tuned that duration against. This adds
ONE small, bounded, additive SmartWait confirmation (for_canvas_stable() +
for_network_idle(), _POST_CLICK_SETTLE_TIMEOUT_S=5.0) AFTER the existing
fixed sleep -- never replacing or shortening it.

Existing behavioral coverage for discover_variants()/select_and_confirm()'s
own click/dispatch/return contract already lives in tests/integration/
test_generic_variant_page.py -- untouched and still green after this
change. These tests instead prove (1) the existing fixed sleeps are
completely unchanged, (2) the new settle confirmation genuinely runs
after them for all three selection kinds (and only on a successful
click), (3) it's bounded -- never hangs even when the underlying signal
never stabilizes, and (4) select_and_confirm()'s own True/False contract
is unaffected by whatever the new confirmation observes.
"""
from __future__ import annotations

import inspect

import pytest

from discovery.generic_variant_page import GenericVariantPage
from utils.waits import SmartWait

from tests.conftest import FakeLogger, FakePlaywrightPage


class _FakeCardElement:
    def __init__(self, text=""):
        self._text = text

    def evaluate(self, script):
        if "innerText" in script:
            return self._text
        return None


class _FakeSelectElement:
    def __init__(self):
        self.selected = None

    def select_option(self, label=None):
        self.selected = label


@pytest.fixture(autouse=True)
def _fast_sleep(monkeypatch):
    # Same neutralization tests/integration/test_generic_variant_page.py
    # already uses -- time is one shared, process-wide module object, so
    # this also neutralizes utils/waits.py's own time.sleep() polling
    # calls inside for_canvas_stable()/for_network_idle(), not just this
    # module's own fixed sleeps.
    monkeypatch.setattr("discovery.generic_variant_page.time.sleep", lambda s: None)
    yield


class _World:
    """Router driving both the click/scroll evaluate() calls
    GenericVariantPage's own selection methods issue AND the
    for_canvas_stable()/for_network_idle() scripts SmartWait issues --
    matched by substring."""

    def __init__(self, canvas_sig=None, network_count=None):
        self._canvas_sig = canvas_sig if canvas_sig is not None else ["48211:0"]
        self._network_count = network_count if network_count is not None else 10
        self.canvas_calls = 0
        self.network_calls = 0

    def router(self, script, arg=None):
        if "toDataURL" in script:
            self.canvas_calls += 1
            return self._canvas_sig
        if "getEntriesByType" in script:
            self.network_calls += 1
            return self._network_count
        if script == GenericVariantPage._RADIO_LABEL_JS:
            # _click_radio() reads the label via driver.evaluate(script, el)
            # rather than el.evaluate(...) -- the fake element's own text
            # comes back through the router, keyed off the element itself.
            return getattr(arg, "_text", "")
        return None

    def driver(self, elements=None):
        return FakePlaywrightPage(elements=elements or {}, script_router=self.router)


def _confirmed_world():
    """Both signals already at steady-state -- the common case: an
    already-settled page, confirmed in the minimum number of polls."""
    return _World(canvas_sig=["48211:0"], network_count=10)


class _NeverSettlingWorld:
    """Canvas keeps changing frame-to-frame and network keeps growing --
    the worst case a genuinely still-busy page could look like."""

    def __init__(self):
        self.canvas_calls = 0
        self.network_calls = 0

    def router(self, script, arg=None):
        if "toDataURL" in script:
            self.canvas_calls += 1
            return [f"sig-{self.canvas_calls}"]     # a new value every call -> never equal
        if "getEntriesByType" in script:
            self.network_calls += 1
            return self.network_calls               # keeps growing -> never idle
        return None

    def driver(self, elements=None):
        return FakePlaywrightPage(elements=elements or {}, script_router=self.router)


class _NoSignalWorld:
    """No canvas on the page and an unreadable Performance API -- the
    generic-site case with nothing at all to observe."""

    def router(self, script, arg=None):
        if "toDataURL" in script:
            return []                 # no canvas -- for_canvas_stable() returns False immediately
        if "getEntriesByType" in script:
            return "not-a-number"     # unreadable -- for_network_idle() returns False immediately
        return None

    def driver(self, elements=None):
        return FakePlaywrightPage(elements=elements or {}, script_router=self.router)


def _card_page(world):
    driver = world.driver(elements={GenericVariantPage._CARD_CSS: [_FakeCardElement(text="A")]})
    return GenericVariantPage(driver, FakeLogger()), driver


def _radio_page(world):
    driver = world.driver(elements={GenericVariantPage._RADIO_CSS: [_FakeCardElement(text="A")]})
    return GenericVariantPage(driver, FakeLogger()), driver


def _select_page(world):
    driver = world.driver(elements={GenericVariantPage._SELECT_CSS: [_FakeSelectElement()]})
    return GenericVariantPage(driver, FakeLogger()), driver


# ── existing fixed sleeps are completely unchanged ──────────────────────────
def test_existing_fixed_sleeps_unchanged_in_click_tagged():
    src = inspect.getsource(GenericVariantPage._click_tagged)
    assert "time.sleep(0.3)" in src
    assert "time.sleep(1.5)" in src


def test_existing_fixed_sleeps_unchanged_in_click_radio():
    src = inspect.getsource(GenericVariantPage._click_radio)
    assert "time.sleep(0.3)" in src
    assert "time.sleep(1.5)" in src


def test_existing_fixed_sleep_unchanged_in_select_option():
    src = inspect.getsource(GenericVariantPage._select_option)
    assert "time.sleep(1.5)" in src


# ── the new settle confirmation genuinely runs after the fixed sleep ────────
def test_click_tagged_calls_confirm_settle_after_click(monkeypatch):
    calls = []
    monkeypatch.setattr(GenericVariantPage, "_confirm_settle", lambda self: calls.append(True))
    page, driver = _card_page(_confirmed_world())

    assert page._click_tagged(GenericVariantPage._CARD_CSS, "A") is True
    assert calls == [True]


def test_click_radio_calls_confirm_settle_after_click(monkeypatch):
    calls = []
    monkeypatch.setattr(GenericVariantPage, "_confirm_settle", lambda self: calls.append(True))
    page, driver = _radio_page(_confirmed_world())

    assert page._click_radio("A") is True
    assert calls == [True]


def test_select_option_calls_confirm_settle_after_select(monkeypatch):
    calls = []
    monkeypatch.setattr(GenericVariantPage, "_confirm_settle", lambda self: calls.append(True))
    page, driver = _select_page(_confirmed_world())

    assert page._select_option("A") is True
    assert calls == [True]


def test_confirm_settle_not_called_on_click_failure(monkeypatch):
    """No matching element -- the click path is never reached, so the
    settle confirmation must never fire either."""
    calls = []
    monkeypatch.setattr(GenericVariantPage, "_confirm_settle", lambda self: calls.append(True))
    page, driver = _card_page(_confirmed_world())

    assert page._click_tagged(GenericVariantPage._CARD_CSS, "NOT_THERE") is False
    assert calls == []


# ── _confirm_settle() standalone correctness ────────────────────────────────
def test_confirm_settle_uses_the_configured_timeout(monkeypatch):
    captured = {}
    real_init = SmartWait.__init__

    def _spy_init(self, driver, timeout=30):
        captured["timeout"] = timeout
        return real_init(self, driver, timeout=timeout)

    monkeypatch.setattr(SmartWait, "__init__", _spy_init)
    page, driver = _card_page(_confirmed_world())

    page._confirm_settle()

    assert captured["timeout"] == GenericVariantPage._POST_CLICK_SETTLE_TIMEOUT_S


def test_confirm_settle_returns_quickly_when_already_settled():
    world = _confirmed_world()
    page, driver = _card_page(world)

    page._confirm_settle()   # must not raise, must not hang (sleep is neutralized)

    assert world.canvas_calls >= 1
    assert world.network_calls >= 1


def test_confirm_settle_never_raises_with_no_signal_to_observe():
    page, driver = _card_page(_NoSignalWorld())
    page._confirm_settle()   # no canvas, unreadable network -- must not raise


def test_confirm_settle_bounded_when_signal_never_settles(monkeypatch):
    """The crux of "bounded, not runaway": a page whose canvas/network
    signal never stabilizes must not hang -- SmartWait's own deadline
    (time.time()-bound, not sleep-call-count-bound) still applies even
    with sleep neutralized. Shrink the class timeout so this test doesn't
    burn the full real _POST_CLICK_SETTLE_TIMEOUT_S."""
    monkeypatch.setattr(GenericVariantPage, "_POST_CLICK_SETTLE_TIMEOUT_S", 0.05)
    page, driver = _card_page(_NeverSettlingWorld())

    page._confirm_settle()   # must return, not hang, even though nothing ever stabilizes


# ── select_and_confirm()'s True/False contract is unaffected ────────────────
def test_click_tagged_still_returns_true_when_signal_never_settles(monkeypatch):
    monkeypatch.setattr(GenericVariantPage, "_POST_CLICK_SETTLE_TIMEOUT_S", 0.05)
    page, driver = _card_page(_NeverSettlingWorld())

    assert page._click_tagged(GenericVariantPage._CARD_CSS, "A") is True


def test_click_tagged_still_returns_true_with_no_signal_to_observe():
    page, driver = _card_page(_NoSignalWorld())

    assert page._click_tagged(GenericVariantPage._CARD_CSS, "A") is True
