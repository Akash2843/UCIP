"""Unit tests — ComparePage's Playwright evaluate()/evaluate_handle() JS payloads.

Regression coverage for the Selenium-dialect evaluate() payload defect (bare
top-level `return` and/or Selenium's `arguments[N]`) across
pages/compare_page.py -- the 5th and final fix in the remediation phase
tracked by commit 77f1b40 (plugins/validators/colors.py), cc19b73
(pages/environment_page.py), 8e56a72 (pages/color_page.py), and 4465acd
(pages/accessories_page.py).

This file additionally had THREE payloads (open_compare_page's direct-hit
button search, _FEATURE_ITEMS_JS, _FEATURE_NEXT_BTN_JS) that try to return a
DOM element (or array of elements) from JS for reuse in Python -- a pattern
Selenium's execute_script() supports but Playwright's evaluate() does not
(a returned element degrades to an inert placeholder string). Dependency
verification found that naively wrapping these in an arrow function (the
fix used everywhere else) would have introduced a NEW false PASS in
open_compare_page() and a stealthier silent gap in _validate_feature_list().
These three were instead restructured to use self._driver.evaluate_handle()
+ .as_element(), which correctly returns a reusable ElementHandle. The two
tests marked "no false pass" below are the regression lock for exactly that
risk -- FakePlaywrightPage's evaluate_handle()/FakeJSHandle stand-ins
(tests/conftest.py) were added to make this testable at all, since the
existing evaluate()-only fakes have no way to distinguish a real handle
from a placeholder.

pages/compare_page.py previously had ZERO test coverage of any kind.
"""
import inspect

from playwright.sync_api import Error as PlaywrightError, TimeoutError as PlaywrightTimeoutError

from pages.compare_page import ComparePage

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage, FakeLogger


def _page(script_router=None, elements=None):
    driver = FakePlaywrightPage(script_router=script_router, elements=elements)
    return ComparePage(driver, FakeLogger()), driver


# ── open_compare_page: the evaluate_handle() button-search regression ──────
def test_open_compare_page_direct_hit_clicks_real_button(monkeypatch):
    monkeypatch.setattr("pages.compare_page.time.sleep", lambda s: None)
    btn = FakePlaywrightElement(text="Compare")

    def router(script, arg=None):
        if "button-primary-blue" in script:
            return btn
        if "el.click()" in script:
            arg.click()
        return None

    page, driver = _page(script_router=router)

    result = page.open_compare_page()

    assert result is True
    assert btn.clicks == 1


def test_open_compare_page_direct_hit_absent_does_not_false_pass(monkeypatch):
    """THE regression lock: if this ever regresses to the naive
    wrap-in-arrow-function fix, evaluate_handle().as_element() would be
    replaced by evaluate() returning a truthy placeholder string, and this
    test would start failing because open_compare_page() would report a
    false PASS instead of correctly falling through to the (also empty)
    fallback strategies and reporting FAIL."""
    monkeypatch.setattr("pages.compare_page.time.sleep", lambda s: None)
    page, driver = _page(script_router=lambda script, arg=None: None)

    result = page.open_compare_page()

    assert result is False
    assert any("could not be opened" in m for m in page._logger.messages("FAIL"))


# ── _validate_feature_list: the evaluate_handle() array regression ─────────
def test_validate_feature_list_processes_real_items_via_evaluate_handle(monkeypatch):
    monkeypatch.setattr("pages.compare_page.time.sleep", lambda s: None)
    item1 = FakePlaywrightElement(text="Feature One")
    item2 = FakePlaywrightElement(text="Feature Two")

    def router(script, arg=None):
        if "isFeatureItem" in script:
            return [item1, item2]
        if "el.innerText" in script:
            return arg._text
        if "el.click()" in script:
            arg.click()
        return None

    page, driver = _page(script_router=router)
    page._check_after_feature_click = lambda variant, label: (True, "")

    results = {}
    page._validate_feature_list(results, "GT+")

    assert results["feature_1_feature_one"] is True
    assert results["feature_2_feature_two"] is True
    assert item1.clicks == 1
    assert item2.clicks == 1


def test_validate_feature_list_no_items_logs_warning_not_false_progress():
    """THE regression lock for the feature-list side: under the naive fix,
    a broken-but-truthy placeholder array would silently swallow this
    warning while still validating nothing. Confirms the warning survives
    and zero results are produced."""
    page, driver = _page(script_router=lambda script, arg=None: [])

    results = {}
    page._validate_feature_list(results, "GT+")

    assert results == {}
    assert any("No feature thumbnails found" in m for m in page._logger.messages("WARNING"))


# ── _validate_img: standard arrow-function fix + 2-arg packed lazy-load ────
def test_validate_img_passes_when_already_loaded(monkeypatch):
    monkeypatch.setattr("pages.compare_page.time.sleep", lambda s: None)
    img = FakePlaywrightElement(displayed=True)
    page, driver = _page(
        script_router=lambda script, arg=None: (
            {"complete": True, "naturalWidth": 300, "naturalHeight": 200}
            if "naturalWidth" in script else None
        ),
    )

    result = page._validate_img(img, "Sigma MT", "GT+")

    assert result == (True, "")


def test_validate_img_lazy_load_fallback_recovers_via_packed_data_src(monkeypatch):
    """Exercises the 2-arg packed [ElementHandle, str] src-assignment --
    the same packing shape already proven against real Playwright in
    accessories_page.py's remediation."""
    monkeypatch.setattr("pages.compare_page.time.sleep", lambda s: None)
    img = FakePlaywrightElement(displayed=True)
    calls = []

    def router(script, arg=None):
        calls.append((script, arg))
        if "getAttribute" in script:
            return "https://example.com/lazy.png"
        if "el.src = newSrc" in script:
            return None
        if "naturalWidth" in script:
            already = sum(1 for s, _ in calls if "naturalWidth" in s)
            if already <= 1:
                return {"complete": False, "naturalWidth": 0, "naturalHeight": 0}
            return {"complete": True, "naturalWidth": 150, "naturalHeight": 100}
        return None

    page, driver = _page(script_router=router)

    result = page._validate_img(img, "Sigma MT", "GT+")

    assert result == (True, "")
    src_assign_call = next(a for s, a in driver.script_calls if "el.src = newSrc" in s)
    assert src_assign_call == [img, "https://example.com/lazy.png"]


def test_validate_img_delegates_to_shared_base_page_method():
    """Medium (2026-08): _validate_img() must delegate the actual
    load/broken/placeholder validation to BasePage.validate_image_element()
    rather than re-inlining its own copy of that logic."""
    src = inspect.getsource(ComparePage._validate_img)
    assert "self.validate_image_element(" in src
    assert "naturalWidth" not in src


# ── _validate_video_el / _JS_STATE: standard arrow-function fix ────────────
def test_validate_video_el_passes_when_ready(monkeypatch):
    monkeypatch.setattr("pages.compare_page.time.sleep", lambda s: None)
    vid = FakePlaywrightElement(displayed=True)

    def router(script, arg=None):
        if "readyState" in script and "controls" in script:
            return {"readyState": 4, "error": None, "controls": True}
        if "currentTime" in script and "paused" in script:
            return {"currentTime": 1.2, "paused": False}
        return None

    page, driver = _page(script_router=router)

    result = page._validate_video_el(vid, 1, "GT+")

    assert result == (True, "")


class _RaisingElement(FakePlaywrightElement):
    """A video ElementHandle whose is_visible() raises on demand -- proves
    which except clause _validate_video_el() actually reaches."""

    def __init__(self, exc):
        super().__init__(displayed=True)
        self._exc = exc

    def is_visible(self):
        raise self._exc


def test_validate_video_el_checks_timeout_before_generic_playwright_error():
    """THE fix (Medium: compare_page unreachable except, 2026-08):
    PlaywrightTimeoutError is a subclass of PlaywrightError, so Python's
    first-match-wins except ordering requires it to be checked FIRST --
    the old ordering (PlaywrightError, then PlaywrightTimeoutError) made
    the timeout branch permanently unreachable."""
    src = inspect.getsource(ComparePage._validate_video_el)
    timeout_idx = src.index("except PlaywrightTimeoutError:")
    error_idx = src.index("except PlaywrightError:")
    assert timeout_idx < error_idx


def test_validate_video_el_timeout_is_now_reachable(monkeypatch):
    monkeypatch.setattr("pages.compare_page.time.sleep", lambda s: None)
    vid = _RaisingElement(PlaywrightTimeoutError("Timeout 30000ms exceeded"))
    page, driver = _page()

    result = page._validate_video_el(vid, 1, "GT+")

    assert result == (False, "Timeout")


def test_validate_video_el_other_playwright_error_still_reports_missing_video(monkeypatch):
    """Existing behavior for a non-timeout PlaywrightError is unchanged by
    the reorder."""
    monkeypatch.setattr("pages.compare_page.time.sleep", lambda s: None)
    vid = _RaisingElement(PlaywrightError("Element is not attached to the DOM"))
    page, driver = _page()

    result = page._validate_video_el(vid, 1, "GT+")

    assert result == (False, "Missing Video")


def test_check_after_feature_click_passes_when_video_ends(monkeypatch):
    monkeypatch.setattr("pages.compare_page.time.sleep", lambda s: None)
    states = iter([
        {"found": True, "displayed": True, "readyState": 4, "error": None, "src": True,
         "currentTime": 0.1, "duration": 4.0, "ended": False, "paused": False},
        {"found": True, "displayed": True, "readyState": 4, "error": None, "src": True,
         "currentTime": 4.0, "duration": 4.0, "ended": True, "paused": True},
    ])

    def router(script, arg=None):
        return next(states, {
            "found": True, "displayed": True, "readyState": 4, "error": None, "src": True,
            "currentTime": 4.0, "duration": 4.0, "ended": True, "paused": True,
        })

    page, driver = _page(script_router=router)

    result = page._check_after_feature_click("GT+", "Feature One", max_wait=5)

    assert result == (True, "")


# ── close_compare_page / _CLOSE_JS: standard 0-arg arrow-function fix ──────
def test_close_compare_page_reports_closed_when_overlay_gone(monkeypatch):
    monkeypatch.setattr("pages.compare_page.time.sleep", lambda s: None)
    page, driver = _page(script_router=lambda script, arg=None: "close-control", elements={})

    result = page.close_compare_page("GT+")

    assert result is True
    script, arg = driver.script_calls[0]
    assert arg is None
    assert "arguments[" not in script
