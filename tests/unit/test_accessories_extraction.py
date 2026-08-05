"""Unit tests — pages/accessories_page.py's ADD/REMOVE choreography
extraction (High Priority #4, 2026-08).

validate_all() was ~370 lines with the ADD and REMOVE choreography
inlined directly in its per-item loop at 5-6 levels of nesting. Extracted
to three same-class methods (_new_accessory_result, _validate_accessory_add,
_validate_accessory_remove) via pure code motion — same self, same helper
call order, no behavior change. The full existing black-box suite
(test_accessories_page.py and friends, ~100 tests driving validate_all()
end-to-end) already proves output equivalence with zero changes needed;
these tests additionally prove (1) validate_all() genuinely delegates
rather than re-inlining the logic, and (2) the extracted methods are
truly standalone-callable — the actual point of the extraction — not
just moved-but-still-secretly-coupled to validate_all()'s loop state.
"""
from __future__ import annotations

import inspect

from pages.accessories_page import AccessoriesPage

from tests.conftest import FakePlaywrightPage, FakeLogger


# ── validate_all() genuinely delegates (source guard, mirrors the
# execution_engine.py High Priority #3 extraction's proof pattern) ──────────
def test_validate_all_delegates_to_the_three_extracted_methods():
    src = inspect.getsource(AccessoriesPage.validate_all)
    assert "self._new_accessory_result(price)" in src
    assert "self._validate_accessory_add(item, name, variant, results, known_meshes)" in src
    assert "self._validate_accessory_remove(item, name, variant, results, known_meshes)" in src
    # The choreography itself must not be re-inlined back into validate_all().
    assert "getAddedAccList" not in src
    assert "conflict_finding" not in src
    assert "accessory_conflict_crosscheck" not in src


def test_new_accessory_result_is_not_reinlined_as_a_dict_literal():
    src = inspect.getsource(AccessoriesPage.validate_all)
    assert '"scene_confirmed_add": None' not in src


# ── _new_accessory_result ────────────────────────────────────────────────────
def test_new_accessory_result_has_every_documented_key_with_its_default():
    d = AccessoriesPage._new_accessory_result("Rs. 500")
    assert d == {
        "price": "Rs. 500",
        "add": False,
        "remove": False,
        "thumbnail": False,
        "thumbnail_reason": "",
        "scene_confirmed_add": None,
        "scene_confirmed_remove": None,
        "conflict_finding": None,
        "conflict_finding_remove": None,
        "appearance_findings": None,
        "scene_meshes": None,
        "console_evidence": None,
        "dom_added_before_add": None,
        "dom_added_after_add": None,
        "dom_added_before_remove": None,
        "dom_added_after_remove": None,
        "accessory_part_id": None,
        "presentation_applied": None,
        "camera_screenshot": None,
    }


def test_new_accessory_result_is_a_fresh_dict_each_call():
    a = AccessoriesPage._new_accessory_result("x")
    b = AccessoriesPage._new_accessory_result("x")
    assert a == b
    assert a is not b


# ── _validate_accessory_add / _validate_accessory_remove: genuinely
# standalone-callable, no validate_all()/pagination loop required ───────────
class _AddButton:
    def __init__(self, item):
        self._item = item

    def click(self):
        self._item.on_add()


class _MinusButton:
    def __init__(self, item):
        self._item = item

    def click(self):
        self._item.on_remove()


class _Item:
    def __init__(self, name, world, meshes):
        self.name = name
        self.world = world
        self.meshes = list(meshes)
        self.added = False

    def on_add(self):
        self.added = True
        self.world.scene.extend(self.meshes)

    def on_remove(self):
        self.added = False
        for m in self.meshes:
            if m in self.world.scene:
                self.world.scene.remove(m)

    def query_selector(self, sel):
        if sel == ".add-btn":
            return _AddButton(self)
        return None

    def query_selector_all(self, sel):
        if sel == ".minus-btn" and self.added:
            return [_MinusButton(self)]
        if sel == ".item":
            return []
        return []

    def is_visible(self):
        return True

    def is_enabled(self):
        return True


class _World:
    def __init__(self):
        self.scene = []

    def router(self, script, arg=None):
        if "getAddedAccList" in script:
            return list(self.scene)
        if "el.click()" in script and arg is not None:
            arg.click()
            return None
        return None


def _page(world, monkeypatch, items=None):
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    driver = FakePlaywrightPage(script_router=world.router,
                                elements={".item": items or [], ".load-more": []})
    page = AccessoriesPage(driver, FakeLogger())
    page._ITEM = ".item"
    page._HEADING = ".heading"
    page._PRICE = ".price"
    page._ADD_BTN = ".add-btn"
    page._COUNT_MINUS = ".minus-btn"
    page._LOAD_MORE = ".load-more"
    return page


def test_validate_accessory_add_callable_directly_without_validate_all(monkeypatch):
    """The actual point of the extraction: drive ADD-side behavior with no
    pagination loop, no panel open/close, no other accessory involved."""
    world = _World()
    item = _Item("Roof Rails", world, ["ACC_ROOF_RAILS"])
    page = _page(world, monkeypatch)
    results = {"Roof Rails": AccessoriesPage._new_accessory_result("Rs. 500")}
    known_meshes: set = set()

    page._validate_accessory_add(item, "Roof Rails", "Alpha+", results, known_meshes)

    r = results["Roof Rails"]
    assert r["add"] is True
    assert r["scene_confirmed_add"] is True
    assert r["scene_meshes"] == ["ACC_ROOF_RAILS"]
    # known_meshes was mutated BY REFERENCE, not replaced -- REMOVE-side
    # appearance checks for other, later items depend on this exact object
    # still being the one they were handed.
    assert known_meshes == {"ACC_ROOF_RAILS"}


def test_validate_accessory_remove_callable_directly_without_validate_all(monkeypatch):
    world = _World()
    item = _Item("Roof Rails", world, ["ACC_ROOF_RAILS"])
    item.added = True
    world.scene = ["ACC_ROOF_RAILS"]
    page = _page(world, monkeypatch)
    results = {"Roof Rails": AccessoriesPage._new_accessory_result("Rs. 500")}
    results["Roof Rails"]["scene_meshes"] = ["ACC_ROOF_RAILS"]   # as ADD would have set it
    known_meshes = {"ACC_ROOF_RAILS"}

    page._validate_accessory_remove(item, "Roof Rails", "Alpha+", results, known_meshes)

    r = results["Roof Rails"]
    assert r["scene_confirmed_remove"] is True
    assert r["conflict_finding_remove"] is None


def test_add_then_remove_called_directly_in_sequence_share_known_meshes_by_reference(monkeypatch):
    """Reproduces the real validate_all() wiring at the unit level: the
    SAME known_meshes object is threaded through both calls, exactly as
    validate_all() threads it across its whole per-item loop (proven at
    the integration level by test_accessories_remove_crosscheck.py's
    cross-item GHOST_APPEARANCE case)."""
    world = _World()
    item = _Item("Roof Rails", world, ["ACC_ROOF_RAILS"])
    page = _page(world, monkeypatch)
    results = {"Roof Rails": AccessoriesPage._new_accessory_result("Rs. 500")}
    known_meshes: set = set()

    page._validate_accessory_add(item, "Roof Rails", "Alpha+", results, known_meshes)
    assert "ACC_ROOF_RAILS" in known_meshes

    page._validate_accessory_remove(item, "Roof Rails", "Alpha+", results, known_meshes)
    assert results["Roof Rails"]["scene_confirmed_remove"] is True
    # known_meshes still holds the ADD-side mapping -- REMOVE never clears it
    # (a later, different item's appearance check may still need it).
    assert "ACC_ROOF_RAILS" in known_meshes


def test_validate_accessory_add_missing_button_only_logs_and_leaves_defaults(monkeypatch):
    world = _World()

    class _NoAddButtonItem:
        def query_selector(self, sel):
            return None

        def query_selector_all(self, sel):
            return []

    page = _page(world, monkeypatch)
    results = {"Ghost Item": AccessoriesPage._new_accessory_result("")}
    known_meshes: set = set()

    page._validate_accessory_add(_NoAddButtonItem(), "Ghost Item", "Alpha+", results, known_meshes)

    r = results["Ghost Item"]
    assert r["add"] is False
    assert r["scene_confirmed_add"] is None
    assert known_meshes == set()


def test_validate_accessory_remove_swallows_playwright_error_and_logs(monkeypatch):
    from playwright.sync_api import Error as PlaywrightError

    class _RaisingItem:
        def query_selector_all(self, sel):
            raise PlaywrightError("boom")

    world = _World()
    page = _page(world, monkeypatch)
    logger = page._logger
    results = {"Flaky": AccessoriesPage._new_accessory_result("")}

    # Must not raise -- the method is self-contained, exactly as before extraction.
    page._validate_accessory_remove(_RaisingItem(), "Flaky", "Alpha+", results, set())

    assert any("Cannot remove" in m for m in logger.messages("WARNING"))
