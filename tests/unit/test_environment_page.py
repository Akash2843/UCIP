"""Unit tests — EnvironmentPage's stuck-loading-overlay handling.

THE live regression: the site's own '.loading-screen' background-transition
indicator was observed permanently stuck (still present *minutes* later,
verified against the real Nexa configurator), intercepting clicks in every
module that ran afterward (interior's seat-switch, toggles, tabs) for the
rest of the run. On timeout the page must force-clear it (cosmetic
display/pointer-events only — never touching the DOM structure or site
state) so one stuck background transition can't cascade into failing
everything after it.
"""
import pages.environment_page as environment_page
from pages.environment_page import EnvironmentPage

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage, FakeLogger


def _page(monkeypatch, timeout=0.05, still_visible=True):
    monkeypatch.setattr(environment_page, "_LOADING_CLEAR_TIMEOUT", timeout)
    css = EnvironmentPage._LOADING_SCREEN_CSS
    elements = {css: [FakePlaywrightElement(displayed=True)]} if still_visible else {}
    driver = FakePlaywrightPage(elements=elements)
    return EnvironmentPage(driver, FakeLogger()), driver, css


def test_stuck_overlay_is_force_cleared_on_timeout(monkeypatch):
    page, driver, css = _page(monkeypatch, still_visible=True)

    result = page._wait_for_loading_clear(variant="Sigma MT")

    assert result is False
    force_clear_calls = [
        arg for script, arg in driver.script_calls
        if "pointerEvents" in script
    ]
    assert len(force_clear_calls) == 1
    # Playwright's evaluate(script, arg) takes ONE arg, where Selenium's
    # execute_script(script, *args) took a tuple — so the recorded value is
    # the selector itself rather than a 1-tuple containing it.
    assert force_clear_calls[0] == css
    assert any("force-clearing" in m for m in page._logger.messages("WARNING"))


def test_overlay_already_gone_never_force_clears(monkeypatch):
    page, driver, css = _page(monkeypatch, still_visible=False)

    result = page._wait_for_loading_clear(variant="Sigma MT")

    assert result is True
    assert driver.script_calls == []
    assert not any("force-clearing" in m for m in page._logger.messages("WARNING"))


def test_overlay_gone_check_considers_every_matching_node_not_just_first(monkeypatch):
    """Root-cause regression (progress bar stuck visible after the
    transition actually completed, reproduced live in both Validation
    Workspace and Performance Monitor — both drive this same
    EnvironmentPage). A stale, already-hidden '.loading-screen' node ahead
    of a fresh, still-visible one in DOM order (e.g. a React remount that
    doesn't reuse the previous node) must not be read as "gone" just
    because query_selector() would have picked the hidden node first."""
    monkeypatch.setattr(environment_page, "_LOADING_CLEAR_TIMEOUT", 0.05)
    css = EnvironmentPage._LOADING_SCREEN_CSS
    stale = FakePlaywrightElement(displayed=False)
    fresh = FakePlaywrightElement(displayed=True)
    driver = FakePlaywrightPage(elements={css: [stale, fresh]})
    page = EnvironmentPage(driver, FakeLogger())

    result = page._wait_for_loading_clear(variant="Sigma MT")

    # The overlay is genuinely still visible (via `fresh`) — must NOT be
    # reported as cleared just because the first matching node is hidden.
    assert result is False
    assert any("force-clearing" in m for m in page._logger.messages("WARNING"))


def test_overlay_gone_true_when_every_matching_node_hidden(monkeypatch):
    """No regression on the multi-node case where every match really is
    hidden — must still report "gone" without ever force-clearing."""
    monkeypatch.setattr(environment_page, "_LOADING_CLEAR_TIMEOUT", 0.05)
    css = EnvironmentPage._LOADING_SCREEN_CSS
    driver = FakePlaywrightPage(elements={
        css: [FakePlaywrightElement(displayed=False), FakePlaywrightElement(displayed=False)],
    })
    page = EnvironmentPage(driver, FakeLogger())

    result = page._wait_for_loading_clear(variant="Sigma MT")

    assert result is True
    assert driver.script_calls == []


def test_force_clear_failure_is_logged_never_raised(monkeypatch):
    page, driver, css = _page(monkeypatch, still_visible=True)

    def boom(script, arg=None):
        raise RuntimeError("page navigated away")
    driver.evaluate = boom

    result = page._wait_for_loading_clear(variant="Sigma MT")

    assert result is False   # never raises out of the method
    assert any("Could not force-clear" in m for m in page._logger.messages("WARNING"))


# ── _close_panel() verification (2026-08-01) ────────────────────────────────
# Regression coverage for the confirmed defect: _close_panel() existed but
# was never called anywhere in validate_all_environments() (which instead
# assumed "the panel auto-closes after a selection"), and even on its own it
# never verified the click actually closed anything — together the root
# cause of the shared overlay_guard "New panel opened by a probe click could
# not be closed" warning for this module.
def _first_card_css():
    return EnvironmentPage._CARD_CSS.format(env=EnvironmentPage._ENVIRONMENTS[0])


def test_close_panel_returns_true_when_cards_become_invisible(monkeypatch):
    monkeypatch.setattr(environment_page.time, "sleep", lambda s: None)
    card = FakePlaywrightElement(displayed=True)
    btn = FakePlaywrightElement(displayed=True)
    driver = FakePlaywrightPage(elements={
        EnvironmentPage._PANEL_BTN_CSS: [btn],
        _first_card_css(): [card],
    })
    page = EnvironmentPage(driver, FakeLogger())

    def _click_hides(script, arg=None):
        card._displayed = False   # simulates the site's own collapse
        return None

    driver.script_router = _click_hides

    assert page._close_panel(variant="Sigma MT") is True


def test_close_panel_returns_false_when_cards_stay_visible(monkeypatch):
    monkeypatch.setattr(environment_page.time, "sleep", lambda s: None)
    monkeypatch.setattr(environment_page, "_CLOSE_CONFIRM_TIMEOUT", 0.05)
    card = FakePlaywrightElement(displayed=True)
    btn = FakePlaywrightElement(displayed=True)
    driver = FakePlaywrightPage(elements={
        EnvironmentPage._PANEL_BTN_CSS: [btn],
        _first_card_css(): [card],
    })
    page = EnvironmentPage(driver, FakeLogger())

    assert page._close_panel(variant="Sigma MT") is False


def test_close_panel_returns_false_when_button_never_clickable(monkeypatch):
    driver = FakePlaywrightPage(elements={})
    page = EnvironmentPage(driver, FakeLogger())

    assert page._close_panel(variant="Sigma MT") is False


# ── validate_all_environments() actually calls _close_panel() ───────────────
def test_validate_all_environments_closes_panel_after_each_environment(monkeypatch):
    driver = FakePlaywrightPage()
    page = EnvironmentPage(driver, FakeLogger())

    close_calls = []
    monkeypatch.setattr(page, "_open_panel", lambda variant="": True)
    monkeypatch.setattr(page, "_select_and_verify", lambda env, variant="": True)
    monkeypatch.setattr(page, "_close_panel",
                        lambda variant="": close_calls.append(variant) or True)

    page.validate_all_environments(variant="Sigma MT")

    assert close_calls == ["Sigma MT"] * len(EnvironmentPage._ENVIRONMENTS)


def test_validate_all_environments_warns_when_close_panel_fails(monkeypatch):
    driver = FakePlaywrightPage()
    page = EnvironmentPage(driver, FakeLogger())

    monkeypatch.setattr(page, "_open_panel", lambda variant="": True)
    monkeypatch.setattr(page, "_select_and_verify", lambda env, variant="": True)
    monkeypatch.setattr(page, "_close_panel", lambda variant="": False)

    page.validate_all_environments(variant="Sigma MT")

    assert any(
        "did not visibly close" in m for m in page._logger.messages("WARNING")
    )


# ── _panel_closed() / already-closed pre-check (High Priority #2 fix, 2026-08) ─
# Live-confirmed root cause: the site closes the panel itself, synchronously,
# as a side effect of the preceding card-selection click (observed within
# 8ms) -- well before _close_panel() ever runs. The panel button is a blind
# toggle with no open/closed state of its own, so unconditionally re-clicking
# it (the pre-fix behavior) REOPENS an already-closed panel instead of
# closing it, and the confirmation poll then correctly reports that genuine
# reopen as "still not closed" -- leaving the panel visible for the rest of
# the run. The fix checks first and skips the click entirely when the panel
# is already closed.
def _card_css(env):
    return EnvironmentPage._CARD_CSS.format(env=env)


def _click_calls(driver):
    return [s for s, _ in driver.script_calls if "el.click()" in s]


def test_close_panel_skips_the_click_when_already_closed(monkeypatch):
    """THE fix: when the panel is already closed, _close_panel() must
    return True WITHOUT ever clicking the panel button again."""
    monkeypatch.setattr(environment_page.time, "sleep", lambda s: None)
    driver = FakePlaywrightPage(elements={
        EnvironmentPage._PANEL_BTN_CSS: [FakePlaywrightElement(displayed=True)],
        _card_css("day"): [FakePlaywrightElement(displayed=False)],
        _card_css("night"): [FakePlaywrightElement(displayed=False)],
        _card_css("studio"): [FakePlaywrightElement(displayed=False)],
    })
    page = EnvironmentPage(driver, FakeLogger())

    assert page._close_panel(variant="Sigma MT") is True
    assert _click_calls(driver) == []


def test_close_panel_reopening_bug_is_prevented(monkeypatch):
    """Direct regression reproduction of the live-confirmed mechanism: the
    panel button is wired here as a blind toggle -- clicking it while
    closed would OPEN it, exactly as observed live. The pre-fix code
    (unconditional click) would reopen the panel and then correctly
    report it as still-open (a false FAIL on a working close). The fix
    must never click at all when already closed, so the panel simply
    stays closed and the toggle handler is never even invoked."""
    monkeypatch.setattr(environment_page.time, "sleep", lambda s: None)
    day_card = FakePlaywrightElement(displayed=False)   # already closed
    state = {"open": False}
    driver = FakePlaywrightPage(elements={
        EnvironmentPage._PANEL_BTN_CSS: [FakePlaywrightElement(displayed=True)],
        _card_css("day"): [day_card],
        _card_css("night"): [FakePlaywrightElement(displayed=False)],
        _card_css("studio"): [FakePlaywrightElement(displayed=False)],
    })

    def _blind_toggle(script, arg=None):
        state["open"] = not state["open"]
        day_card._displayed = state["open"]
        return None
    driver.script_router = _blind_toggle

    page = EnvironmentPage(driver, FakeLogger())

    assert page._close_panel(variant="Sigma MT") is True
    assert state["open"] is False          # toggle handler never fired
    assert _click_calls(driver) == []


def test_close_panel_still_clicks_and_closes_when_genuinely_open(monkeypatch):
    """Preserves the existing behavior for the normal path: when the
    panel really is open, _close_panel() must still click it and confirm
    the close exactly as before this fix."""
    monkeypatch.setattr(environment_page.time, "sleep", lambda s: None)
    day_card = FakePlaywrightElement(displayed=True)
    driver = FakePlaywrightPage(elements={
        EnvironmentPage._PANEL_BTN_CSS: [FakePlaywrightElement(displayed=True)],
        _card_css("day"): [day_card],
        _card_css("night"): [FakePlaywrightElement(displayed=False)],
        _card_css("studio"): [FakePlaywrightElement(displayed=False)],
    })

    def _click_hides(script, arg=None):
        day_card._displayed = False
        return None
    driver.script_router = _click_hides

    page = EnvironmentPage(driver, FakeLogger())

    assert page._close_panel(variant="Sigma MT") is True
    assert len(_click_calls(driver)) == 1


def test_close_panel_pre_check_considers_every_environment_not_just_first(monkeypatch):
    """Fix #3 hardening: the pre-click closed-check must not rely solely
    on the first environment's card. Here 'day' (index 0) is already
    hidden but 'night' is still visible -- the narrow, pre-fix check
    (day-only) would have wrongly concluded "closed" and skipped the
    click; the broadened check must correctly detect the panel is still
    open and proceed to close it."""
    monkeypatch.setattr(environment_page.time, "sleep", lambda s: None)
    night_card = FakePlaywrightElement(displayed=True)
    driver = FakePlaywrightPage(elements={
        EnvironmentPage._PANEL_BTN_CSS: [FakePlaywrightElement(displayed=True)],
        _card_css("day"): [FakePlaywrightElement(displayed=False)],
        _card_css("night"): [night_card],
        _card_css("studio"): [FakePlaywrightElement(displayed=False)],
    })

    def _click_hides_night(script, arg=None):
        night_card._displayed = False
        return None
    driver.script_router = _click_hides_night

    page = EnvironmentPage(driver, FakeLogger())

    assert page._close_panel(variant="Sigma MT") is True
    assert len(_click_calls(driver)) == 1   # DID click -- night was still open


def test_panel_closed_true_when_every_environment_hidden():
    driver = FakePlaywrightPage(elements={
        _card_css("day"): [FakePlaywrightElement(displayed=False)],
        _card_css("night"): [FakePlaywrightElement(displayed=False)],
        _card_css("studio"): [FakePlaywrightElement(displayed=False)],
    })
    page = EnvironmentPage(driver, FakeLogger())

    assert page._panel_closed() is True


def test_panel_closed_false_when_nothing_found_in_dom():
    """Safety property: absence of any card in the DOM must never be
    misread as "panel closed" -- that would silently skip the close
    attempt on a genuinely broken/unloaded page. See
    test_close_panel_returns_false_when_button_never_clickable for the
    end-to-end consequence this guards."""
    driver = FakePlaywrightPage(elements={})
    page = EnvironmentPage(driver, FakeLogger())

    assert page._panel_closed() is False
