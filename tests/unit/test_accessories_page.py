"""Unit tests — AccessoriesPage's Playwright evaluate() JS payloads.

Regression coverage for the Selenium-dialect evaluate() payload defect (bare
top-level `return` and/or Selenium's `arguments[N]`) across the self.js()
call sites in pages/accessories_page.py -- the 4th fix in the remediation
phase tracked by commit 77f1b40 (plugins/validators/colors.py), cc19b73
(pages/environment_page.py), and 8e56a72 (pages/color_page.py).

The 4 ONE3D-runtime-API call sites (getAddedAccList/getAccData/
setAccessorieCamera/exitAccessoriesView) already had fake-driven coverage
elsewhere (test_accessories_camera_alignment.py and friends) whose routers
key on stable method-name substrings, unaffected by this fix. The 6 call
sites inside _validate_thumbnail, open_panel, and close_panel had ZERO
coverage — every validate_all()-driving test monkeypatches open_panel/
close_panel away with lambdas, and no test anywhere called
_validate_thumbnail directly. These tests close that gap.
"""
import inspect

from pages.accessories_page import AccessoriesPage

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage, FakeLogger


class _FakeItem:
    """Minimal accessory-item stand-in exposing only what
    _validate_thumbnail needs: item.query_selector_all("img")."""

    def __init__(self, imgs):
        self._imgs = imgs

    def query_selector_all(self, sel):
        return list(self._imgs) if sel == "img" else []


def _page(script_router=None, elements=None):
    driver = FakePlaywrightPage(script_router=script_router, elements=elements)
    return AccessoriesPage(driver, FakeLogger()), driver


# ── open_panel / close_panel ────────────────────────────────────────────────
def test_open_panel_clicks_and_returns_true_when_button_found(monkeypatch):
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    page, driver = _page(script_router=lambda script, arg=None: True)

    assert page.open_panel() is True
    assert len(driver.script_calls) == 1
    script, arg = driver.script_calls[0]
    assert arg == AccessoriesPage._EXPAND_BTN
    assert "arguments[" not in script


def test_open_panel_returns_false_when_button_not_found(monkeypatch):
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    page, driver = _page(script_router=lambda script, arg=None: False)

    assert page.open_panel() is False


def test_close_panel_passes_selector_with_no_stale_arguments_reference(monkeypatch):
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    page, driver = _page(script_router=lambda script, arg=None: None)

    page.close_panel()

    assert len(driver.script_calls) == 1
    script, arg = driver.script_calls[0]
    assert arg == AccessoriesPage._EXPAND_BTN
    assert "arguments[" not in script


# ── _validate_thumbnail ──────────────────────────────────────────────────────
def test_validate_thumbnail_passes_when_image_already_loaded(monkeypatch):
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    img = FakePlaywrightElement(displayed=True)
    item = _FakeItem([img])
    page, driver = _page(
        script_router=lambda script, arg=None: (
            {"complete": True, "naturalWidth": 400, "naturalHeight": 300}
            if "naturalWidth" in script else None
        ),
    )

    result = page._validate_thumbnail(item, "Mud Flap", "GT+")

    assert result == (True, "")


def test_validate_thumbnail_missing_image(monkeypatch):
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    item = _FakeItem([])
    page, driver = _page()

    result = page._validate_thumbnail(item, "Mud Flap", "GT+")

    assert result == (False, "Missing Image")
    assert driver.script_calls == []


def test_validate_thumbnail_not_visible(monkeypatch):
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    img = FakePlaywrightElement(displayed=False)
    item = _FakeItem([img])
    page, driver = _page()

    result = page._validate_thumbnail(item, "Mud Flap", "GT+")

    assert result == (False, "Image Not Visible")


def test_validate_thumbnail_broken_image_zero_dimensions(monkeypatch):
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    img = FakePlaywrightElement(displayed=True)
    item = _FakeItem([img])
    page, driver = _page(
        script_router=lambda script, arg=None: (
            {"complete": True, "naturalWidth": 0, "naturalHeight": 0}
            if "naturalWidth" in script else ""
        ),
    )

    result = page._validate_thumbnail(item, "Mud Flap", "GT+")

    assert result == (False, "Broken Image")


def test_validate_thumbnail_placeholder_pixel(monkeypatch):
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    img = FakePlaywrightElement(displayed=True)
    item = _FakeItem([img])
    page, driver = _page(
        script_router=lambda script, arg=None: (
            {"complete": True, "naturalWidth": 1, "naturalHeight": 1}
            if "naturalWidth" in script else ""
        ),
    )

    result = page._validate_thumbnail(item, "Mud Flap", "GT+")

    assert result == (False, "Placeholder Image")


def test_validate_thumbnail_lazy_load_fallback_recovers_via_data_src(monkeypatch):
    """Exercises ALL FOUR self.js() call sites inside _validate_thumbnail in
    one flow: the initial not-yet-loaded probe, the data-src/data-lazy-src
    getAttribute read, the src-assignment (the packed [ElementHandle, str]
    argument case), and the retry probe that finally reports success."""
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    img = FakePlaywrightElement(displayed=True)
    item = _FakeItem([img])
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

    result = page._validate_thumbnail(item, "Mud Flap", "GT+")

    assert result == (True, "")
    scripts_seen = [s for s, _ in driver.script_calls]
    assert any("naturalWidth" in s for s in scripts_seen)
    assert any("getAttribute" in s for s in scripts_seen)
    assert any("el.src = newSrc" in s for s in scripts_seen)
    assert not any("arguments[" in s for s in scripts_seen)
    # The src-assignment call is the one packed-argument case (ElementHandle +
    # plain string in a single list) -- confirms BasePage.js() packed both
    # into the single list the rewritten arrow function destructures.
    src_assign_call = next(a for s, a in driver.script_calls if "el.src = newSrc" in s)
    assert src_assign_call == [img, "https://example.com/lazy.png"]


def test_validate_thumbnail_delegates_to_shared_base_page_method():
    """Medium (2026-08): _validate_thumbnail() must delegate the actual
    load/broken/placeholder validation to BasePage.validate_image_element()
    rather than re-inlining its own copy of that logic."""
    src = inspect.getsource(AccessoriesPage._validate_thumbnail)
    assert "self.validate_image_element(" in src
    assert "naturalWidth" not in src


def test_validate_thumbnail_still_not_loaded_after_lazy_fallback(monkeypatch):
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    img = FakePlaywrightElement(displayed=True)
    item = _FakeItem([img])

    def router(script, arg=None):
        if "getAttribute" in script:
            return ""  # no data-src / data-lazy-src at all
        if "naturalWidth" in script:
            return {"complete": False, "naturalWidth": 0, "naturalHeight": 0}
        return None

    page, driver = _page(script_router=router)

    result = page._validate_thumbnail(item, "Mud Flap", "GT+")

    assert result == (False, "Image Not Loaded")
