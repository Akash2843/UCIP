"""Unit tests — ColorPage's Playwright evaluate() JS payloads.

Regression coverage for the Selenium-dialect evaluate() payload defect (bare
top-level `return` statements and/or Selenium's `arguments[N]` left over from
the execute_script -> evaluate() migration) in collapse_panel,
get_active_color_from_dom, and _wait_for_selected_color -- the same defect
class already fixed in plugins/validators/colors.py (commit 77f1b40) and
pages/environment_page.py (commit cc19b73).

Unlike those two files, ColorPage previously had ZERO real test coverage for
these three call sites: every existing ColorPage-adjacent test
(test_colors_state_guard.py, test_colors_fove_integration.py,
test_plugin_prechecks.py) either substitutes a hand-written duck-typed fake
that reimplements these methods trivially, or only references class-level
selector constants without instantiating ColorPage at all -- both bypass this
code entirely. These tests close that gap using the same
FakePlaywrightPage/FakePlaywrightElement pattern test_environment_page.py
established.
"""
import pages.color_page as color_page
from pages.color_page import ColorPage

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage, FakeLogger


def _page(script_router=None, elements=None):
    driver = FakePlaywrightPage(script_router=script_router, elements=elements)
    return ColorPage(driver, FakeLogger()), driver


def test_collapse_panel_evaluates_zero_arg_script_with_no_argument_value(monkeypatch):
    monkeypatch.setattr(color_page.time, "sleep", lambda s: None)
    page, driver = _page(script_router=lambda script, arg=None: True)

    page.collapse_panel()

    assert len(driver.script_calls) == 1
    script, arg = driver.script_calls[0]
    # collapse_panel passes no extra args -> BasePage.js() calls evaluate(script)
    # with NO argument value at all -- confirms the zero-arg call shape (as
    # opposed to a stray None argument) survives the fix.
    assert arg is None
    assert "arguments[" not in script
    assert "down-arrow-btn" in script


def test_collapse_panel_returns_true_when_color_controls_become_invisible(monkeypatch):
    """Regression coverage for the confirmed defect (2026-08-01):
    collapse_panel() previously fired the click and slept a fixed 1s
    without ever checking whether the panel actually collapsed — the
    root cause of the shared overlay_guard "New panel opened by a probe
    click could not be closed" warning for this module."""
    monkeypatch.setattr(color_page.time, "sleep", lambda s: None)
    radio = FakePlaywrightElement(displayed=True)
    driver = FakePlaywrightPage(elements={ColorPage._COLOR_RADIO: [radio]})
    page = ColorPage(driver, FakeLogger())

    def _click_hides(script, arg=None):
        if "down-arrow-btn" in script:
            radio._displayed = False   # simulates the site's own collapse
        return True

    driver.script_router = _click_hides

    assert page.collapse_panel() is True


def test_collapse_panel_warns_and_returns_false_when_controls_stay_visible(monkeypatch):
    """A site whose collapse leaves the controls attached but visually
    clipped (e.g. max-height:0/overflow:hidden) must be reported, not
    silently assumed closed."""
    monkeypatch.setattr(color_page.time, "sleep", lambda s: None)
    monkeypatch.setattr(ColorPage, "_COLLAPSE_CONFIRM_TIMEOUT", 0.05)
    radio = FakePlaywrightElement(displayed=True)
    driver = FakePlaywrightPage(
        elements={ColorPage._COLOR_RADIO: [radio]},
        script_router=lambda script, arg=None: True,
    )
    page = ColorPage(driver, FakeLogger())

    result = page.collapse_panel()

    assert result is False
    assert any(
        "did not visibly collapse" in m for m in page._logger.messages("WARNING")
    )


def test_get_active_color_from_dom_returns_router_value():
    page, driver = _page(script_router=lambda script, arg=None: "grandeur-grey")

    result = page.get_active_color_from_dom()

    assert result == "grandeur-grey"
    assert len(driver.script_calls) == 1
    script, arg = driver.script_calls[0]
    # Playwright's evaluate(script, arg) takes ONE arg -- Selenium's
    # execute_script(script, *args) took a tuple. self.js(script, a, b) packs
    # the two positional args into a single [a, b] list.
    assert arg == [ColorPage._COLOR_INPUT, ColorPage._NAME_ATTRS]
    assert "arguments[" not in script


def test_get_active_color_from_dom_empty_when_router_returns_none():
    page, driver = _page(script_router=lambda script, arg=None: None)

    result = page.get_active_color_from_dom()

    assert result == ""


def test_wait_for_selected_color_matches_via_display_text():
    page, driver = _page(
        elements={ColorPage._SELECTED_NAME: [FakePlaywrightElement(text="Grandeur Grey")]},
    )

    assert page._wait_for_selected_color("grandeur-grey", timeout=1) is True
    # Matched on the first (visible-text) branch -- the JS DOM-attribute
    # fallback branch should never have been reached.
    assert driver.script_calls == []


def test_wait_for_selected_color_matches_via_dom_attribute_fallback():
    page, driver = _page(
        elements={},  # no .selected-color-name element present
        script_router=lambda script, arg=None: "grandeur-grey",
    )

    assert page._wait_for_selected_color("Grandeur Grey", timeout=1) is True
    assert len(driver.script_calls) >= 1
    script, arg = driver.script_calls[0]
    assert arg == [ColorPage._COLOR_INPUT, ColorPage._NAME_ATTRS]
    assert "arguments[" not in script


def test_wait_for_selected_color_times_out_when_neither_matches():
    page, driver = _page(
        elements={},
        script_router=lambda script, arg=None: "",
    )

    assert page._wait_for_selected_color("grandeur-grey", timeout=0.05) is False
