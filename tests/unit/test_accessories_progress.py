"""Unit tests — accessories progress heartbeat (Phase 6 live-regression fix).

Accessories can validate dozens of items over several minutes with no
other externally-visible signal — live use showed this looks identical to
a frozen/crashed browser (the user closed the window mid-run believing it
was stuck). These tests lock the heartbeat plumbing: AccessoriesPage
reports a running count after each item, AccessoriesPlugin turns that into
a GUI-visible notify() call when the engine supplies one, and stays a
harmless no-op when it doesn't.
"""

from discovery.blueprint import Component
from pages.accessories_page import AccessoriesPage
from plugins.validators.accessories import AccessoriesPlugin

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage, FakeLogger


class _ItemElement:
    """A single accessory row: supports query_selector/query_selector_all
    like a real Playwright ElementHandle, backed by simple child-selector
    maps."""

    def __init__(self, name, price="₹500", removable=True):
        self.name = name
        self.price = price
        self.removable = removable
        self._added = False

    def query_selector(self, sel):
        if "HEADING" in sel or sel == ".heading":
            return FakePlaywrightElement(text=self.name)
        if sel == ".price":
            return FakePlaywrightElement(text=self.price)
        if sel == ".add-btn":
            return _Clickable(self)
        return None

    def query_selector_all(self, sel):
        if sel == ".minus-btn" and self._added:
            return [_Clickable(self, is_minus=True)]
        return []

    def is_visible(self):
        return True

    def is_enabled(self):
        return True

    def get_attribute(self, name):
        return None


class _Clickable:
    def __init__(self, item, is_minus=False):
        self._item = item
        self._is_minus = is_minus

    def click(self):
        self._item._added = not self._is_minus if self._is_minus else True


def _accessories_driver(names):
    items = [_ItemElement(n) for n in names]
    driver = FakePlaywrightPage(elements={
        ".expand-btn": [],
        ".item": items,
        ".load-more": [],
    })
    return driver


def _fast_page(driver):
    page = AccessoriesPage(driver, FakeLogger())
    page._EXPAND_BTN = ".expand-btn"
    page._ITEM = ".item"
    page._HEADING = ".heading"
    page._PRICE = ".price"
    page._ADD_BTN = ".add-btn"
    page._COUNT_MINUS = ".minus-btn"
    page._LOAD_MORE = ".load-more"
    page.open_panel = lambda variant="": True   # skip the real panel-open flow
    page.close_panel = lambda: None
    return page


def test_validate_all_reports_running_count_after_each_item(monkeypatch):
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    driver = _accessories_driver(["Mud Flap", "Roof Rail", "Door Visor"])
    page = _fast_page(driver)

    seen = []
    page.validate_all(variant="Sigma MT", on_progress=seen.append)

    assert seen == [1, 2, 3]   # one heartbeat per item, running count


def test_validate_all_without_callback_is_unaffected(monkeypatch):
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    driver = _accessories_driver(["Mud Flap"])
    page = _fast_page(driver)

    result = page.validate_all(variant="Sigma MT")   # no on_progress at all
    assert "Mud Flap" in result


def test_progress_callback_exception_never_breaks_validation(monkeypatch):
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    driver = _accessories_driver(["Mud Flap", "Roof Rail"])
    page = _fast_page(driver)

    def boom(count):
        raise RuntimeError("GUI widget destroyed")

    result = page.validate_all(variant="Sigma MT", on_progress=boom)
    assert set(result) == {"Mud Flap", "Roof Rail"}   # both still processed


# ── Stop-button fix (2026-08) ────────────────────────────────────────────────
# Root cause: accessories can validate dozens of items over several minutes
# (see the docstring above) entirely inside ONE opaque fn() call from the
# engine's point of view — runner/execution_engine.py only re-checks its
# stop_event at the NEXT module boundary, so a user's Stop click had no
# observable effect until this whole pass finished on its own. These tests
# lock the fix: validate_all() now polls an optional should_stop() callable
# between items (and between Load More pages) and bails out early.
def test_validate_all_stops_between_items_when_should_stop_becomes_true(monkeypatch):
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    driver = _accessories_driver(["Mud Flap", "Roof Rail", "Door Visor"])
    page = _fast_page(driver)

    # Flip "stop requested" true right after the first item is processed —
    # simulates a user clicking Stop while accessories is mid-pass.
    processed_so_far = []

    def should_stop():
        return len(processed_so_far) >= 1

    def on_progress(count):
        processed_so_far.append(count)

    result = page.validate_all(
        variant="Sigma MT", on_progress=on_progress, should_stop=should_stop)

    # Stopped after the first item — never reached the second/third, proving
    # the loop is interruptible mid-pass rather than only before/after it.
    assert len(result) == 1
    assert processed_so_far == [1]


def test_validate_all_should_stop_true_before_any_item_processes_none():
    driver = _accessories_driver(["Mud Flap", "Roof Rail"])
    page = _fast_page(driver)

    result = page.validate_all(variant="Sigma MT", should_stop=lambda: True)

    assert result == {}   # bailed out at the very first check, before item 1


def test_validate_all_should_stop_false_runs_to_completion(monkeypatch):
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    driver = _accessories_driver(["Mud Flap", "Roof Rail"])
    page = _fast_page(driver)

    result = page.validate_all(variant="Sigma MT", should_stop=lambda: False)

    assert set(result) == {"Mud Flap", "Roof Rail"}   # unaffected when never true


def test_validate_all_without_should_stop_is_unaffected(monkeypatch):
    """Omitting should_stop (every pre-existing caller) must behave
    byte-for-byte as before this fix — purely additive, opt-in parameter."""
    monkeypatch.setattr("pages.accessories_page.time.sleep", lambda s: None)
    driver = _accessories_driver(["Mud Flap", "Roof Rail"])
    page = _fast_page(driver)

    result = page.validate_all(variant="Sigma MT")

    assert set(result) == {"Mud Flap", "Roof Rail"}


# ── AccessoriesPlugin notify wiring ──────────────────────────────────────────
def test_plugin_wires_notify_into_on_progress(monkeypatch):
    captured = {}

    def fake_validate_all(self, variant="", on_progress=None, should_stop=None):
        captured["on_progress"] = on_progress
        if on_progress:
            on_progress(7)
        return {}

    monkeypatch.setattr(AccessoriesPage, "validate_all", fake_validate_all)

    notify_calls = []
    context = {"vp": None, "notify": lambda v, m, p: notify_calls.append((v, m, p))}
    comp = Component(kind="accessories", source="pattern")

    AccessoriesPlugin().run(FakePlaywrightPage(), FakeLogger(), comp,
                            variant="Sigma MT", context=context)

    assert captured["on_progress"] is not None
    assert notify_calls == [("Sigma MT", "ACCESSORIES (7 checked)", None)]


def test_plugin_without_notify_passes_no_callback(monkeypatch):
    captured = {}

    def fake_validate_all(self, variant="", on_progress=None, should_stop=None):
        captured["on_progress"] = on_progress
        return {}

    monkeypatch.setattr(AccessoriesPage, "validate_all", fake_validate_all)
    comp = Component(kind="accessories", source="pattern")

    AccessoriesPlugin().run(FakePlaywrightPage(), FakeLogger(), comp,
                            variant="Sigma MT", context={"vp": None})

    assert captured["on_progress"] is None


def test_plugin_wires_context_should_stop_into_validate_all(monkeypatch):
    """Stop-button fix (2026-08): the engine's own _should_stop (exposed via
    context["should_stop"]) must reach validate_all() unchanged, the same
    way "notify" already does — this is the only path that lets a Stop
    click interrupt a multi-minute accessories pass mid-loop instead of
    only at the next module boundary."""
    captured = {}

    def fake_validate_all(self, variant="", on_progress=None, should_stop=None):
        captured["should_stop"] = should_stop
        return {}

    monkeypatch.setattr(AccessoriesPage, "validate_all", fake_validate_all)

    sentinel = lambda: False
    context = {"vp": None, "should_stop": sentinel}
    comp = Component(kind="accessories", source="pattern")

    AccessoriesPlugin().run(FakePlaywrightPage(), FakeLogger(), comp,
                            variant="Sigma MT", context=context)

    assert captured["should_stop"] is sentinel


def test_plugin_without_should_stop_in_context_passes_none(monkeypatch):
    captured = {}

    def fake_validate_all(self, variant="", on_progress=None, should_stop=None):
        captured["should_stop"] = should_stop
        return {}

    monkeypatch.setattr(AccessoriesPage, "validate_all", fake_validate_all)
    comp = Component(kind="accessories", source="pattern")

    AccessoriesPlugin().run(FakePlaywrightPage(), FakeLogger(), comp,
                            variant="Sigma MT", context={"vp": None})

    assert captured["should_stop"] is None
