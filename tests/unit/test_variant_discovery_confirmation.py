"""Unit tests — discovery/variant_discovery.py's _behaviorally_confirmed()
and _restore_after_confirmation() (Finding 4, 2026-07-18).

Exercises the confirmation function's own internal logic directly — the
existing tests/integration/test_variant_discovery.py covers discover()'s
tier-merging with this function mocked away entirely, never exercising its
real VerificationEngine.verify() path. World/engine setup mirrors
tests/unit/test_verification_engine.py's proven pattern exactly: idle-noise
calibration needs genuinely stable channel values until the action itself
runs, so the world's state is mutated by the action callback, not by an
ever-incrementing counter (which would look noisy to idle calibration and
never confirm).

Locks Finding 4's fix: confirming via names[0] must reload the page before
returning, since that's exactly the variant ExecutionEngine's
target_variants[0] will select first; confirming via names[1] must never
restore anything, since the page is already off names[0] in that branch.
"""
from __future__ import annotations

from discovery import variant_discovery

from tests.conftest import FakePlaywrightPage


class _World:
    """Simulated page state — stable until a confirmable click mutates it,
    matching test_verification_engine.py's own World convention."""

    def __init__(self):
        self.url = "https://example.com/conf"
        self.text = 100
        self.aria = 1
        self.canvas = "sig-1"
        self.dom_shape = "shape-1"
        self.resources = 10
        self.mutations = 100

    def router(self, script, arg=None):
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            return {"url": self.url, "text": self.text, "aria": self.aria,
                    "canvas": self.canvas, "dom_shape": self.dom_shape,
                    "resources": self.resources, "mutations": self.mutations}
        return None


class _FakeGVP:
    """Tracks exactly which names were clicked, in order. `changes_on` is
    the set of names whose click is a genuine, confirmable state change —
    mirrors a real GenericVariantPage.select_and_confirm() call."""

    def __init__(self, world: _World, changes_on):
        self._world = world
        self._changes_on = set(changes_on)
        self.clicks = []

    def select_and_confirm(self, name: str) -> bool:
        self.clicks.append(name)
        if name in self._changes_on:
            self._world.text += 100
            self._world.aria += 1
            return True
        return False


class _DummySmartWait:
    """Stands in for utils.waits.SmartWait — records that the
    stabilization wait ran, without needing real page-ready polling."""

    def __init__(self, driver, timeout=None):
        pass

    def for_full_stable_state(self, timeout=None) -> bool:
        return True


def _fast_verification_settings(monkeypatch):
    """_behaviorally_confirmed() builds its own VerificationEngine with no
    way to inject faster timing — override the config keys it reads
    instead, exactly like other tests in this suite selectively override
    Settings.get for specific keys only."""
    from config.settings import Settings
    real_get = Settings.get

    def _get(self, key, default=None):
        if key == "verification.max_wait":
            return 0.3
        if key == "verification.poll_interval":
            return 0.02
        if key == "verification.idle_window":
            return 0.02
        return real_get(self, key, default)

    monkeypatch.setattr(Settings, "get", _get)


def _driver(world: _World) -> FakePlaywrightPage:
    return FakePlaywrightPage(script_router=world.router)


# ── _behaviorally_confirmed(): reload only when names[0] confirms ──────────
def test_confirmed_via_first_candidate_reloads_the_page(monkeypatch, fake_logger):
    _fast_verification_settings(monkeypatch)
    monkeypatch.setattr(variant_discovery, "SmartWait", _DummySmartWait)
    world = _World()
    driver = _driver(world)
    reload_calls = []
    driver.reload = lambda: reload_calls.append(1)

    gvp = _FakeGVP(world, changes_on={"Sport"})
    result = variant_discovery._behaviorally_confirmed(
        driver, fake_logger, gvp, ["Sport", "Premium"])

    assert result is not None
    assert gvp.clicks == ["Sport"]     # only the first candidate was ever tried
    assert reload_calls == [1]         # page reloaded before returning


def test_confirmed_via_second_candidate_never_reloads(monkeypatch, fake_logger):
    """names[0] fails to confirm, names[1] does — the page is already off
    names[0] in this branch, so no restoration should happen at all."""
    _fast_verification_settings(monkeypatch)
    monkeypatch.setattr(variant_discovery, "SmartWait", _DummySmartWait)
    world = _World()
    driver = _driver(world)
    reload_calls = []
    driver.reload = lambda: reload_calls.append(1)

    gvp = _FakeGVP(world, changes_on={"Premium"})
    result = variant_discovery._behaviorally_confirmed(
        driver, fake_logger, gvp, ["Sport", "Premium"])

    assert result is not None
    assert gvp.clicks == ["Sport", "Premium"]
    assert reload_calls == []


def test_neither_candidate_confirms_never_reloads(monkeypatch, fake_logger):
    _fast_verification_settings(monkeypatch)
    monkeypatch.setattr(variant_discovery, "SmartWait", _DummySmartWait)
    world = _World()
    driver = _driver(world)
    reload_calls = []
    driver.reload = lambda: reload_calls.append(1)

    gvp = _FakeGVP(world, changes_on=set())   # nothing ever confirms
    result = variant_discovery._behaviorally_confirmed(
        driver, fake_logger, gvp, ["Sport", "Premium"])

    assert result is None
    assert reload_calls == []


def test_reload_failure_is_non_fatal_and_confirmation_still_returned(monkeypatch, fake_logger):
    _fast_verification_settings(monkeypatch)
    monkeypatch.setattr(variant_discovery, "SmartWait", _DummySmartWait)
    world = _World()
    driver = _driver(world)

    def _boom():
        raise RuntimeError("refresh failed")
    driver.reload = _boom

    gvp = _FakeGVP(world, changes_on={"Sport"})
    result = variant_discovery._behaviorally_confirmed(
        driver, fake_logger, gvp, ["Sport", "Premium"])

    assert result is not None   # the already-valid confirmation is still returned
    assert any("Could not reload page" in m for m in fake_logger.messages("WARNING"))


# ── _restore_after_confirmation(): direct unit tests ────────────────────────
def test_restore_after_confirmation_calls_refresh_and_stabilizes(monkeypatch, fake_logger):
    monkeypatch.setattr(variant_discovery, "SmartWait", _DummySmartWait)
    driver = FakePlaywrightPage()
    calls = []
    driver.reload = lambda: calls.append(1)

    variant_discovery._restore_after_confirmation(driver, fake_logger)

    assert calls == [1]
    assert fake_logger.messages("WARNING") == []


def test_restore_after_confirmation_never_raises_when_smartwait_breaks(monkeypatch, fake_logger):
    class _BrokenSmartWait:
        def __init__(self, driver, timeout=None):
            pass

        def for_full_stable_state(self, timeout=None):
            raise RuntimeError("stabilization wait broke")

    monkeypatch.setattr(variant_discovery, "SmartWait", _BrokenSmartWait)
    driver = FakePlaywrightPage()

    variant_discovery._restore_after_confirmation(driver, fake_logger)  # must not raise

    assert any("Could not reload page" in m for m in fake_logger.messages("WARNING"))


def test_restore_after_confirmation_never_raises_when_refresh_itself_breaks(monkeypatch, fake_logger):
    monkeypatch.setattr(variant_discovery, "SmartWait", _DummySmartWait)
    driver = FakePlaywrightPage()

    def _boom():
        raise RuntimeError("refresh failed")
    driver.reload = _boom

    variant_discovery._restore_after_confirmation(driver, fake_logger)  # must not raise

    assert any("Could not reload page" in m for m in fake_logger.messages("WARNING"))
