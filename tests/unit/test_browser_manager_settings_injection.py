"""Unit tests — BrowserManager dependency injection (Medium, 2026-08).

BrowserManager previously hardcoded `self._cfg = Settings()` — unlike
ExecutionEngine/TestRunner/ParallelRunner/DiscoveryRunner, which all
already supported `settings or Settings()` injection. Worse, all three
runner classes held a correctly-injected `self._cfg` but silently
discarded it when constructing `BrowserManager(logger)`, so an injected
settings object never reached browser-launch config (headless,
chrome_options, window_size, ...) even though it DID reach
ExecutionEngine's own config in the same call. These tests prove: (1)
BrowserManager itself now honors an injected settings object, at the
VALUE level (not just object identity) via `_build_options()`'s actual
launch-arg output, (2) omitting `settings` still resolves to the real
singleton exactly as before this parameter existed, and (3) each of the
three runner classes now threads its own `self._cfg` through to the
BrowserManager it constructs, instead of losing it.
"""
from __future__ import annotations

from config.settings import Settings
from runner.browser_manager import BrowserManager
from runner.discovery_runner import DiscoveryRunner
from runner.parallel_runner import ParallelRunner
from runner.test_runner import TestRunner

from tests.conftest import FakeLogger


class _FakeSettings:
    """Minimal settings-like double exposing only what BrowserManager
    actually reads — deliberately NOT a real Settings() instance, so
    `bm._cfg is Settings()` failing proves genuine injection, not a
    singleton coincidence."""

    def __init__(self, headless=False, window_size="1024x768",
                 debug_mode=False, selenium_verbose=False,
                 chrome_options=None, parallel_browsers=1, max_workers=4):
        self.headless = headless
        self.window_size = window_size
        self.debug_mode = debug_mode
        self.selenium_verbose = selenium_verbose
        self._chrome_options = chrome_options or {}
        # Read unconditionally by ParallelRunner.__init__ regardless of
        # what's actually being tested here — never part of what these
        # tests assert on, just enough surface to construct one.
        self.parallel_browsers = parallel_browsers
        self.max_workers = max_workers

    @property
    def chrome_options_dict(self):
        return self._chrome_options

    def get(self, key, default=None):
        return default


# ── BrowserManager itself ────────────────────────────────────────────────────
def test_browser_manager_uses_injected_settings_object():
    fake = _FakeSettings()
    bm = BrowserManager(FakeLogger(), settings=fake)
    assert bm._cfg is fake
    assert bm._cfg is not Settings()


def test_browser_manager_defaults_to_the_singleton_when_omitted():
    bm = BrowserManager(FakeLogger())
    assert bm._cfg is Settings()


def test_build_options_reflects_injected_headless_true():
    fake = _FakeSettings(headless=True)
    bm = BrowserManager(FakeLogger(), settings=fake)
    args, context_opts = bm._build_options()
    assert "--use-gl=angle" in args
    assert "--use-angle=swiftshader" in args
    assert context_opts.get("viewport") == {"width": 1920, "height": 1080}


def test_build_options_reflects_injected_headless_false_with_custom_window_size():
    fake = _FakeSettings(headless=False, window_size="800x600")
    bm = BrowserManager(FakeLogger(), settings=fake)
    args, context_opts = bm._build_options()
    assert "--use-gl=angle" not in args
    assert context_opts.get("viewport") == {"width": 800, "height": 600}


def test_build_options_reflects_injected_chrome_options():
    fake = _FakeSettings(chrome_options={"no_sandbox": True, "disable_gpu": True})
    bm = BrowserManager(FakeLogger(), settings=fake)
    args, _ = bm._build_options()
    assert "--no-sandbox" in args
    assert "--disable-gpu" in args


# ── Runner classes thread their own self._cfg through, instead of losing it ──
def test_test_runner_threads_its_settings_into_its_browser_manager():
    fake = _FakeSettings()
    runner = TestRunner(FakeLogger(), settings=fake)
    assert runner._browser_mgr._cfg is fake
    assert runner._browser_mgr._cfg is runner._cfg


def test_parallel_runner_threads_its_settings_into_its_browser_manager():
    fake = _FakeSettings()
    runner = ParallelRunner(FakeLogger(), settings=fake)
    assert runner._browser_mgr._cfg is fake
    assert runner._browser_mgr._cfg is runner._cfg


def test_discovery_runner_threads_its_settings_into_its_browser_manager():
    fake = _FakeSettings()
    runner = DiscoveryRunner(FakeLogger(), settings=fake)
    assert runner._browser_mgr._cfg is fake
    assert runner._browser_mgr._cfg is runner._cfg


# ── Backward compatibility: omitting settings= still resolves consistently ──
def test_runners_without_injected_settings_share_the_same_singleton_as_before():
    """The exact production case today: no caller passes `settings=`, so
    every runner's self._cfg and its BrowserManager's self._cfg must both
    still be the same real Settings() singleton — zero behavior change."""
    for runner in (TestRunner(FakeLogger()), ParallelRunner(FakeLogger()),
                   DiscoveryRunner(FakeLogger())):
        assert runner._cfg is Settings()
        assert runner._browser_mgr._cfg is Settings()
