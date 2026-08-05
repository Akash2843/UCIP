"""Unit tests — pages/_toggle_mixin.py (ToggleMixin), the shared ON/OFF
toggle-validation logic mixed into Doors/Windows/ORVM/Lights/Wheels/Hotspots
page objects.

No dedicated test existed for this mixin before its Playwright migration
(Phase 5) — see the migration's dependency-verification report for that
file. These tests exercise the REAL ToggleMixin + REAL BasePage composition
(not a mocked approximation) against tests.conftest.FakePlaywrightPage,
mirroring the exact class composition every real toggle page uses:
    class SomePage(BasePage, ToggleMixin): ...
"""
import pytest

from pages import _toggle_mixin as toggle_mixin_module
from pages.base_page import BasePage
from pages._toggle_mixin import ToggleMixin
from pages.doors_page import DoorsPage
from pages.windows_page import WindowsPage
from pages.orvm_page import ORVMPage
from pages.lights_page import LightsPage
from pages.wheels_page import WheelsPage
from pages.hotspots_page import HotspotsPage

from tests.conftest import FakeLogger, FakePlaywrightPage


class _TogglePage(BasePage, ToggleMixin):
    """Exactly the composition every real toggle page (DoorsPage,
    WindowsPage, ORVMPage, LightsPage, WheelsPage, HotspotsPage) uses."""


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    # validate_toggle() no longer sleeps at all (Phase 1 toggle-family
    # event-driven wait optimization, 2026-08 — see
    # pages/_toggle_mixin.py and test_toggle_mixin_event_driven_wait.py,
    # which proves it via real wall-clock timing). BasePage's
    # animation-settle sleep (pause_animation) is no longer called by this
    # mixin either, but this patch is left in place defensively — harmless
    # if some future caller in this composition ever reintroduces one.
    monkeypatch.setattr("pages.base_page.time.sleep", lambda s: None)
    # Shrink the state-confirmation poll window so the "click never changes
    # anything" fallback-path tests don't wait out the real 4s deadline.
    monkeypatch.setattr(toggle_mixin_module, "_STATE_CONFIRM_TIMEOUT", 0.05)
    yield


_CSS = ".toggle-btn"


class _FakeToggleElement:
    """Element double whose class/tooltip-target attributes reflect the
    live world state — mutated only via a real click routed through the
    driver's evaluate(), exactly like a real button's attributes change
    only after a real click, never by a test poking state directly."""

    def __init__(self, world):
        self._world = world

    def get_attribute(self, name):
        if name == "class":
            return "toggle-btn active" if self._world.active else "toggle-btn"
        if name == "tooltip-target":
            return self._world.tooltip
        return None


class _ToggleWorld:
    """Simulated toggle button. `click_effective=False` simulates a click
    that (for whatever DOM/animation reason) never changes rendered state —
    the exact scenario validate_toggle's fallback re-read + FAIL path
    exists to catch."""

    def __init__(self, on_tooltip, off_tooltip, initial_active=False, click_effective=True,
                 desync_class_from_tooltip=False):
        self.on_tooltip = on_tooltip
        self.off_tooltip = off_tooltip
        self.active = initial_active
        self.tooltip = on_tooltip if initial_active else off_tooltip
        self.click_count = 0
        self.click_effective = click_effective
        # Simulates a real animation-lag defect: the tooltip attribute
        # updates immediately on click, but the "active" class never
        # follows (permanently) — used to prove pass_on/pass_off require
        # BOTH signals to agree (AND, not OR).
        self.desync_class_from_tooltip = desync_class_from_tooltip
        self.element = _FakeToggleElement(self)

    def _click(self):
        self.click_count += 1
        if self.click_effective:
            new_active = not self.active
            self.tooltip = self.on_tooltip if new_active else self.off_tooltip
            if not self.desync_class_from_tooltip:
                self.active = new_active

    def router(self, script, arg=None):
        if "click()" in script:
            self._click()
        return None

    def driver(self, css=_CSS):
        return FakePlaywrightPage(elements={css: [self.element]}, script_router=self.router)


def _page(driver, logger=None):
    return _TogglePage(driver, logger or FakeLogger())


# ── _resolve_selector() ──────────────────────────────────────────────────────
def test_resolve_selector_finds_single_string_selector():
    world = _ToggleWorld("Close Door", "Open Door")
    page = _page(world.driver())

    css, el = page._resolve_selector(_CSS, "DOORS", "V1")

    assert css == _CSS
    assert el is not None


def test_resolve_selector_falls_through_list_to_second_candidate():
    world = _ToggleWorld("Close Door", "Open Door")
    driver = world.driver(css=".real-btn")
    page = _page(driver)

    css, el = page._resolve_selector([".missing-btn", ".real-btn"], "DOORS", "V1")

    assert css == ".real-btn"
    assert el is not None


def test_resolve_selector_returns_none_none_when_nothing_matches():
    world = _ToggleWorld("Close Door", "Open Door")
    page = _page(world.driver())

    css, el = page._resolve_selector(".nowhere", "DOORS", "V1")

    assert css is None and el is None


def test_resolve_selector_logs_which_selector_matched():
    world = _ToggleWorld("Close Door", "Open Door")
    logger = FakeLogger()
    page = _page(world.driver(), logger)

    page._resolve_selector(_CSS, "DOORS", "V1")

    assert any(_CSS in m for m in logger.messages("INFO"))


# ── _toggle_state_condition() ────────────────────────────────────────────────
def test_toggle_state_condition_matches_active_and_tooltip():
    world = _ToggleWorld("Close Door", "Open Door", initial_active=True)
    driver = world.driver()
    condition = ToggleMixin._toggle_state_condition(_CSS, False, True, "Close Door")

    assert condition(driver) == ("Close Door", "toggle-btn active")


def test_toggle_state_condition_false_when_active_state_does_not_match():
    """Isolates the active-state check specifically: expected_tooltip is
    set to match the world's ACTUAL (off) tooltip, so if the active-state
    comparison were broken/removed, the tooltip check alone would let this
    incorrectly pass — only a genuinely-working active check returns
    False here."""
    world = _ToggleWorld("Close Door", "Open Door", initial_active=False)
    driver = world.driver()
    condition = ToggleMixin._toggle_state_condition(_CSS, False, True, world.off_tooltip)

    assert condition(driver) is False


def test_toggle_state_condition_false_when_tooltip_mismatches():
    world = _ToggleWorld("Close Door", "Open Door", initial_active=True)
    world.tooltip = "Unexpected Tooltip"
    driver = world.driver()
    condition = ToggleMixin._toggle_state_condition(_CSS, False, True, "Close Door")

    assert condition(driver) is False


def test_toggle_state_condition_hotspot_mode_skips_tooltip_check():
    world = _ToggleWorld("Close Door", "Open Door", initial_active=True)
    world.tooltip = "irrelevant in hotspot mode"
    driver = world.driver()
    condition = ToggleMixin._toggle_state_condition(_CSS, True, True, "ignored")

    assert condition(driver) == (None, "toggle-btn active")


def test_toggle_state_condition_false_when_element_missing():
    driver = FakePlaywrightPage(elements={})
    condition = ToggleMixin._toggle_state_condition(_CSS, False, True, "Close Door")

    assert condition(driver) is False


def test_toggle_state_condition_never_raises_on_playwright_error():
    class _BoomElement:
        def get_attribute(self, name):
            from playwright.sync_api import Error as PlaywrightError
            raise PlaywrightError("element detached")

    driver = FakePlaywrightPage(elements={_CSS: [_BoomElement()]})
    condition = ToggleMixin._toggle_state_condition(_CSS, False, True, "Close Door")

    assert condition(driver) is False


# ── validate_toggle() end-to-end ─────────────────────────────────────────────
def test_validate_toggle_full_success_both_directions():
    world = _ToggleWorld("Close Door", "Open Door", initial_active=False)
    logger = FakeLogger()
    page = _page(world.driver(), logger)

    result = page.validate_toggle("DOORS", _CSS, off_tooltip="Open Door", on_tooltip="Close Door")

    assert result == {"on": True, "off": True}
    assert world.click_count == 2   # exactly one ON click, one OFF click
    assert any("DOORS ON" in m for m in logger.messages("PASS"))
    assert any("DOORS OFF" in m for m in logger.messages("PASS"))


def test_validate_toggle_button_not_found_reports_fail_and_never_clicks():
    world = _ToggleWorld("Close Door", "Open Door")
    logger = FakeLogger()
    page = _page(world.driver(css=".other"), logger)

    result = page.validate_toggle("DOORS", _CSS, off_tooltip="Open Door", on_tooltip="Close Door")

    assert result == {"on": False, "off": False}
    assert world.click_count == 0
    assert any("button not found" in m for m in logger.messages("FAIL"))


def test_validate_toggle_ineffective_click_reports_fail_via_fallback_reread():
    """A click that never changes rendered state must be caught, not
    mistaken for confirmation — but note the OFF leg starts from (and
    never leaves) the OFF state, since the ON click that should have
    moved it never took effect, so OFF's own check is trivially already
    satisfied. This is a real, non-obvious property of a sequential
    ON-then-OFF check on a genuinely broken toggle, not a mixin bug —
    both legs are independently evaluated against whatever state is
    actually observed, never a "did it change" delta."""
    world = _ToggleWorld("Close Door", "Open Door", click_effective=False)
    logger = FakeLogger()
    page = _page(world.driver(), logger)

    result = page.validate_toggle("DOORS", _CSS, off_tooltip="Open Door", on_tooltip="Close Door")

    assert result == {"on": False, "off": True}
    assert world.click_count == 2   # both clicks were attempted
    assert any("DOORS ON" in m for m in logger.messages("FAIL"))
    assert any("DOORS OFF" in m for m in logger.messages("PASS"))


def test_validate_toggle_on_requires_both_tooltip_and_class_to_pass():
    """pass_on/pass_off compute (tooltip == expected) AND ("active" in
    classes) — a real animation-lag defect where the tooltip updates but
    the active class permanently never follows (or vice versa) must not
    be mistaken for success just because one of the two signals agrees.
    Forces the fallback re-read path (the poll never matches, since
    _toggle_state_condition's own active-state check never lets a
    tooltip-only match through either), then checks that path's
    computation specifically."""
    world = _ToggleWorld("Close Door", "Open Door", desync_class_from_tooltip=True)
    page = _page(world.driver())

    result = page.validate_toggle("DOORS", _CSS, off_tooltip="Open Door", on_tooltip="Close Door")

    assert result["on"] is False   # tooltip alone (without the class) is not enough


def test_validate_toggle_hotspot_mode_ignores_tooltip():
    world = _ToggleWorld("anything-on", "anything-off")
    page = _page(world.driver())

    result = page.validate_toggle(
        "HOTSPOT", _CSS, off_tooltip="unused", on_tooltip="unused",
        hotspot_mode=True,
    )

    assert result == {"on": True, "off": True}


def test_validate_toggle_selector_fallback_list_reaches_second_candidate():
    world = _ToggleWorld("Close Door", "Open Door")
    driver = world.driver(css=".actual-btn")
    page = _page(driver)

    result = page.validate_toggle(
        "DOORS", [".missing", ".actual-btn"],
        off_tooltip="Open Door", on_tooltip="Close Door",
    )

    assert result == {"on": True, "off": True}


def test_validate_toggle_on_exception_is_caught_and_off_still_attempted():
    """The ON and OFF blocks are two INDEPENDENT try/except blocks — a
    failure in one (here, the button vanishing right after _resolve_selector
    confirmed it) must never prevent the other from running.

    Starts pre-activated (initial_active=True): a real toggle button has
    no separate "turn on" vs "turn off" click target, only a single click
    that flips whatever the current state is. If ON's click is skipped
    entirely (as simulated here) the button never leaves its starting
    state, so OFF's own click performs a genuine, correct ON->OFF
    transition — proving OFF ran independently via a real state change,
    not a trivially-already-satisfied check."""
    world = _ToggleWorld("Close Door", "Open Door", initial_active=True)
    page = _page(world.driver())

    real_find = page.find
    calls = {"n": 0}

    def _find_once_missing(css):
        calls["n"] += 1
        if calls["n"] == 1:      # the ON branch's own find() call
            return None
        return real_find(css)

    page.find = _find_once_missing

    result = page.validate_toggle("DOORS", _CSS, off_tooltip="Open Door", on_tooltip="Close Door")

    assert result["on"] is False       # ON failed (button reported vanished)
    assert world.click_count == 1      # only OFF's click ever executed
    assert result["off"] is True       # OFF ran independently and succeeded


# ── on_active callback (2026-08-02) ──────────────────────────────────────────
# Additive, optional parameter -- lets a caller (plugins/validators/toggles.py's
# FOVE hook) observe the ON state validate_toggle() already reaches, instead
# of driving a separate probe+restore click cycle after the fact. Every test
# in this section proves the guarantee that made this safe to add to a frozen
# MSIL file: on_active fires once, only on a genuinely-confirmed ON, never
# affects results/click_count/log lines, and a broken observer can never
# break real toggle validation.
def test_on_active_fires_exactly_once_after_a_confirmed_on():
    world = _ToggleWorld("Close Door", "Open Door", initial_active=False)
    page = _page(world.driver())
    calls = []

    result = page.validate_toggle(
        "DOORS", _CSS, off_tooltip="Open Door", on_tooltip="Close Door",
        on_active=lambda: calls.append(1),
    )

    assert calls == [1]
    assert result == {"on": True, "off": True}
    assert world.click_count == 2   # unchanged: on_active drives no click of its own


def test_on_active_never_fires_when_button_not_found():
    world = _ToggleWorld("Close Door", "Open Door")
    page = _page(world.driver(css=".other"))
    calls = []

    result = page.validate_toggle(
        "DOORS", _CSS, off_tooltip="Open Door", on_tooltip="Close Door",
        on_active=lambda: calls.append(1),
    )

    assert calls == []
    assert result == {"on": False, "off": False}


def test_on_active_never_fires_when_click_is_ineffective():
    """Mirrors on_seat_switch's own rule (pages/interior_page.py): never
    call the observer on a failed/unconfirmed transition -- there is
    nothing real to observe then."""
    world = _ToggleWorld("Close Door", "Open Door", click_effective=False)
    page = _page(world.driver())
    calls = []

    result = page.validate_toggle(
        "DOORS", _CSS, off_tooltip="Open Door", on_tooltip="Close Door",
        on_active=lambda: calls.append(1),
    )

    assert calls == []
    assert result == {"on": False, "off": True}


def test_on_active_exception_is_swallowed_and_off_still_runs():
    world = _ToggleWorld("Close Door", "Open Door", initial_active=False)
    logger = FakeLogger()
    page = _page(world.driver(), logger)

    def _boom():
        raise RuntimeError("simulated capture failure")

    result = page.validate_toggle(
        "DOORS", _CSS, off_tooltip="Open Door", on_tooltip="Close Door",
        on_active=_boom,
    )

    # The broken observer must not affect the real validation at all.
    assert result == {"on": True, "off": True}
    assert world.click_count == 2
    assert any("DOORS OFF" in m for m in logger.messages("PASS"))


def test_on_active_hotspot_mode_still_fires_on_confirmed_on():
    world = _ToggleWorld("anything-on", "anything-off")
    page = _page(world.driver())
    calls = []

    result = page.validate_toggle(
        "HOTSPOT", _CSS, off_tooltip="unused", on_tooltip="unused",
        hotspot_mode=True, on_active=lambda: calls.append(1),
    )

    assert calls == [1]
    assert result == {"on": True, "off": True}


def test_omitting_on_active_is_byte_identical_to_before_the_parameter_existed():
    """Default None: zero behavior change for every existing caller —
    same results, same click count, same log lines, with or without the
    parameter even being named at the call site."""
    world_a = _ToggleWorld("Close Door", "Open Door", initial_active=False)
    logger_a = FakeLogger()
    page_a = _page(world_a.driver(), logger_a)
    result_a = page_a.validate_toggle(
        "DOORS", _CSS, off_tooltip="Open Door", on_tooltip="Close Door")

    world_b = _ToggleWorld("Close Door", "Open Door", initial_active=False)
    logger_b = FakeLogger()
    page_b = _page(world_b.driver(), logger_b)
    result_b = page_b.validate_toggle(
        "DOORS", _CSS, off_tooltip="Open Door", on_tooltip="Close Door",
        on_active=None)

    assert result_a == result_b == {"on": True, "off": True}
    assert world_a.click_count == world_b.click_count == 2
    assert logger_a.messages("PASS") == logger_b.messages("PASS")


# ── Page-class passthrough (2026-08-02) ──────────────────────────────────────
# Each dedicated page class's own .validate() is a one-line wrapper around
# validate_toggle() -- these prove the additive on_active parameter actually
# reaches the mixin through all six, not just DoorsPage (already covered
# above via _TogglePage directly).
@pytest.mark.parametrize("page_cls,css,on_tooltip,off_tooltip,kwargs", [
    (DoorsPage, "button.interaction__doors-btn", "Close Door", "Open Door", {}),
    (WindowsPage, "button.interaction__windows-btn", "Close Window", "Open Window", {}),
    (ORVMPage, "button.interaction__orvms-btn", "Open Orvm", "Close Orvm", {}),
    (LightsPage, "button.interaction__lights-btn", "Turn Off Lights", "Turn On Lights", {}),
    (WheelsPage, "button.interaction__wheels-btn", "Align Wheel", "Turn Wheel", {}),
    (HotspotsPage, "button.interaction__hotspot-btn", "Hotspot ON/OFF", "Hotspot ON/OFF", {}),
])
def test_page_class_validate_passes_on_active_through_to_the_mixin(
    page_cls, css, on_tooltip, off_tooltip, kwargs,
):
    world = _ToggleWorld(on_tooltip, off_tooltip, initial_active=False)
    page = page_cls(world.driver(css=css), FakeLogger())
    calls = []

    result = page.validate(variant="V1", on_active=lambda: calls.append(1))

    assert calls == [1]
    assert result == {"on": True, "off": True}


@pytest.mark.parametrize("page_cls,css,on_tooltip,off_tooltip", [
    (DoorsPage, "button.interaction__doors-btn", "Close Door", "Open Door"),
    (WindowsPage, "button.interaction__windows-btn", "Close Window", "Open Window"),
    (ORVMPage, "button.interaction__orvms-btn", "Open Orvm", "Close Orvm"),
    (LightsPage, "button.interaction__lights-btn", "Turn Off Lights", "Turn On Lights"),
    (WheelsPage, "button.interaction__wheels-btn", "Align Wheel", "Turn Wheel"),
    (HotspotsPage, "button.interaction__hotspot-btn", "Hotspot ON/OFF", "Hotspot ON/OFF"),
])
def test_page_class_validate_omitting_on_active_is_unaffected(
    page_cls, css, on_tooltip, off_tooltip,
):
    """Zero behavior change for every existing caller of these six
    .validate() methods -- none of them pass on_active today."""
    world = _ToggleWorld(on_tooltip, off_tooltip, initial_active=False)
    page = page_cls(world.driver(css=css), FakeLogger())

    result = page.validate(variant="V1")

    assert result == {"on": True, "off": True}
    assert world.click_count == 2
