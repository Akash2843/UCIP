"""Unit tests — pages/variant_page.py's close_panel().

Regression coverage for the confirmed defect (2026-08-01): VariantPage had
no close path at all after open_panel()/open_change_variant_dialog() — the
root cause of the shared discovery/overlay_guard.py "New panel opened by a
probe click could not be closed" warning for the variants module. close_panel()
reuses the expand button's own documented toggle behavior as its one real
close attempt instead of assuming success from a single click.

Best-effort update (Variant Panel Not Closing investigation, 2026-08):
live investigation proved a specific site sub-state exists where the panel
cannot be dismissed by any interaction (real clicks, Escape, click-outside,
re-collapsing the accordion header all confirmed ineffective), and that
this leftover state never interferes with any subsequent module. close_panel()
therefore always returns True — the failing-to-close case is now reported
at INFO level and accepted, not retried or treated as a failure. See
test_variant_page_close_panel_best_effort.py for that behavior's own
dedicated coverage.
"""
from pages.variant_page import VariantPage

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage, FakeLogger


class _FakeCardElement:
    """Minimal Playwright ElementHandle stand-in supporting el.evaluate()
    (select_variant()'s live rendered-text read) — mirrors tests/integration/
    test_generic_variant_page.py's own _FakeCardElement, this file's own
    equivalent need."""

    def __init__(self, text=""):
        self._text = text

    def evaluate(self, script):
        if "innerText" in script:
            return self._text
        return None


def test_close_panel_is_a_noop_when_nothing_is_open():
    driver = FakePlaywrightPage(elements={})
    page = VariantPage(driver, FakeLogger())

    assert page.close_panel() is True
    assert driver.script_calls == []   # no click ever attempted


def test_close_panel_clicks_expand_button_and_confirms_close():
    xpath_key = f"xpath={VariantPage._CHANGE_BTN_XPATH}"
    driver = FakePlaywrightPage(elements={
        xpath_key: [FakePlaywrightElement()],
        VariantPage._VARIANT_CARD: [FakePlaywrightElement(text="LXI")],
        VariantPage._EXPAND_BTN: [FakePlaywrightElement()],
    })
    page = VariantPage(driver, FakeLogger())

    # Simulate the click actually closing the dialog: once the expand
    # button's JS click fires, the "open" indicators disappear. Mutates
    # driver.elements directly — FakePlaywrightPage.__init__ copies the
    # dict it's given, so mutating the dict passed to the constructor
    # would not be visible to the driver's own later lookups.
    def _click_closes(script, arg=None):
        if "el.click()" in script:
            driver.elements[xpath_key] = []
            driver.elements[VariantPage._VARIANT_CARD] = []
        return None

    driver.script_router = _click_closes

    assert page.close_panel(variant="LXI") is True
    assert not page.find_all(VariantPage._VARIANT_CARD)


def test_close_panel_is_best_effort_and_returns_true_when_still_open(monkeypatch):
    """Best-effort (Variant Panel Not Closing investigation, 2026-08):
    a panel that never actually closes must still return True — not a
    failure — logged at INFO (not WARNING), with no claim that later
    steps are affected (investigation proved they aren't)."""
    monkeypatch.setattr(VariantPage, "_CLOSE_CONFIRM_TIMEOUT", 0.05)
    xpath_key = f"xpath={VariantPage._CHANGE_BTN_XPATH}"
    driver = FakePlaywrightPage(elements={
        xpath_key: [FakePlaywrightElement()],
        VariantPage._VARIANT_CARD: [FakePlaywrightElement(text="LXI")],
        VariantPage._EXPAND_BTN: [FakePlaywrightElement()],
    })
    page = VariantPage(driver, FakeLogger())

    # The click fires but nothing actually closes (e.g. the confirmed
    # non-dismissible site state) — for_custom times out, but that no
    # longer makes this a failure.
    result = page.close_panel(variant="LXI")

    assert result is True
    assert page._logger.messages("WARNING") == []
    assert any(
        "remained open" in m for m in page._logger.messages("INFO")
    )


def test_select_and_confirm_returns_selection_verdict_even_when_close_fails(monkeypatch):
    """close_panel()'s own outcome must never affect the returned PASS/FAIL
    of a selection that already succeeded — verification/scoring is out of
    scope for this fix."""
    monkeypatch.setattr("pages.variant_page.time.sleep", lambda s: None)
    monkeypatch.setattr(VariantPage, "_CLOSE_CONFIRM_TIMEOUT", 0.05)

    xpath_key = f"xpath={VariantPage._CHANGE_BTN_XPATH}"
    driver = FakePlaywrightPage(elements={
        VariantPage._VARIANT_CARD: [_FakeCardElement(text="LXI")],
        xpath_key: [],   # no Confirm Variant button -> "already active"
        VariantPage._EXPAND_BTN: [],   # close_panel can't find a button -> stays open
    })
    page = VariantPage(driver, FakeLogger())

    result = page.select_and_confirm("LXI")

    assert result is True   # selection + "already active" confirm both succeeded
    assert any(
        "remained open" in m for m in page._logger.messages("INFO")
    )
