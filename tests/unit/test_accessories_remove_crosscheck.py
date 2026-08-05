"""Unit tests — AccessoriesPage REMOVE-flow conflict cross-check wiring.

The REMOVE conflict check is gated on the behavioral mesh mapping
captured during ADD (the set-difference of getAddedAccList() around the
add click) — live probing confirmed this is the ONLY reliable UI->mesh
join (the DOM carries no part IDs or mesh names in any attribute). These
tests drive validate_all() against a stateful fake scene to prove:
  1. a clean add/remove produces NO conflict finding (no false positive
     from the deliberate removal itself),
  2. a remove that side-effect-drops another item's mesh while the DOM
     still shows that item as added is flagged GHOST_UI_STATE,
  3. without a readable runtime API, no conflict check runs at all.
"""
from __future__ import annotations

from engines.functional_outcome.oracles.accessory_conflict_crosscheck import (
    APPEARANCE_OBSERVED,
    DEFAULT_RESTORED,
    GHOST_APPEARANCE,
    GHOST_UI_STATE,
)
from pages.accessories_page import AccessoriesPage

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage, FakeLogger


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
    """One accessory row bound to a shared fake 3D scene (a plain list of
    mesh names). Clicking add/remove mutates that scene exactly the way
    the scenario dictates."""

    def __init__(self, name, world, meshes, removable=True,
                 remove_side_effect=None):
        self.name = name
        self.world = world
        self.meshes = list(meshes)
        self.removable = removable
        self.remove_side_effect = remove_side_effect or (lambda scene: None)
        self.added = False

    def on_add(self):
        self.added = True
        self.world.scene.extend(self.meshes)

    def on_remove(self):
        self.added = False
        for m in self.meshes:
            if m in self.world.scene:
                self.world.scene.remove(m)
        self.remove_side_effect(self.world.scene)

    def query_selector(self, sel):
        if sel == ".heading":
            return FakePlaywrightElement(text=self.name)
        if sel == ".price":
            return FakePlaywrightElement(text="₹500")
        if sel == ".add-btn":
            return _AddButton(self)
        return None

    def query_selector_all(self, sel):
        if sel == ".minus-btn" and self.removable and self.added:
            return [_MinusButton(self)]
        if sel == "img":
            return []
        return []

    def is_visible(self):
        return True

    def is_enabled(self):
        return True


class _World:
    def __init__(self, api_available=True):
        self.scene = []
        self.api_available = api_available

    def router(self, script, arg=None):
        if "getAddedAccList" in script:
            return list(self.scene) if self.api_available else None
        if "el.click()" in script and arg is not None:
            arg.click()
            return None
        return None


def _page(driver, monkeypatch):
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    page = AccessoriesPage(driver, FakeLogger())
    page._ITEM = ".item"
    page._HEADING = ".heading"
    page._PRICE = ".price"
    page._ADD_BTN = ".add-btn"
    page._COUNT_MINUS = ".minus-btn"
    page._LOAD_MORE = ".load-more"
    page.open_panel = lambda variant="": True
    page.close_panel = lambda: None
    return page


def _driver(world, items):
    return FakePlaywrightPage(script_router=world.router,
                              elements={".item": items, ".load-more": []})


def test_clean_add_remove_produces_no_conflict_finding(monkeypatch):
    world = _World()
    items = [_Item("Roof Rails", world, ["ACC_ROOF_RAILS"])]
    page = _page(_driver(world, items), monkeypatch)

    results = page.validate_all(variant="Alpha+")
    r = results["Roof Rails"]
    assert r["scene_meshes"] == ["ACC_ROOF_RAILS"]
    assert r["scene_confirmed_add"] is True
    assert r["scene_confirmed_remove"] is True
    assert r["conflict_finding"] is None
    assert r["conflict_finding_remove"] is None   # the deliberate removal is not a conflict


def test_remove_side_effect_with_stale_ui_is_ghost_ui_state(monkeypatch):
    """Rails is added but exposes no remove control (its DOM stays 'added'
    forever). Seat's remove side-effect-drops rails' mesh from the scene
    — the scene lost more than the DOM did: a ghost UI state."""
    world = _World()

    def drop_rails(scene):
        if "ACC_ROOF_RAILS" in scene:
            scene.remove("ACC_ROOF_RAILS")

    rails = _Item("Roof Rails", world, ["ACC_ROOF_RAILS"], removable=False)
    seat = _Item("Seat Cover", world, ["ACC_SEAT_COVER"],
                 remove_side_effect=drop_rails)
    page = _page(_driver(world, [rails, seat]), monkeypatch)

    results = page.validate_all(variant="Alpha+")

    assert results["Roof Rails"]["conflict_finding_remove"] is None  # never removed
    finding = results["Seat Cover"]["conflict_finding_remove"]
    assert finding is not None
    assert finding["kind"] == GHOST_UI_STATE
    assert finding["is_defect"] is True
    assert finding["vanished_from_scene"] == ["ACC_ROOF_RAILS"]


def test_no_runtime_api_means_no_conflict_check_at_all(monkeypatch):
    world = _World(api_available=False)
    items = [_Item("Mud Flap", world, ["ACC_MUD_FLAP"])]
    page = _page(_driver(world, items), monkeypatch)

    results = page.validate_all(variant="Alpha+")
    r = results["Mud Flap"]
    assert r["scene_meshes"] is None
    assert r["scene_confirmed_add"] is None
    assert r["scene_confirmed_remove"] is None
    assert r["conflict_finding"] is None
    assert r["conflict_finding_remove"] is None
    assert r["appearance_findings"] is None


# ── Symmetric appearance check on REMOVE ─────────────────────────────────────
def test_default_restoration_is_informational_and_remove_still_confirmed(monkeypatch):
    """Removing a seat cover restores the factory default seat mesh: the
    scene list stays the same LENGTH (accessory out, default in). This
    must be reported as DEFAULT_RESTORED (not a defect) — and the
    membership-based remove confirmation must still PASS, where the old
    length-based check would have false-failed a working removal."""
    world = _World()

    def restore_default(scene):
        scene.append("DEFAULT_SEAT")

    items = [_Item("Seat Cover", world, ["ACC_SEAT_COVER"],
                   remove_side_effect=restore_default)]
    page = _page(_driver(world, items), monkeypatch)

    results = page.validate_all(variant="Alpha+")
    r = results["Seat Cover"]
    assert r["scene_confirmed_remove"] is True     # tracked mesh really left
    assert r["conflict_finding_remove"] is None    # nothing extra vanished
    findings = r["appearance_findings"]
    assert findings is not None and len(findings) == 1
    assert findings[0]["kind"] == DEFAULT_RESTORED
    assert findings[0]["is_defect"] is False
    assert findings[0]["appeared_in_scene"] == ["DEFAULT_SEAT"]


def test_known_catalog_mesh_reappearing_without_ui_add_is_ghost_appearance(monkeypatch):
    """Rails was mapped earlier in the run (its ADD diff), then removed.
    Seat's remove side-effect re-attaches the RAILS mesh to the scene while
    the UI shows nothing newly added — a catalog accessory the UI denies."""
    world = _World()

    def reattach_rails(scene):
        scene.append("ACC_ROOF_RAILS")

    rails = _Item("Roof Rails", world, ["ACC_ROOF_RAILS"])
    seat = _Item("Seat Cover", world, ["ACC_SEAT_COVER"],
                 remove_side_effect=reattach_rails)
    page = _page(_driver(world, [rails, seat]), monkeypatch)

    results = page.validate_all(variant="Alpha+")

    assert results["Roof Rails"]["appearance_findings"] is None   # clean item
    findings = results["Seat Cover"]["appearance_findings"]
    assert findings is not None and len(findings) == 1
    assert findings[0]["kind"] == GHOST_APPEARANCE
    assert findings[0]["is_defect"] is True
    assert findings[0]["appeared_in_scene"] == ["ACC_ROOF_RAILS"]


def test_catalog_mesh_reappearing_with_ui_agreement_is_observed_not_defect(monkeypatch):
    """Same reappearance, but the UI also newly shows the rails item as
    added — both sides moved, so this is an observed rule, not a ghost."""
    world = _World()
    rails = _Item("Roof Rails", world, ["ACC_ROOF_RAILS"])

    def reattach_rails_with_ui(scene):
        scene.append("ACC_ROOF_RAILS")
        rails.added = True   # the UI re-marks the rails item as added too

    seat = _Item("Seat Cover", world, ["ACC_SEAT_COVER"],
                 remove_side_effect=reattach_rails_with_ui)
    page = _page(_driver(world, [rails, seat]), monkeypatch)

    results = page.validate_all(variant="Alpha+")
    findings = results["Seat Cover"]["appearance_findings"]
    assert findings is not None and len(findings) == 1
    assert findings[0]["kind"] == APPEARANCE_OBSERVED
    assert findings[0]["is_defect"] is False
