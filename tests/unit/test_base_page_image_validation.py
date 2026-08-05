"""Unit tests -- pages/base_page.py::BasePage.validate_image_element()
(Medium: duplicate image-validation logic, 2026-08).

Promoted from two byte-for-byte-identical implementations that used to
live independently in pages/accessories_page.py::_validate_thumbnail()
and pages/compare_page.py::_validate_img(). These tests exercise the
shared method directly, decoupled from either page subclass -- the
existing black-box coverage in test_accessories_page.py/test_compare_page.py
already proves both callers still produce the same results end to end;
these prove the new shared home works standalone.
"""
from __future__ import annotations

from playwright.sync_api import Error as PlaywrightError

from pages.base_page import BasePage

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage, FakeLogger


def _page(script_router=None):
    driver = FakePlaywrightPage(script_router=script_router)
    return BasePage(driver, FakeLogger()), driver


def test_validate_image_element_passes_when_already_loaded(monkeypatch):
    monkeypatch.setattr("pages.base_page.time.sleep", lambda s: None)
    img = FakePlaywrightElement(displayed=True)
    page, driver = _page(
        script_router=lambda script, arg=None: (
            {"complete": True, "naturalWidth": 400, "naturalHeight": 300}
            if "naturalWidth" in script else None
        ),
    )

    assert page.validate_image_element(img) == (True, "")


def test_validate_image_element_not_visible(monkeypatch):
    monkeypatch.setattr("pages.base_page.time.sleep", lambda s: None)
    img = FakePlaywrightElement(displayed=False)
    page, driver = _page()

    assert page.validate_image_element(img) == (False, "Image Not Visible")


def test_validate_image_element_broken_zero_dimensions(monkeypatch):
    monkeypatch.setattr("pages.base_page.time.sleep", lambda s: None)
    img = FakePlaywrightElement(displayed=True)
    page, driver = _page(
        script_router=lambda script, arg=None: (
            {"complete": True, "naturalWidth": 0, "naturalHeight": 0}
            if "naturalWidth" in script else ""
        ),
    )

    assert page.validate_image_element(img) == (False, "Broken Image")


def test_validate_image_element_placeholder_pixel(monkeypatch):
    monkeypatch.setattr("pages.base_page.time.sleep", lambda s: None)
    img = FakePlaywrightElement(displayed=True)
    page, driver = _page(
        script_router=lambda script, arg=None: (
            {"complete": True, "naturalWidth": 1, "naturalHeight": 1}
            if "naturalWidth" in script else ""
        ),
    )

    assert page.validate_image_element(img) == (False, "Placeholder Image")


def test_validate_image_element_lazy_load_fallback_recovers_via_data_src(monkeypatch):
    """Exercises the full lazy-load recovery path: the initial not-yet-
    loaded probe, the data-src/data-lazy-src getAttribute read, the
    src-assignment (packed [ElementHandle, str] argument), and the retry
    probe that finally reports success."""
    monkeypatch.setattr("pages.base_page.time.sleep", lambda s: None)
    img = FakePlaywrightElement(displayed=True)
    calls = []

    def router(script, arg=None):
        calls.append((script, arg))
        if "getAttribute" in script:
            return "https://example.com/lazy.png"
        if "el.src = newSrc" in script:
            return None
        if "naturalWidth" in script:
            already_probed = sum(1 for s, _ in calls if "naturalWidth" in s)
            if already_probed <= 1:
                return {"complete": False, "naturalWidth": 0, "naturalHeight": 0}
            return {"complete": True, "naturalWidth": 200, "naturalHeight": 150}
        return None

    page, driver = _page(script_router=router)

    assert page.validate_image_element(img) == (True, "")
    scripts_seen = [s for s, _ in driver.script_calls]
    assert any("naturalWidth" in s for s in scripts_seen)
    assert any("getAttribute" in s for s in scripts_seen)
    assert any("el.src = newSrc" in s for s in scripts_seen)
    src_assign_call = next(a for s, a in driver.script_calls if "el.src = newSrc" in s)
    assert src_assign_call == [img, "https://example.com/lazy.png"]


def test_validate_image_element_still_not_loaded_after_lazy_fallback(monkeypatch):
    monkeypatch.setattr("pages.base_page.time.sleep", lambda s: None)
    img = FakePlaywrightElement(displayed=True)

    def router(script, arg=None):
        if "getAttribute" in script:
            return ""  # no data-src / data-lazy-src at all
        if "naturalWidth" in script:
            return {"complete": False, "naturalWidth": 0, "naturalHeight": 0}
        return None

    page, driver = _page(script_router=router)

    assert page.validate_image_element(img) == (False, "Image Not Loaded")


def test_validate_image_element_missing_image_on_playwright_error(monkeypatch):
    monkeypatch.setattr("pages.base_page.time.sleep", lambda s: None)

    class _RaisingImg:
        def is_visible(self):
            raise PlaywrightError("element detached")

    page, driver = _page()

    assert page.validate_image_element(_RaisingImg()) == (False, "Missing Image")
