"""Integration tests — variant_discovery._behaviorally_confirmed running the
real Multi-Channel Verification Engine over a simulated page (Phase 1
generic-DOM-tier verification, including the navigation guard)."""
import pytest

from discovery.variant_discovery import _behaviorally_confirmed

from tests.conftest import FakePlaywrightPage


class _PageWorld:
    def __init__(self):
        self.text = 10
        self.mutations = 50
        self.resources = 20
        self.url = "https://site/configurator"

    def router(self, script, arg=None):
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            return {"url": self.url, "text": self.text, "aria": 0,
                    "canvas": "c:1", "dom_shape": "800#3",
                    "resources": self.resources, "mutations": self.mutations}
        return None


class _GVP:
    """Fake generic picker whose click applies a configurable page effect."""

    def __init__(self, world, effect):
        self._world = world
        self._effect = effect

    def select_and_confirm(self, name):
        return self._effect(self._world, name)


@pytest.fixture(autouse=True)
def _fast(fast_verification):
    yield


def _driver_for(world):
    d = FakePlaywrightPage(script_router=world.router, url=world.url)
    # keep driver.url in sync with the world (nav guard reads it)
    d.__class__ = type("SyncedDriver", (FakePlaywrightPage,), {
        "url": property(lambda self: world.url)})
    return d


def test_real_state_change_is_confirmed_with_evidence(fake_logger):
    world = _PageWorld()

    def effect(w, name):
        w.text += 1
        w.mutations += 300
        return True

    result = _behaviorally_confirmed(
        _driver_for(world), fake_logger, _GVP(world, effect), ["A", "B"])
    assert result is not None
    assert result["verdict"] == "confirmed"
    assert "text" in result["channels_used"]
    assert result["confidence"] >= 0.6


def test_navigation_is_rejected_even_when_page_changes(fake_logger):
    """The nav-link guard outranks any evidence: a click that navigates to
    a different URL is site navigation, never a variant selection —
    regardless of how much the destination page 'changed'."""
    world = _PageWorld()

    def effect(w, name):
        w.url = "https://site/some-other-page"
        w.text += 99
        w.mutations += 1000
        return True

    result = _behaviorally_confirmed(
        _driver_for(world), fake_logger, _GVP(world, effect), ["A", "B"])
    assert result is None
    assert any("navigated" in m for m in fake_logger.messages("WARNING"))


def test_first_click_inert_second_click_confirms(fake_logger):
    """First option may already be active (legitimately no change) — the
    second candidate proves the picker is real."""
    world = _PageWorld()
    clicks = {"n": 0}

    def effect(w, name):
        clicks["n"] += 1
        if clicks["n"] >= 2:
            w.text += 5
            w.resources += 60
        return True

    result = _behaviorally_confirmed(
        _driver_for(world), fake_logger, _GVP(world, effect), ["A", "B"])
    assert result is not None and result["verdict"] == "confirmed"


def test_no_change_at_all_is_not_confirmed(fake_logger):
    world = _PageWorld()
    result = _behaviorally_confirmed(
        _driver_for(world), fake_logger,
        _GVP(world, lambda w, n: True), ["A", "B"])
    assert result is None


def test_inconclusive_page_is_logged_as_inconclusive(fake_logger):
    """No usable evidence channels → the candidate is not trusted, and the
    log says 'Verification Inconclusive' (honest reporting), not
    'rejected'."""
    world = _PageWorld()

    def blind_router(script, arg=None):
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            return {k: None for k in ("url", "text", "aria", "canvas",
                                      "dom_shape", "resources", "mutations")}
        return None

    driver = FakePlaywrightPage(script_router=blind_router, url=world.url)
    result = _behaviorally_confirmed(
        driver, fake_logger, _GVP(world, lambda w, n: True), ["A", "B"])
    assert result is None
    assert any("Verification Inconclusive" in m
               for m in fake_logger.messages("WARNING"))
