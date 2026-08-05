"""Unit tests — discovery/generic_capability_confirmation.py (Universal
Discovery Increment 2b). Mirrors the simulated 'page world' pattern
already used by tests/unit/test_verification_engine.py, with the
conftest.py `fast_verification` fixture shrinking VerificationEngine's
timings (config-based — see tests/conftest.py) so these run instantly
regardless of the real defaults (max_wait=12s, idle_window=0.6s)
confirm() itself never exposes as parameters."""
import pytest

from discovery import generic_capability_confirmation as gcc

from tests.conftest import FakePlaywrightPage, FakeLogger


@pytest.fixture(autouse=True)
def _fast(fast_verification):
    yield


class _World:
    """A candidate whose click may or may not change observable state,
    and may or may not navigate away."""

    def __init__(self, changes=True, navigates=False,
                 url="https://example.com/configurator"):
        self.changes = changes
        self.navigates = navigates
        self.url = url
        self.clicks = 0
        self.text = "before"

    def router(self, script, arg=None):
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if script == gcc._CLICK_JS:
            self.clicks += 1
            if self.navigates:
                self.url = "https://example.com/other-page"
            elif self.changes:
                self.text = f"after-{self.clicks}"
            return True
        if "__UCIP_SNAPSHOT__" in script:
            return {"url": self.url, "text": self.text, "aria": "x",
                    "canvas": None, "dom_shape": "1#1",
                    "resources": 10, "mutations": 0}
        return None

    def driver(self):
        d = FakePlaywrightPage(script_router=self.router, url=self.url)
        # FakePlaywrightPage.url is a plain attribute set at construction;
        # keep it live-synced with the world's own url so the navigation
        # guard sees the same value confirm() will read after a click.
        real_evaluate = d.evaluate

        def evaluate(script, arg=None):
            result = real_evaluate(script, arg)
            d.url = self.url
            return result

        d.evaluate = evaluate
        return d


# ── confirm() ────────────────────────────────────────────────────────────────
def test_confirm_rejects_kind_outside_confirmable_set():
    world = _World(changes=True)
    assert gcc.confirm(world.driver(), FakeLogger(), "accessories", "[css]") is False
    assert world.clicks == 0                     # never even attempted


def test_confirm_true_when_multi_channel_confirms():
    world = _World(changes=True)
    assert gcc.confirm(world.driver(), FakeLogger(), "colors", "[css]") is True
    assert world.clicks == 1


def test_confirm_false_when_nothing_observably_changes():
    world = _World(changes=False)
    assert gcc.confirm(world.driver(), FakeLogger(), "environment", "[css]") is False


def test_confirm_rejects_navigation_even_with_evidence():
    """A click that navigates to a different URL is site navigation, not
    a feature control — rejected regardless of channel evidence, mirroring
    discovery.variant_discovery's own navigation guard."""
    world = _World(changes=True, navigates=True)
    assert gcc.confirm(world.driver(), FakeLogger(), "interior", "[css]") is False


def test_confirm_never_raises_on_broken_driver():
    def boom(script, arg=None):
        raise RuntimeError("page died")
    driver = FakePlaywrightPage(script_router=boom)
    assert gcc.confirm(driver, FakeLogger(), "colors", "[css]") is False


# ── restore() ────────────────────────────────────────────────────────────────
class _RestoreDriver(FakePlaywrightPage):
    def __init__(self, current_url):
        super().__init__(url=current_url)
        self.reloaded = False
        self.got = None

    def reload(self):
        self.reloaded = True

    def goto(self, url):
        self.got = url
        self.url = url


def test_restore_reloads_when_already_on_target(monkeypatch):
    import utils.waits
    monkeypatch.setattr(utils.waits.SmartWait, "for_full_stable_state", lambda self: None)
    driver = _RestoreDriver("https://example.com/configurator")
    gcc.restore(driver, FakeLogger(), "https://example.com/configurator")
    assert driver.reloaded is True
    assert driver.got is None


def test_restore_navigates_back_when_url_drifted(monkeypatch):
    import utils.waits
    monkeypatch.setattr(utils.waits.SmartWait, "for_full_stable_state", lambda self: None)
    driver = _RestoreDriver("https://example.com/other-page")
    gcc.restore(driver, FakeLogger(), "https://example.com/configurator")
    assert driver.got == "https://example.com/configurator"
    assert driver.reloaded is False


def test_restore_never_raises():
    class _BoomDriver(_RestoreDriver):
        def reload(self):
            raise RuntimeError("page gone")
    gcc.restore(_BoomDriver("https://example.com/configurator"), FakeLogger(),
               "https://example.com/configurator")   # must not raise
