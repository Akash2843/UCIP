"""Unit tests — pages/accessories_page.py's extend-only scene-list settle
poll (Universal Verification fix for the ADD-side timing race documented in
docs/ONE3D_API_INVENTORY.md: ONE3D.addAccessory() only mutates
getAddedAccList() inside the attach animation's completion callback, an
async delay a single fixed-sleep read could previously lose the race
against — reporting a perfectly working add as scene_confirmed_add=False).

_settle_added_list() must NEVER shorten the caller's existing fixed sleep
(that already happened by the time it's called) and must cost nothing extra
when growth already shows or the API is unavailable — it only extends
patience for the specific case that was racing.

Camera preview investigation (2026-08): _settle_added_list() is now built
on SmartWait.for_custom() — the same reusable, stop-aware condition-poll
primitive already used elsewhere in this file (for_canvas_stable,
for_element_count) — instead of a bespoke `while time.time() < deadline:
time.sleep(...)` loop of its own, per the review that flagged the
duplication. This file's tests exercise the method's own contract
end-to-end through the real fake driver, so they cover the SmartWait-backed
implementation transparently; a dedicated test below also confirms
self._wait.for_custom() is genuinely the thing doing the polling, not a
leftover parallel mechanism.
"""
from __future__ import annotations

from pages.accessories_page import AccessoriesPage
from utils.waits import SmartWait

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage, FakeLogger


def _page(script_router):
    driver = FakePlaywrightPage(script_router=script_router, elements={})
    return AccessoriesPage(driver, FakeLogger())


# ── Direct unit tests of _settle_added_list ─────────────────────────────────
def test_returns_immediately_when_growth_already_shows():
    calls = {"n": 0}

    def router(script, arg=None):
        calls["n"] += 1
        return ["A", "B"]   # the poll read — should never be reached

    page = _page(router)
    result = page._settle_added_list(["A"], ["A", "B"])
    assert result == ["A", "B"]
    assert calls["n"] == 0   # zero extra cost — no poll call at all


def test_returns_after_unchanged_when_either_capture_unavailable():
    """Nothing to poll toward without both captures — passes `after`
    through exactly as given, never fabricating a value."""
    page = _page(lambda script, arg=None: None)
    assert page._settle_added_list(None, None) is None
    assert page._settle_added_list(["A"], None) is None
    assert page._settle_added_list(None, ["A"]) == ["A"]


def test_settle_poll_is_driven_by_smart_wait_for_custom(monkeypatch):
    """Architectural lock: the poll must genuinely go through
    self._wait.for_custom() (SmartWait's shared, stop-aware
    condition-poll primitive) rather than a parallel bespoke loop —
    confirmed by spying on for_custom() itself and asserting it was
    actually called with this method's own deadline."""
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    monkeypatch.setattr("utils.waits.time.sleep", lambda s: None)
    calls = []
    real_for_custom = SmartWait.for_custom

    def spy_for_custom(self, condition, timeout=None):
        calls.append(timeout)
        return real_for_custom(self, condition, timeout=timeout)

    monkeypatch.setattr(SmartWait, "for_custom", spy_for_custom)

    reads = {"n": 0}

    def router(script, arg=None):
        reads["n"] += 1
        return ["A"] if reads["n"] < 2 else ["A", "B"]

    page = _page(router)
    result = page._settle_added_list(["A"], ["A"])

    assert result == ["A", "B"]
    assert calls == [AccessoriesPage._SCENE_SETTLE_EXTRA_WAIT]


def test_extends_and_recovers_delayed_growth(monkeypatch):
    """The exact documented race: the first read after the click hasn't
    grown yet (attach animation still resolving); a later poll read does —
    the fix must recover the correct, later state rather than reporting
    the premature one."""
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    reads = {"n": 0}

    def router(script, arg=None):
        reads["n"] += 1
        return ["A"] if reads["n"] < 3 else ["A", "B"]

    page = _page(router)
    result = page._settle_added_list(["A"], ["A"])   # first read: not grown yet
    assert result == ["A", "B"]
    assert reads["n"] >= 3


def test_gives_up_at_the_cap_and_returns_last_read(monkeypatch):
    """A genuinely broken add (or an animation slower than the cap) must
    still return whatever the last read was — never raise, never hang
    forever waiting for a change that never comes."""
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    monkeypatch.setattr(AccessoriesPage, "_SCENE_SETTLE_EXTRA_WAIT", 0.05)

    def router(script, arg=None):
        return ["A"]   # never grows

    page = _page(router)
    result = page._settle_added_list(["A"], ["A"])
    assert result == ["A"]


def test_mid_poll_read_failure_falls_back_to_original_after():
    """If the API becomes unreadable mid-poll (returns None), fall back to
    the original `after` capture rather than propagating None — a
    momentarily-unreadable API is not evidence the add failed."""
    def router(script, arg=None):
        return None

    page = _page(router)
    result = page._settle_added_list(["A"], ["A"])
    assert result == ["A"]


# ── End-to-end wiring: validate_all() actually uses the settle poll ────────
class _AddButton:
    def __init__(self, item):
        self._item = item

    def click(self):
        self._item.on_add()


class _DelayedGrowthItem:
    """Mirrors real ONE3D behavior: the DOM's own 'added' state (and thus
    the minus/remove button) flips immediately on click, but the 3D scene's
    getAddedAccList() only reflects the add after `resolve_after` reads —
    simulating the attach animation's completion callback."""

    def __init__(self, name, world, mesh, resolve_after=3):
        self.name = name
        self.world = world
        self.mesh = mesh
        self.resolve_after = resolve_after
        self.added = False
        self.add_click_count = 0

    def on_add(self):
        self.add_click_count += 1
        self.added = True
        self.world.pending_mesh = self.mesh
        self.world.resolve_after = self.resolve_after
        self.world.reads_since_click = 0

    def query_selector(self, sel):
        if sel == ".heading":
            return FakePlaywrightElement(text=self.name)
        if sel == ".price":
            return FakePlaywrightElement(text="Rs. 500")
        if sel == ".add-btn":
            return _AddButton(self)
        return None

    def query_selector_all(self, sel):
        if sel == ".minus-btn" and self.added:
            return []   # not exercising REMOVE in this test
        if sel == "img":
            return []
        return []

    def is_visible(self):
        return True

    def is_enabled(self):
        return True


class _DelayedGrowthWorld:
    def __init__(self):
        self.scene = []
        self.pending_mesh = None
        self.resolve_after = 0
        self.reads_since_click = 0

    def router(self, script, arg=None):
        if "getAddedAccList" in script:
            if self.pending_mesh is not None and self.resolve_after is not None:
                self.reads_since_click += 1
                if (self.reads_since_click >= self.resolve_after
                        and self.pending_mesh not in self.scene):
                    self.scene.append(self.pending_mesh)
            return list(self.scene)
        if "el.click()" in script and arg is not None:
            arg.click()
            return None
        return None


def test_validate_all_recovers_a_delayed_add_via_the_settle_poll(monkeypatch):
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    world = _DelayedGrowthWorld()
    item = _DelayedGrowthItem("Mud Flap", world, "ACC_MUD_FLAP", resolve_after=3)
    driver = FakePlaywrightPage(script_router=world.router,
                                elements={".item": [item], ".load-more": []})
    page = AccessoriesPage(driver, FakeLogger())
    page._ITEM = ".item"
    page._HEADING = ".heading"
    page._PRICE = ".price"
    page._ADD_BTN = ".add-btn"
    page._COUNT_MINUS = ".minus-btn"
    page._LOAD_MORE = ".load-more"
    page.open_panel = lambda variant="": True
    page.close_panel = lambda: None

    results = page.validate_all(variant="Alpha+")
    r = results["Mud Flap"]
    # Without the settle poll this would read False (premature snapshot);
    # the fix must recover the true, slightly-delayed growth.
    assert r["scene_confirmed_add"] is True
    assert r["scene_meshes"] == ["ACC_MUD_FLAP"]


def test_validate_all_recovers_a_double_fire_delayed_under_load(monkeypatch):
    """Camera preview investigation (2026-08): live instrumentation
    (wrapping ONE3D.addAccessory itself to log every real call) proved
    the site's own click handler ALWAYS calls addAccessory(partId) TWICE
    per click — an immediate expected-reject first call, then the real
    call that actually mutates getAddedAccList() 1.7-2.2s later under
    light load. A full validation run's extra concurrent load (FOVE
    captures, console harvesting, screenshot I/O) measurably stretched
    that same internal resolution well past the OLD 2s sleep + 4s poll =
    6s total budget for a growing fraction of items as a real run
    progressed — this is the actual, evidenced root cause of "camera
    preview works for some accessories, not others, worse later in a
    run". _SCENE_SETTLE_EXTRA_WAIT was widened 4.0 -> 8.0s specifically
    to comfortably outlast this measured delay; this test locks that a
    growth arriving well past the OLD budget but within the NEW one is
    still correctly recovered — via patience alone, never a re-click."""
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    world = _DelayedGrowthWorld()
    # poll interval 0.5s * 13 reads = 6.5s into the extend-poll — past the
    # OLD 4.0s ceiling (would have given up and reported False), safely
    # inside the NEW 8.0s ceiling.
    item = _DelayedGrowthItem("Roof Bar", world, "ACC_ROOF_BAR", resolve_after=13)
    driver = FakePlaywrightPage(script_router=world.router,
                                elements={".item": [item], ".load-more": []})
    page = AccessoriesPage(driver, FakeLogger())
    page._ITEM = ".item"
    page._HEADING = ".heading"
    page._PRICE = ".price"
    page._ADD_BTN = ".add-btn"
    page._COUNT_MINUS = ".minus-btn"
    page._LOAD_MORE = ".load-more"
    page.open_panel = lambda variant="": True
    page.close_panel = lambda: None

    results = page.validate_all(variant="Alpha+")
    r = results["Roof Bar"]
    assert r["scene_confirmed_add"] is True
    assert r["scene_meshes"] == ["ACC_ROOF_BAR"]
    # Exactly one Add click — the fix is patience, never a second click.
    assert item.add_click_count == 1


def test_validate_all_still_reports_failure_past_the_widened_budget(monkeypatch):
    """A genuinely broken accessory (never grows no matter how long we
    wait) must still surface as scene_confirmed_add=False even under the
    widened budget — patience recovers a real, measured delay; it must
    never mask an actual defect."""
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    monkeypatch.setattr(AccessoriesPage, "_SCENE_SETTLE_EXTRA_WAIT", 0.05)
    world = _DelayedGrowthWorld()
    # resolve_after=None (never resolves, however many reads happen) —
    # a real defect, not merely a slow one; must still correctly report
    # False once the (shrunk, for test speed) deadline elapses.
    item = _DelayedGrowthItem("Broken Accessory", world, "ACC_BROKEN", resolve_after=None)
    driver = FakePlaywrightPage(script_router=world.router,
                                elements={".item": [item], ".load-more": []})
    page = AccessoriesPage(driver, FakeLogger())
    page._ITEM = ".item"
    page._HEADING = ".heading"
    page._PRICE = ".price"
    page._ADD_BTN = ".add-btn"
    page._COUNT_MINUS = ".minus-btn"
    page._LOAD_MORE = ".load-more"
    page.open_panel = lambda variant="": True
    page.close_panel = lambda: None

    results = page.validate_all(variant="Alpha+")
    assert results["Broken Accessory"]["scene_confirmed_add"] is False
    assert item.add_click_count == 1   # never retried with a second click
