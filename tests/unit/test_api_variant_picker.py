"""
Unit tests — discovery/api_variant_picker.py's state-restoration paths
(Critical #2). Every runtime-API "select variant" candidate discover()
tries makes a REAL invocation against the live page even when it never
gets confirmed — these tests lock in the two restoration gaps found in
that flow, and their fixes:

  * Defect A: a CONFIRMED, verified selector was found and used to probe,
    but the page's pre-probing variant could not be determined (a
    realistic case — many runtime APIs report the active selection by
    index/internal code, not display name). The original design silently
    skipped restoration with no log trail. Fixed: a WARNING is now always
    logged when restoration cannot be attempted — never a silent no-op.

  * Defect B: NO candidate method was ever confirmed, yet every
    candidate/by_index combination discover() tried made a real _call()
    against the live page. The original design returned (None, [])
    without ever attempting to recover the page. Fixed: a best-effort
    reload/re-navigate to the URL captured before probing began, mirroring
    discovery/url_variant_picker.py's and discovery/
    generic_capability_confirmation.py's own restoration discipline.
"""
import utils.waits
import pytest

from discovery import api_variant_picker
from discovery.blueprint import One3DInfo
from discovery.one3d_inventory import One3DInventory

from tests.conftest import FakeLogger, FakePlaywrightPage


@pytest.fixture(autouse=True)
def _fast_and_quiet(monkeypatch):
    """api_variant_picker._restore_after_unverified_probing() lazily
    imports utils.waits.SmartWait, exactly like discovery/
    generic_capability_confirmation.py's restore() -- neuter the real
    wait (which expects a live driver/network) the same way that
    module's own tests do. Also shrink the module's own settle sleep so
    these tests don't pay real wall-clock time for it."""
    monkeypatch.setattr(utils.waits.SmartWait, "for_full_stable_state",
                        lambda self, timeout=None: None)
    monkeypatch.setattr(api_variant_picker, "_SETTLE_WAIT", 0.0)


class _World:
    """Simulated ONE3D-style runtime API page. `current` is the
    live/rendered variant. `always_error` makes every _call() invocation
    report a JS exception, so verification can never confirm anything
    (Defect B's scenario). `index_only_getter` makes getCurrentVariant
    report a numeric index instead of a display name, so
    _current_variant_name()'s substring heuristic can never determine the
    original (Defect A's scenario). `drift_url_on_call`, if set, is
    written to the driver's `.url` the moment any real call is made --
    simulating a site that syncs the active selection into its own URL as
    a pushState side effect, independent of whether verification ever
    confirms it."""

    def __init__(self, always_error=False, index_only_getter=False,
                 drift_url_on_call=None):
        self.current = "Original"
        self.calls = []
        self.always_error = always_error
        self.index_only_getter = index_only_getter
        self.drift_url_on_call = drift_url_on_call
        self.driver = None   # set by _make_driver()

    def _index_of_current(self):
        return {"Original": 0, "Other": 1}.get(self.current, -1)

    def router(self, script, arg=None):
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            include_canvas = arg if arg is not None else True
            return {"url": self.driver.url if self.driver else "", "text": 111,
                    "aria": 5, "canvas": "48211:0" if include_canvas else None,
                    "canvas_ms": 0.0, "dom_shape": "1500#42",
                    "resources": 100, "mutations": 1000}
        if "__UCIP_API_SNAPSHOT__" in script:
            _api_global, getters = arg
            value = (str(self._index_of_current()) if self.index_only_getter
                     else f'"{self.current}"')
            values = {g: (value if g == "getCurrentVariant" else None) for g in getters}
            durations = {g: 0.0 for g in getters}
            return {"values": values, "durations": durations}
        if "__UCIP_API_CALL__" in script:
            method, call_arg, _global_name = arg
            self.calls.append((method, call_arg))
            if self.drift_url_on_call and self.driver is not None:
                self.driver.url = self.drift_url_on_call
            if self.always_error:
                return "TypeError: boom"
            if method == "selectVariant":
                self.current = call_arg
            return None
        return None


_ORIGINAL_URL = "https://example.com/configurator"


def _make_driver(world: _World) -> FakePlaywrightPage:
    driver = FakePlaywrightPage(script_router=world.router, url=_ORIGINAL_URL)
    world.driver = driver
    return driver


def _inventory() -> One3DInventory:
    return One3DInventory(methods={"selectVariant", "getCurrentVariant"}, properties=set())


def _one3d_info(names=("Original", "Other")) -> One3DInfo:
    return One3DInfo(
        present=True, global_name="ONE3D", alias="ONE3D",
        variant_list=list(names), inventory=_inventory(),
    )


# ── Defect A: confirmed selector, original variant unknown ────────────────
def test_confirmed_selector_restores_original_when_known(fast_verification):
    """Sanity guard for the already-correct case: when _current_variant_name
    CAN determine the original (a name-reflecting getter), the confirmed
    path still restores it exactly as before this fix."""
    world = _World()
    driver = _make_driver(world)
    logger = FakeLogger()

    picker, names = api_variant_picker.discover(driver, logger, _one3d_info())

    assert picker is not None
    assert names == ["Original", "Other"]
    assert world.current == "Original"
    assert any("Restored original variant" in m for m in logger.messages("INFO"))


def test_confirmed_selector_logs_and_skips_restore_when_original_unknown(fast_verification):
    """Defect A: getCurrentVariant reports an INDEX, not a display name, so
    _current_variant_name() can never determine the original -- discover()
    still returns a fully-confirmed picker, but the live page is left on
    whatever the verification loop's last successful call selected, and
    this must now be loudly logged, never silent."""
    world = _World(index_only_getter=True)
    driver = _make_driver(world)
    logger = FakeLogger()

    picker, names = api_variant_picker.discover(driver, logger, _one3d_info())

    assert picker is not None            # a selector WAS verified
    assert world.current != "Original"   # yet the page was left dirtied
    warnings = logger.messages("WARNING")
    assert any("could not be determined beforehand" in m and "NOT restored" in m
               for m in warnings)
    # Must never claim a restoration that didn't happen.
    assert not any("Restored original variant" in m for m in logger.messages("INFO"))


# ── Defect B: nothing confirmed, but real calls were still made ───────────
def test_no_candidate_confirmed_reloads_when_url_unchanged(fast_verification):
    world = _World(always_error=True)
    driver = _make_driver(world)
    logger = FakeLogger()
    reload_calls = []
    driver.reload = lambda: reload_calls.append(1)

    picker, names = api_variant_picker.discover(driver, logger, _one3d_info())

    assert picker is None
    assert names == []
    assert len(world.calls) > 0          # real _call()s WERE made while probing
    assert reload_calls == [1]
    assert driver.url == _ORIGINAL_URL
    warnings = logger.messages("WARNING")
    assert any("reloaded back to the original page as best-effort cleanup" in m
               for m in warnings)
    assert any("cannot be guaranteed" in m for m in warnings)


def test_no_candidate_confirmed_navigates_back_when_url_drifted(fast_verification):
    """If the site syncs the active selection into its own URL as a side
    effect of the call (independent of whether verification confirms it),
    a plain reload() would just reload into the drifted (wrong) URL -- the
    fix must goto() the URL captured BEFORE probing began instead."""
    world = _World(always_error=True,
                   drift_url_on_call="https://example.com/configurator?v=Other")
    driver = _make_driver(world)
    logger = FakeLogger()
    reload_calls = []
    driver.reload = lambda: reload_calls.append(1)

    picker, names = api_variant_picker.discover(driver, logger, _one3d_info())

    assert picker is None
    assert reload_calls == []            # goto() used instead of reload()
    assert driver.url == _ORIGINAL_URL   # back to the ORIGINAL url, not the drifted one
    assert any("reloaded back to the original page as best-effort cleanup" in m
               for m in logger.messages("WARNING"))


def test_reload_failure_during_unverified_probing_is_logged_non_fatal(fast_verification):
    world = _World(always_error=True)
    driver = _make_driver(world)
    logger = FakeLogger()

    def _boom():
        raise RuntimeError("network down")
    driver.reload = _boom

    picker, names = api_variant_picker.discover(driver, logger, _one3d_info())

    assert picker is None
    assert names == []
    assert any("best-effort reload to recover the original page failed" in m
               for m in logger.messages("WARNING"))
