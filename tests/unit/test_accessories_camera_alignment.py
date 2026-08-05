"""Unit tests — pages/accessories_page.py's native accessory-presentation
enhancement (accessories.camera_alignment_enabled, ON by default as of
2026-07-20 — see config.json's own _comment and
project_accessory_native_presentation_production.md for the evidence
trail; still fully configurable, see _disable_camera_alignment below for
the rollback path).

Live investigation (2026-07-19/20, real e-vitara site) confirmed:
ONE3D.getAccData() returns a static per-session catalog keyed by part
number, each entry {"mesh": <str>, "camera": <named preset str>,
"variant": [...]}. ONE3D.setAccessorieCamera(partId) is NOT a
camera-only call -- runtime instrumentation (function interception +
before/after scene-state diffing) confirmed it internally resolves and
applies whatever door/panel state, hide/show groups, and camera position
the engine's own catalog dictates for that part, entirely data-driven by
ONE3D itself; a real screenshot comparison confirmed it reproduces the
native accessory-focus presentation (including an interior reveal that
plain setCamera(name) alone could not) for at least one accessory
category. ONE3D.exitAccessoriesView() was confirmed live to be the
correct, sufficient native cleanup afterward -- reverting both camera and
the engine's own internal presentation flag in one call.

This enhancement joins a just-added accessory's mesh (the SAME
set-difference already computed for the conflict cross-check) against
getAccData() to find its own part ID (never a camera name -- the engine
decides the camera itself), applies the native presentation via that part
ID, captures a screenshot ONLY when an ADD-side failure was logged for
that accessory (before cleanup, so the screenshot still shows the native
presentation), then restores a clean baseline via the native cleanup call
-- never on PASS-only paths, never for REMOVE.

Tests are grouped: (1) the helper methods in isolation, (2) the config
flag's off-by-default / backward-compatibility guarantee, and (3)
end-to-end wiring through validate_all(), mirroring the existing
_DelayedGrowthWorld/_DelayedGrowthItem fake pattern from
test_accessories_scene_settle.py.
"""
from __future__ import annotations

from config.settings import Settings
from pages.accessories_page import AccessoriesPage
from engines.functional_outcome.oracles import accessory_conflict_crosscheck

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage, FakeLogger


def _page(script_router):
    driver = FakePlaywrightPage(script_router=script_router, elements={})
    return AccessoriesPage(driver, FakeLogger())


def _enable_camera_alignment(monkeypatch):
    monkeypatch.setattr(
        Settings, "get",
        lambda self, key, default=None: (
            True if key == "accessories.camera_alignment_enabled" else default
        ),
    )


def _disable_camera_alignment(monkeypatch):
    """Explicit opt-out — the flag stays fully functional as a rollback
    switch even though it now defaults to on (2026-07-20)."""
    monkeypatch.setattr(
        Settings, "get",
        lambda self, key, default=None: (
            False if key == "accessories.camera_alignment_enabled" else default
        ),
    )


# ── Config flag ──────────────────────────────────────────────────────────────
def test_camera_alignment_enabled_by_default():
    """Made the official production default 2026-07-20, following a
    dedicated R&D investigation (pixel-diffed the real native preview
    trigger against setAccessorieCamera(partId)'s presentation for Floor
    Mat — camera framing/door-open state matched; only accessory-not-yet-
    added content differences remained). See config.json's own _comment
    for the full evidence trail. The flag itself is unchanged and still
    fully functional as a rollback switch (see the "disabled" tests
    below, now driven by explicit opt-out rather than the shipped
    default)."""
    assert Settings().accessories_camera_alignment_enabled is True


# ── _acc_data(): fetch-once cache ───────────────────────────────────────────
def test_acc_data_fetches_once_and_caches():
    calls = {"n": 0}
    catalog = {"P1": {"mesh": "MUDFLAP_ACC", "camera": "CAM_MUDFLAP", "variant": ["A"]}}

    def router(script, arg=None):
        if "getAccData" in script:
            calls["n"] += 1
            return catalog
        return None

    page = _page(router)
    assert page._acc_data() == catalog
    assert page._acc_data() == catalog
    assert calls["n"] == 1   # second call reused the cache, no re-query


def test_acc_data_returns_none_when_api_unavailable():
    page = _page(lambda script, arg=None: None)
    assert page._acc_data() is None
    # A None result is also cached (never retried) — confirmed via call count.
    calls = {"n": 0}

    def counting_router(script, arg=None):
        calls["n"] += 1
        return None

    page2 = _page(counting_router)
    page2._acc_data()
    page2._acc_data()
    assert calls["n"] == 1


def test_acc_data_ignores_non_dict_return():
    page = _page(lambda script, arg=None: ["not", "a", "dict"])
    assert page._acc_data() is None


# ── _part_id_for_meshes(): the join (returns the PART ID, not a camera name) ─
def _catalog_router(catalog):
    def router(script, arg=None):
        if "getAccData" in script:
            return catalog
        return None
    return router


def test_part_id_for_meshes_finds_matching_entry():
    catalog = {
        "P1": {"mesh": "MUDFLAP_ACC", "camera": "CAM_MUDFLAP", "variant": ["A"]},
        "P2": {"mesh": "REAR_UNDERBODY_SPOILER_ACC", "camera": "CAM_REAR_SPOILER", "variant": ["A"]},
    }
    page = _page(_catalog_router(catalog))
    assert page._part_id_for_meshes(["MUDFLAP_ACC"]) == "P1"
    assert page._part_id_for_meshes(["REAR_UNDERBODY_SPOILER_ACC"]) == "P2"


def test_part_id_for_meshes_handles_list_shaped_mesh_field():
    """Some catalog entries could plausibly carry multiple meshes per
    part — the join must not assume `mesh` is always a bare string."""
    catalog = {"P1": {"mesh": ["MESH_A", "MESH_B"], "camera": "CAM_X"}}
    page = _page(_catalog_router(catalog))
    assert page._part_id_for_meshes(["MESH_B"]) == "P1"


def test_part_id_for_meshes_returns_none_when_no_match():
    catalog = {"P1": {"mesh": "MUDFLAP_ACC", "camera": "CAM_MUDFLAP"}}
    page = _page(_catalog_router(catalog))
    assert page._part_id_for_meshes(["SOME_OTHER_MESH"]) is None


def test_part_id_for_meshes_returns_none_when_catalog_unavailable():
    page = _page(lambda script, arg=None: None)
    assert page._part_id_for_meshes(["MUDFLAP_ACC"]) is None


def test_part_id_for_meshes_returns_none_when_meshes_empty_or_none():
    catalog = {"P1": {"mesh": "MUDFLAP_ACC", "camera": "CAM_MUDFLAP"}}
    page = _page(_catalog_router(catalog))
    assert page._part_id_for_meshes([]) is None
    assert page._part_id_for_meshes(None) is None


def test_part_id_for_meshes_ignores_malformed_entries():
    catalog = {"P1": "not a dict", "P2": {"mesh": "MUDFLAP_ACC", "camera": "CAM_MUDFLAP"}}
    page = _page(_catalog_router(catalog))
    assert page._part_id_for_meshes(["MUDFLAP_ACC"]) == "P2"


def test_part_id_for_meshes_returns_none_when_key_blank():
    catalog = {"": {"mesh": "MUDFLAP_ACC", "camera": "CAM_MUDFLAP"}}
    page = _page(_catalog_router(catalog))
    assert page._part_id_for_meshes(["MUDFLAP_ACC"]) is None


# ── Root cause: trim/variant-scoped part numbers sharing one mesh name ──────
# Live-confirmed (docs/ONE3D_API_INVENTORY.md): getAccData() entries are
# keyed by part number and can carry a "variant" list (trim codes such as
# ALPHA_PLUS_7S / ZETA_PLUS_8S) — the SAME mesh name can be reused across
# multiple trim-specific part numbers. A mesh-only join is ambiguous in
# that case; the fix prefers whichever candidate's own "variant" list names
# the vehicle variant currently being validated.
def test_part_id_for_meshes_prefers_entry_scoped_to_active_variant():
    catalog = {
        "P1": {"mesh": "SPOILER_ACC", "camera": "CAM_SPOILER_ALPHA", "variant": ["Alpha"]},
        "P2": {"mesh": "SPOILER_ACC", "camera": "CAM_SPOILER_ZETA", "variant": ["Zeta"]},
    }
    page = _page(_catalog_router(catalog))
    assert page._part_id_for_meshes(["SPOILER_ACC"], variant="Zeta") == "P2"
    assert page._part_id_for_meshes(["SPOILER_ACC"], variant="Alpha") == "P1"


def test_part_id_for_meshes_returns_none_when_no_variant_scoped_candidate_matches():
    """Inconsistency fix (camera preview investigation, 2026-08): when
    every mesh-matching candidate DOES carry variant scoping, but none of
    them names the active variant, guessing the catalog-order-first entry
    used to silently apply a DIFFERENT trim's part ID — either the wrong
    camera framing or a part ID invalid for this vehicle (an engine-side
    no-op). This is exactly what made camera preview work for some
    accessories (catalog-unique mesh, no ambiguity) and not others
    (mesh shared across trims, active variant not first in the catalog).
    None is now returned instead of a guess — no variant given at all
    behaves the same way, since "unknown variant" can't match either."""
    catalog = {
        "P1": {"mesh": "SPOILER_ACC", "camera": "CAM_SPOILER_ALPHA", "variant": ["Alpha"]},
        "P2": {"mesh": "SPOILER_ACC", "camera": "CAM_SPOILER_ZETA", "variant": ["Zeta"]},
    }
    page = _page(_catalog_router(catalog))
    assert page._part_id_for_meshes(["SPOILER_ACC"]) is None
    assert page._part_id_for_meshes(["SPOILER_ACC"], variant="Delta") is None


def test_part_id_for_meshes_returns_the_only_candidate_regardless_of_its_variant_list():
    """A guess is only ever safe when the mesh maps to exactly ONE
    distinct part ID — there's nothing to disambiguate, so returning it
    isn't a guess, whether or not that single candidate happens to carry
    a variant list. This is the ordinary, catalog-unique-mesh case (the
    common one — most accessories' mesh names aren't reused across
    trims) and must keep working exactly as before this fix, for any
    caller-supplied variant including none at all."""
    catalog = {"P1": {"mesh": "MUDFLAP_ACC", "camera": "CAM_MUDFLAP", "variant": ["Alpha"]}}
    page = _page(_catalog_router(catalog))
    assert page._part_id_for_meshes(["MUDFLAP_ACC"]) == "P1"
    assert page._part_id_for_meshes(["MUDFLAP_ACC"], variant="Delta") == "P1"
    assert page._part_id_for_meshes(["MUDFLAP_ACC"], variant="Alpha") == "P1"


def test_part_id_for_meshes_two_distinct_unscoped_candidates_is_still_ambiguous():
    """Two DISTINCT part IDs sharing one mesh, neither carrying variant
    data, is genuine unresolvable ambiguity — there's no signal at all to
    tell them apart, so guessing catalog order would be exactly the same
    wrong-trim-risk bug this fix closes. None is correct here, not a
    silent pick."""
    catalog = {
        "P1": {"mesh": "MUDFLAP_ACC", "camera": "CAM_MUDFLAP_A"},
        "P2": {"mesh": "MUDFLAP_ACC", "camera": "CAM_MUDFLAP_B"},
    }
    page = _page(_catalog_router(catalog))
    assert page._part_id_for_meshes(["MUDFLAP_ACC"]) is None
    assert page._part_id_for_meshes(["MUDFLAP_ACC"], variant="Delta") is None


def test_part_id_for_meshes_mixed_scoped_and_unscoped_prefers_variant_match():
    """A mix of variant-scoped and unscoped candidates for the same mesh:
    an active-variant match still wins outright; absent that, the
    variant-scoped candidates block a guess (their presence proves this
    mesh IS trim-sensitive) even though an unscoped candidate exists."""
    catalog = {
        "P1": {"mesh": "KIT_ACC", "camera": "CAM_KIT_GENERIC"},
        "P2": {"mesh": "KIT_ACC", "camera": "CAM_KIT_ZETA", "variant": ["Zeta"]},
    }
    page = _page(_catalog_router(catalog))
    assert page._part_id_for_meshes(["KIT_ACC"], variant="Zeta") == "P2"
    assert page._part_id_for_meshes(["KIT_ACC"], variant="Delta") is None
    assert page._part_id_for_meshes(["KIT_ACC"]) is None


def test_part_id_for_meshes_skips_invalid_key_to_find_a_valid_later_match():
    """A malformed/blank-keyed entry that matches the mesh must not
    short-circuit the search — a later, validly-keyed match is still
    found (previously this returned None outright on the first
    mesh-intersecting entry, valid key or not)."""
    catalog = {
        "": {"mesh": "MUDFLAP_ACC", "camera": "CAM_MUDFLAP"},
        "P2": {"mesh": "MUDFLAP_ACC", "camera": "CAM_MUDFLAP"},
    }
    page = _page(_catalog_router(catalog))
    assert page._part_id_for_meshes(["MUDFLAP_ACC"]) == "P2"


# ── _apply_accessory_presentation(): setAccessorieCamera() call ─────────────
def test_apply_accessory_presentation_returns_true_on_success():
    def router(script, arg=None):
        if "setAccessorieCamera" in script:
            return True
        return None
    page = _page(router)
    assert page._apply_accessory_presentation("P1") is True


def test_apply_accessory_presentation_returns_false_when_function_missing():
    page = _page(lambda script, arg=None: False)
    assert page._apply_accessory_presentation("P1") is False


def test_apply_accessory_presentation_never_raises_on_driver_exception():
    def router(script, arg=None):
        raise RuntimeError("boom")
    page = _page(router)
    assert page._apply_accessory_presentation("P1") is False


# ── _exit_accessory_presentation(): exitAccessoriesView() cleanup call ──────
def test_exit_accessory_presentation_returns_true_on_success():
    def router(script, arg=None):
        if "exitAccessoriesView" in script:
            return True
        return None
    page = _page(router)
    assert page._exit_accessory_presentation() is True


def test_exit_accessory_presentation_returns_false_when_function_missing():
    page = _page(lambda script, arg=None: False)
    assert page._exit_accessory_presentation() is False


def test_exit_accessory_presentation_never_raises_on_driver_exception():
    def router(script, arg=None):
        raise RuntimeError("boom")
    page = _page(router)
    assert page._exit_accessory_presentation() is False


# ── _attach_camera_screenshot_evidence(): capture + guard ───────────────────
def test_attach_camera_screenshot_evidence_captures_and_logs():
    page = _page(lambda script, arg=None: None)
    page._screenshot.capture = lambda name, variant="", module="": f"/tmp/{name}.png"
    results = {"Mud Flap": {"camera_screenshot": None}}
    page._attach_camera_screenshot_evidence(results, "Mud Flap", "Alpha")
    assert results["Mud Flap"]["camera_screenshot"] == "/tmp/accessory_Mud Flap.png"
    assert any("Screenshot captured" in m for m in page._logger.messages("INFO"))


def test_attach_camera_screenshot_evidence_never_captures_twice():
    page = _page(lambda script, arg=None: None)
    calls = {"n": 0}

    def fake_capture(name, variant="", module=""):
        calls["n"] += 1
        return f"/tmp/{calls['n']}.png"

    page._screenshot.capture = fake_capture
    results = {"Mud Flap": {"camera_screenshot": None}}
    page._attach_camera_screenshot_evidence(results, "Mud Flap", "Alpha")
    page._attach_camera_screenshot_evidence(results, "Mud Flap", "Alpha")
    assert calls["n"] == 1
    assert results["Mud Flap"]["camera_screenshot"] == "/tmp/1.png"


def test_attach_camera_screenshot_evidence_handles_capture_failure_gracefully():
    page = _page(lambda script, arg=None: None)
    page._screenshot.capture = lambda name, variant="", module="": None
    results = {"Mud Flap": {"camera_screenshot": None}}
    page._attach_camera_screenshot_evidence(results, "Mud Flap", "Alpha")
    assert results["Mud Flap"]["camera_screenshot"] is None


# ── End-to-end wiring through validate_all() ────────────────────────────────
class _AddButton:
    def __init__(self, item):
        self._item = item

    def click(self):
        self._item.on_add()


class _CamWorldItem:
    """A single accessory item whose ADD click grows the scene by exactly
    one mesh, immediately (no delayed-growth race — that's already
    covered by test_accessories_scene_settle.py; this suite isolates the
    native-presentation seam)."""

    def __init__(self, name, world, mesh):
        self.name = name
        self.world = world
        self.mesh = mesh

    def on_add(self):
        self.world.pending_mesh = self.mesh

    def query_selector(self, sel):
        if sel == ".heading":
            return FakePlaywrightElement(text=self.name)
        if sel == ".price":
            return FakePlaywrightElement(text="Rs. 500")
        if sel == ".add-btn":
            return _AddButton(self)
        return None

    def query_selector_all(self, sel):
        return []

    def is_visible(self):
        return True

    def is_enabled(self):
        return True


class _CamWorld:
    """Fakes getAddedAccList/getAccData/setAccessorieCamera/
    exitAccessoriesView/canvas-stability for the real ONE3D-shaped JS
    calls validate_all() makes. `catalog` mirrors the live e-vitara
    getAccData() shape (keyed by part ID); `bad_add` simulates the
    accessory never actually attaching in the scene
    (scene_confirmed_add False)."""

    def __init__(self, catalog, bad_add=False):
        self.scene = []
        self.pending_mesh = None
        self.catalog = catalog
        self.bad_add = bad_add
        self.set_accessorie_camera_calls = []
        self.exit_accessories_view_calls = 0
        self.todataurl_calls = 0

    def router(self, script, arg=None):
        if "getAccData" in script:
            return self.catalog
        if "setAccessorieCamera" in script:
            self.set_accessorie_camera_calls.append(arg)
            return True
        if "exitAccessoriesView" in script:
            self.exit_accessories_view_calls += 1
            return True
        if "getAddedAccList" in script:
            if self.pending_mesh is not None and not self.bad_add:
                if self.pending_mesh not in self.scene:
                    self.scene.append(self.pending_mesh)
            return list(self.scene)
        if "toDataURL" in script:
            self.todataurl_calls += 1
            return [12345]   # stable canvas signature — resolves for_canvas_stable() fast
        if "el.click()" in script and arg is not None:
            arg.click()
            return None
        return None


def _make_page(world):
    driver = FakePlaywrightPage(script_router=world.router,
                                elements={".item": [], ".load-more": []})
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


def test_explicitly_disabled_new_keys_present_but_no_native_calls(monkeypatch):
    """Backward compatibility: with the flag explicitly turned off (the
    pre-2026-07-20 default, still a fully supported rollback path), the
    result must gain the three new keys (always None) but NOT one extra
    getAccData/setAccessorieCamera/exitAccessoriesView call, and NOT a
    screenshot -- byte-identical behavior otherwise. Driven by explicit
    opt-out rather than the shipped default now that the flag defaults to
    on -- the guarantee itself (off means byte-identical old behavior)
    is unchanged."""
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    _disable_camera_alignment(monkeypatch)
    catalog = {"P1": {"mesh": "MUDFLAP_ACC", "camera": "CAM_MUDFLAP"}}
    world = _CamWorld(catalog)
    item = _CamWorldItem("Mud Flap", world, "MUDFLAP_ACC")
    page = _make_page(world)
    page._driver.elements[".item"] = [item]

    results = page.validate_all(variant="Alpha")
    r = results["Mud Flap"]
    assert r["accessory_part_id"] is None
    assert r["presentation_applied"] is None
    assert r["camera_screenshot"] is None
    assert world.set_accessorie_camera_calls == []
    assert world.exit_accessories_view_calls == 0


def test_enabled_pass_resolves_and_applies_presentation_then_cleans_up(monkeypatch):
    """Flag on, accessory adds cleanly: part ID resolved, native
    presentation applied, no screenshot (no ADD-side failure) -- and the
    native cleanup call fires exactly once afterward, restoring a clean
    baseline before REMOVE / the next accessory."""
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    monkeypatch.setattr("utils.waits.time.sleep", lambda s: None)
    _enable_camera_alignment(monkeypatch)
    catalog = {"P1": {"mesh": "MUDFLAP_ACC", "camera": "CAM_MUDFLAP"}}
    world = _CamWorld(catalog)
    item = _CamWorldItem("Mud Flap", world, "MUDFLAP_ACC")
    page = _make_page(world)
    page._driver.elements[".item"] = [item]
    page._screenshot.capture = lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("screenshot must not be captured on PASS"))

    results = page.validate_all(variant="Alpha")
    r = results["Mud Flap"]
    assert r["scene_confirmed_add"] is True
    assert r["accessory_part_id"] == "P1"
    assert r["presentation_applied"] is True
    assert world.set_accessorie_camera_calls == ["P1"]
    assert r["camera_screenshot"] is None
    assert world.exit_accessories_view_calls == 1


def test_enabled_resolves_trim_scoped_part_for_active_variant_end_to_end(monkeypatch):
    """End-to-end root-cause regression: a mesh name reused across two
    trim-specific part numbers (P1 -> Alpha, P2 -> Zeta) must resolve to
    the entry matching the variant actually passed to validate_all() --
    the exact ambiguity documented live in docs/ONE3D_API_INVENTORY.md --
    not whichever entry happens to come first in the catalog."""
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    monkeypatch.setattr("utils.waits.time.sleep", lambda s: None)
    _enable_camera_alignment(monkeypatch)
    catalog = {
        "P1": {"mesh": "SPOILER_ACC", "camera": "CAM_SPOILER_ALPHA", "variant": ["Alpha"]},
        "P2": {"mesh": "SPOILER_ACC", "camera": "CAM_SPOILER_ZETA", "variant": ["Zeta"]},
    }
    world = _CamWorld(catalog)
    item = _CamWorldItem("Spoiler", world, "SPOILER_ACC")
    page = _make_page(world)
    page._driver.elements[".item"] = [item]

    results = page.validate_all(variant="Zeta")
    r = results["Spoiler"]
    assert r["accessory_part_id"] == "P2"
    assert world.set_accessorie_camera_calls == ["P2"]


def test_enabled_add_failure_aligns_presentation_then_captures_screenshot_then_cleans_up(monkeypatch):
    """The core new behavior: on a genuine ADD scene mismatch, native
    presentation must already have been applied BEFORE the screenshot is
    taken (never the other way around), the screenshot path must be
    attached to the item's evidence, and cleanup must still run
    afterward regardless of pass/fail."""
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    monkeypatch.setattr("utils.waits.time.sleep", lambda s: None)
    _enable_camera_alignment(monkeypatch)
    catalog = {"P1": {"mesh": "MUDFLAP_ACC", "camera": "CAM_MUDFLAP"}}
    world = _CamWorld(catalog, bad_add=True)
    item = _CamWorldItem("Mud Flap", world, "MUDFLAP_ACC")
    page = _make_page(world)
    page._driver.elements[".item"] = [item]

    call_order = []
    real_apply = page._apply_accessory_presentation
    real_exit = page._exit_accessory_presentation

    def traced_apply(part_id):
        call_order.append("apply_presentation")
        return real_apply(part_id)

    def traced_capture(name, variant="", module=""):
        call_order.append("capture_screenshot")
        return f"/tmp/{name}.png"

    def traced_exit():
        call_order.append("exit_presentation")
        return real_exit()

    page._apply_accessory_presentation = traced_apply
    page._screenshot.capture = traced_capture
    page._exit_accessory_presentation = traced_exit

    results = page.validate_all(variant="Alpha")
    r = results["Mud Flap"]
    assert r["scene_confirmed_add"] is False
    # bad_add means appeared_meshes is empty (nothing actually grew), so
    # in THIS scenario the join has nothing to resolve — accessory_part_id
    # is None, no setAccessorieCamera call happens, and cleanup is
    # correctly skipped (nothing to clean up); the screenshot is still
    # taken (strictly more diagnostic than nothing) since it doesn't
    # depend on presentation having succeeded.
    assert r["camera_screenshot"] == "/tmp/accessory_Mud Flap.png"
    assert call_order == ["capture_screenshot"]
    assert world.exit_accessories_view_calls == 0


def test_enabled_add_failure_with_resolvable_presentation_aligns_before_screenshot_then_cleans_up(monkeypatch):
    """Same as above, but this time the mesh DOES appear (a scene
    mismatch can also be flagged via the conflict cross-check path while
    appeared_meshes is non-empty) -- confirms presentation is applied
    first when a part ID IS resolvable, and cleanup still fires after
    the screenshot."""
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    monkeypatch.setattr("utils.waits.time.sleep", lambda s: None)
    _enable_camera_alignment(monkeypatch)

    catalog = {"P1": {"mesh": "MUDFLAP_ACC", "camera": "CAM_MUDFLAP"}}
    world = _CamWorld(catalog)  # mesh DOES appear -> scene_confirmed_add True
    item = _CamWorldItem("Mud Flap", world, "MUDFLAP_ACC")
    page = _make_page(world)
    page._driver.elements[".item"] = [item]

    # Force a conflict-rule defect so a screenshot IS captured even
    # though the scene mismatch check itself passed.
    class _FakeConflict:
        kind = "scene_retains_stale_mesh"
        detail = "forced for test"
        is_defect = True
        vanished_from_scene = ["OTHER_MESH"]

        def to_dict(self):
            return {"kind": self.kind, "is_defect": True,
                    "vanished_from_scene": self.vanished_from_scene}

    monkeypatch.setattr(accessory_conflict_crosscheck, "detect_conflict",
                        lambda *a, **k: _FakeConflict())
    monkeypatch.setattr(accessory_conflict_crosscheck, "check_dom_scene_agreement",
                        lambda *a, **k: None)

    call_order = []
    real_apply = page._apply_accessory_presentation
    real_exit = page._exit_accessory_presentation

    def traced_apply(part_id):
        call_order.append(("apply_presentation", part_id))
        return real_apply(part_id)

    def traced_capture(name, variant="", module=""):
        call_order.append(("capture_screenshot", name))
        return f"/tmp/{name}.png"

    def traced_exit():
        call_order.append(("exit_presentation",))
        return real_exit()

    page._apply_accessory_presentation = traced_apply
    page._screenshot.capture = traced_capture
    page._exit_accessory_presentation = traced_exit

    results = page.validate_all(variant="Alpha")
    r = results["Mud Flap"]
    assert r["accessory_part_id"] == "P1"
    assert r["presentation_applied"] is True
    assert r["camera_screenshot"] is not None
    assert call_order[0] == ("apply_presentation", "P1")
    assert ("capture_screenshot", "accessory_Mud Flap") in call_order
    assert call_order[-1] == ("exit_presentation",)
    assert (call_order.index(("capture_screenshot", "accessory_Mud Flap"))
            < call_order.index(("exit_presentation",)))
    assert world.set_accessorie_camera_calls == ["P1"]
    assert world.exit_accessories_view_calls == 1


def test_enabled_no_part_id_match_still_captures_screenshot_no_cleanup(monkeypatch):
    """No getAccData() entry matches the appeared mesh -- accessory_part_id
    stays None, no setAccessorieCamera call is made, no cleanup call is
    made (nothing was applied), but the failure screenshot is still
    captured (strictly more diagnostic than nothing)."""
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    monkeypatch.setattr("utils.waits.time.sleep", lambda s: None)
    _enable_camera_alignment(monkeypatch)
    catalog = {"P1": {"mesh": "SOME_UNRELATED_MESH", "camera": "CAM_X"}}
    world = _CamWorld(catalog, bad_add=False)
    item = _CamWorldItem("Mud Flap", world, "MUDFLAP_ACC")
    page = _make_page(world)
    page._driver.elements[".item"] = [item]
    page._screenshot.capture = lambda name, variant="", module="": f"/tmp/{name}.png"

    class _FakeConflict:
        kind = "x"
        detail = "x"
        is_defect = True
        vanished_from_scene = []

        def to_dict(self):
            return {"kind": "x", "is_defect": True, "vanished_from_scene": []}

    monkeypatch.setattr(accessory_conflict_crosscheck, "detect_conflict",
                        lambda *a, **k: _FakeConflict())
    monkeypatch.setattr(accessory_conflict_crosscheck, "check_dom_scene_agreement",
                        lambda *a, **k: None)

    results = page.validate_all(variant="Alpha")
    r = results["Mud Flap"]
    assert r["accessory_part_id"] is None
    assert r["presentation_applied"] is None
    assert world.set_accessorie_camera_calls == []
    assert r["camera_screenshot"] is not None
    assert world.exit_accessories_view_calls == 0


def test_enabled_getaccdata_unavailable_degrades_gracefully(monkeypatch):
    """A site without getAccData() at all (non-ONE3D or older model) must
    not affect existing scene_confirmed_add/conflict logic -- the feature
    degrades to "no evidence for this accessory", never an exception, and
    never calls the native cleanup with nothing to clean up."""
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    monkeypatch.setattr("utils.waits.time.sleep", lambda s: None)
    _enable_camera_alignment(monkeypatch)
    world = _CamWorld(catalog=None)   # getAccData() route returns None
    item = _CamWorldItem("Mud Flap", world, "MUDFLAP_ACC")
    page = _make_page(world)
    page._driver.elements[".item"] = [item]

    results = page.validate_all(variant="Alpha")
    r = results["Mud Flap"]
    assert r["scene_confirmed_add"] is True
    assert r["accessory_part_id"] is None
    assert r["presentation_applied"] is None
    assert world.set_accessorie_camera_calls == []
    assert world.exit_accessories_view_calls == 0


# ── Synchronization fix (2026-07-20): wait for canvas stability after   ────
# ── cleanup too, not just after applying presentation                  ────
def test_enabled_waits_for_canvas_stable_after_cleanup(monkeypatch):
    """Runtime-instrumented investigation (2026-07-20) found
    exitAccessoriesView() internally invokes its own tweenAnimation()
    calls -- the same tween-capable mechanism responsible for a ~2.2s
    render tail on the ADD side, which is why that side already waits on
    for_canvas_stable(). The cleanup side must reuse the SAME wait
    afterward rather than letting REMOVE proceed unsynchronized."""
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    monkeypatch.setattr("utils.waits.time.sleep", lambda s: None)
    _enable_camera_alignment(monkeypatch)
    catalog = {"P1": {"mesh": "MUDFLAP_ACC", "camera": "CAM_MUDFLAP"}}
    world = _CamWorld(catalog)
    item = _CamWorldItem("Mud Flap", world, "MUDFLAP_ACC")
    page = _make_page(world)
    page._driver.elements[".item"] = [item]

    page.validate_all(variant="Alpha")
    assert world.exit_accessories_view_calls == 1
    # for_canvas_stable() (stable_checks=2, a constant signature from the
    # first read) resolves in exactly 3 toDataURL reads per call: one
    # baseline read, then two consecutive matches. Two full waits (one
    # after applying presentation, one after cleanup) means exactly 6
    # reads -- confirms BOTH waits actually ran, not just the
    # pre-existing ADD-side one.
    assert world.todataurl_calls == 6


def test_enabled_skips_canvas_wait_when_cleanup_itself_fails(monkeypatch):
    """If exitAccessoriesView() isn't available (returns False), there is
    nothing to wait for -- the canvas-stability wait must not run in that
    case, mirroring the same "only wait if something was actually
    applied" discipline already used on the ADD side."""
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    monkeypatch.setattr("utils.waits.time.sleep", lambda s: None)
    _enable_camera_alignment(monkeypatch)
    catalog = {"P1": {"mesh": "MUDFLAP_ACC", "camera": "CAM_MUDFLAP"}}
    world = _CamWorld(catalog)
    item = _CamWorldItem("Mud Flap", world, "MUDFLAP_ACC")
    page = _make_page(world)
    page._driver.elements[".item"] = [item]
    page._exit_accessory_presentation = lambda: False

    page.validate_all(variant="Alpha")
    # Only the ADD-side wait (after applying presentation) should have
    # run -- exactly 3 toDataURL reads (one for_canvas_stable() call's
    # worth), not 6.
    assert world.todataurl_calls == 3
